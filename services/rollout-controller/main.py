"""
Deploy Guardian — Rollout Controller

FastAPI service that orchestrates progressive delivery on Cloud Run.
Every deploy moves through 5% → 25% → 50% → 100% traffic stages,
gated on error-budget burn rate and latency regression checks.

Endpoints:
  POST /deployments                    — start a new rollout
  GET  /deployments/{id}               — read current state
  POST /deployments/{id}/evaluate      — run SLO gate for current stage
  POST /deployments/{id}/finish        — finalize (promote or rollback)
  GET  /health                         — liveness probe (no side effects)
"""

import logging
import os
import uuid
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI, HTTPException, status
from fastapi.responses import JSONResponse

import ledger
import metrics as metrics_client
from evaluator import evaluate
from models import (
    DeploymentState,
    EvaluateRequest,
    EvaluateResponse,
    EvaluationDecision,
    FinishRequest,
    FinishResponse,
    RolloutStage,
    RolloutStatus,
    StartRolloutRequest,
    StartRolloutResponse,
)

# ---------------------------------------------------------------------------
# Structured JSON logging — Cloud Run picks these up in Cloud Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format='{"time": "%(asctime)s", "level": "%(levelname)s", "msg": "%(message)s"}',
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Deploy Guardian — Rollout Controller",
    description="SLO-gated progressive delivery for Cloud Run",
    version="0.1.0",
)


# ---------------------------------------------------------------------------
# Health probe (no auth, no side effects — safe for Cloud Run liveness)
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "healthy", "version": "0.1.0"}


# ---------------------------------------------------------------------------
# Start rollout
# ---------------------------------------------------------------------------

@app.post("/deployments", response_model=StartRolloutResponse, status_code=status.HTTP_201_CREATED)
def start_rollout(req: StartRolloutRequest):
    """
    Initiate a new progressive delivery rollout.

    Creates a Firestore deployment record and acquires an exclusive
    service lock. Returns 409 if another rollout is already running
    for the same service (lock is valid for 2 hours).
    """
    deployment_id = f"deploy-{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)

    # Try to acquire the lock before writing any state
    acquired = ledger.acquire_lock(req.service_name, deployment_id)
    if not acquired:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Another rollout is already running for service '{req.service_name}'. "
                "Wait for it to complete or expire (2h TTL)."
            ),
        )

    state = DeploymentState(
        deployment_id=deployment_id,
        service_name=req.service_name,
        canary_revision=req.canary_revision,
        baseline_revision=req.baseline_revision,
        project_id=req.project_id,
        region=req.region,
        slo_target=req.slo_target,
        latency_p99_threshold_ms=req.latency_p99_threshold_ms,
        evaluation_window_minutes=req.evaluation_window_minutes,
        status=RolloutStatus.IN_PROGRESS,
        current_stage=RolloutStage.CANARY.value,  # Starts at 5%
        created_at=now,
        updated_at=now,
    )

    ledger.create_deployment(state)
    logger.info(
        "Rollout started",
        extra={
            "deployment_id": deployment_id,
            "service": req.service_name,
            "canary": req.canary_revision,
            "baseline": req.baseline_revision,
        },
    )

    return StartRolloutResponse(
        deployment_id=deployment_id,
        status=RolloutStatus.IN_PROGRESS,
        canary_revision=req.canary_revision,
        baseline_revision=req.baseline_revision,
        created_at=now,
        message=f"Rollout started. Set canary traffic to {RolloutStage.CANARY.value}%. Call /evaluate to assess.",
    )


# ---------------------------------------------------------------------------
# Read deployment state
# ---------------------------------------------------------------------------

@app.get("/deployments/{deployment_id}", response_model=DeploymentState)
def get_deployment(deployment_id: str):
    state = ledger.get_deployment(deployment_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Deployment '{deployment_id}' not found.")
    return state


# ---------------------------------------------------------------------------
# Evaluate current stage
# ---------------------------------------------------------------------------

@app.post("/deployments/{deployment_id}/evaluate", response_model=EvaluateResponse)
def evaluate_stage(deployment_id: str, req: EvaluateRequest):
    """
    Fetch live metrics and apply SLO gates to decide whether to
    promote the canary to the next stage, rollback, or wait.

    The caller (Cloud Workflows or CI) should:
      1. Set Cloud Run traffic to req.current_stage% for canary
      2. Wait evaluation_window_minutes
      3. Call this endpoint
      4. Act on the returned decision
    """
    state = ledger.get_deployment(deployment_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Deployment '{deployment_id}' not found.")
    if state.status != RolloutStatus.IN_PROGRESS:
        raise HTTPException(
            status_code=409,
            detail=f"Deployment is already in terminal state: {state.status}.",
        )

    if req.current_stage.value != state.current_stage:
        raise HTTPException(status_code=409, detail="Unexpected rollout stage.")

    # Fetch metrics for both revisions from Cloud Monitoring
    try:
        canary_snap = metrics_client.fetch_revision_metrics(
            project_id=state.project_id,
            service_name=state.service_name,
            revision_name=state.canary_revision,
            window_minutes=state.evaluation_window_minutes,
        )
        baseline_snap = metrics_client.fetch_revision_metrics(
            project_id=state.project_id,
            service_name=state.service_name,
            revision_name=state.baseline_revision,
            window_minutes=state.evaluation_window_minutes,
        )
    except Exception as exc:
        # Metric fetch failure → fail closed (treat as rollback)
        # We never promote when we can't see the data.
        logger.error("Metric fetch failed — failing closed", extra={"error": str(exc)})
        raise HTTPException(
            status_code=503,
            detail=f"Could not fetch metrics from Cloud Monitoring: {exc}. "
                   "Failing closed — trigger a manual rollback.",
        )

    decision, next_stage, reason = evaluate(
        canary=canary_snap,
        baseline=baseline_snap,
        current_stage=req.current_stage,
        slo_target=state.slo_target,
        latency_p99_threshold_ms=state.latency_p99_threshold_ms,
    )

    # Persist the evaluation result for the audit trail
    ledger.record_evaluation(
        deployment_id=deployment_id,
        stage=req.current_stage.value,
        decision=decision,
        canary_metrics=canary_snap,
        baseline_metrics=baseline_snap,
        reason=reason,
    )

    # Update current stage if we're promoting
    if decision == EvaluationDecision.PROMOTE and next_stage:
        ledger.update_deployment_status(
            deployment_id=deployment_id,
            status=RolloutStatus.IN_PROGRESS,
            current_stage=next_stage.value,
        )

    logger.info(
        "Evaluation complete",
        extra={
            "deployment_id": deployment_id,
            "stage": req.current_stage,
            "decision": decision,
            "reason": reason,
        },
    )

    return EvaluateResponse(
        deployment_id=deployment_id,
        decision=decision,
        current_stage=req.current_stage,
        next_stage=next_stage,
        canary_metrics=canary_snap,
        baseline_metrics=baseline_snap,
        reason=reason,
    )


# ---------------------------------------------------------------------------
# Finish rollout
# ---------------------------------------------------------------------------

@app.post("/deployments/{deployment_id}/finish", response_model=FinishResponse)
def finish_rollout(deployment_id: str, req: FinishRequest):
    """
    Finalize the rollout as either PROMOTED or ROLLED_BACK.

    On rollback (automatic or forced), creates a post-mortem stub in
    Firestore so on-call engineers have a starting point for the RCA.
    Always releases the service lock.
    """
    state = ledger.get_deployment(deployment_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Deployment '{deployment_id}' not found.")
    if state.status != RolloutStatus.IN_PROGRESS:
        raise HTTPException(
            status_code=409,
            detail=f"Deployment is already in terminal state: {state.status}.",
        )

    now = datetime.now(timezone.utc)
    postmortem_id = None

    # Determine final status.
    # A rollback happens when:
    #   a) The caller explicitly set force_rollback=True (external alert, manual intervention)
    #   b) The latest evaluation returned ROLLBACK (even at 25%, 50%, or 100%)
    #   c) The rollout never reached the 100% stage
    latest_eval = ledger.get_latest_evaluation(deployment_id)
    last_decision = latest_eval.get("decision") if latest_eval else None
    is_rollback = (
        req.force_rollback
        or last_decision != EvaluationDecision.PROMOTE.value
        or latest_eval.get("stage") != RolloutStage.FULL.value
        or (state.current_stage != RolloutStage.FULL.value)
    )

    if is_rollback:
        final_status = RolloutStatus.ROLLED_BACK
        eval_reason = (
            latest_eval.get("reason")
            if latest_eval and last_decision == EvaluationDecision.ROLLBACK.value
            else None
        )
        rollback_reason = req.notes or eval_reason or "Automatic rollback triggered by SLO gate failure."
        postmortem_id = ledger.create_postmortem_stub(
            deployment_id=deployment_id,
            service_name=state.service_name,
            canary_revision=state.canary_revision,
            baseline_revision=state.baseline_revision,
            rollback_reason=rollback_reason,
        )
        message = (
            f"Rollout rolled back. Baseline '{state.baseline_revision}' restored. "
            f"Post-mortem stub created: {postmortem_id}"
        )
    else:
        final_status = RolloutStatus.PROMOTED
        message = (
            f"Rollout complete. Canary '{state.canary_revision}' "
            "promoted to 100% traffic."
        )

    ledger.update_deployment_status(
        deployment_id=deployment_id,
        status=final_status,
        postmortem_id=postmortem_id,
    )

    # Release lock regardless of outcome — always in a finally-like position
    ledger.release_lock(state.service_name)

    logger.info(
        "Rollout finished",
        extra={
            "deployment_id": deployment_id,
            "status": final_status,
            "postmortem_id": postmortem_id,
        },
    )

    return FinishResponse(
        deployment_id=deployment_id,
        final_status=final_status,
        canary_revision=state.canary_revision,
        baseline_revision=state.baseline_revision,
        completed_at=now,
        postmortem_id=postmortem_id,
        message=message,
    )


# ---------------------------------------------------------------------------
# Local dev entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=True)
