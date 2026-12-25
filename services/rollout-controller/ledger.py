"""
Firestore deployment ledger.

Every deployment gets a document in the `deployments` collection.
Locks live in a separate `locks` collection with a TTL field so
a crashed controller doesn't block future deployments forever.

Collection layout:
  deployments/{deployment_id}   — full deployment record
  deployments/{deployment_id}/evaluations/{n}  — per-stage evaluation results
  locks/{service_name}          — deployment lock (TTL: 2 hours)

Design: we use Firestore transactions for lock acquire/release to prevent
two concurrent rollouts from racing on the same service.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from google.cloud import firestore

from models import DeploymentState, EvaluationDecision, MetricSnapshot, RolloutStatus

logger = logging.getLogger(__name__)

# A lock older than this is considered expired (crashed controller)
LOCK_TTL_HOURS = 2


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _db() -> firestore.Client:
    # Client is cheap to construct; Cloud Run caches the underlying channel
    return firestore.Client()


# ---------------------------------------------------------------------------
# Lock management
# ---------------------------------------------------------------------------

def acquire_lock(service_name: str, deployment_id: str) -> bool:
    """
    Try to acquire an exclusive deployment lock for the service.

    Returns True if the lock was acquired, False if another deployment
    is already running (and its lock hasn't expired).
    """
    db = _db()
    lock_ref = db.collection("locks").document(service_name)

    @firestore.transactional
    def _try_acquire(transaction):
        snapshot = lock_ref.get(transaction=transaction)
        if snapshot.exists:
            data = snapshot.to_dict()
            expires_at = data.get("expires_at")
            # Allow override if the existing lock is stale
            if expires_at and _now() < expires_at:
                return False  # Lock is valid — another deploy is running
        # Lock is free or expired — take it
        transaction.set(
            lock_ref,
            {
                "deployment_id": deployment_id,
                "service_name": service_name,
                "acquired_at": _now(),
                "expires_at": _now() + timedelta(hours=LOCK_TTL_HOURS),
            },
        )
        return True

    transaction = db.transaction()
    return _try_acquire(transaction)


def release_lock(service_name: str) -> None:
    """Release the deployment lock for the service."""
    db = _db()
    db.collection("locks").document(service_name).delete()
    logger.info("Released lock", extra={"service_name": service_name})


# ---------------------------------------------------------------------------
# Deployment record
# ---------------------------------------------------------------------------

def create_deployment(state: DeploymentState) -> str:
    """Write the initial deployment record to Firestore. Returns the doc ID."""
    db = _db()
    doc_ref = db.collection("deployments").document(state.deployment_id)
    doc_ref.set(state.model_dump(mode="json"))
    logger.info("Created deployment record", extra={"deployment_id": state.deployment_id})
    return state.deployment_id


def get_deployment(deployment_id: str) -> Optional[DeploymentState]:
    """Fetch a deployment record. Returns None if not found."""
    db = _db()
    doc = db.collection("deployments").document(deployment_id).get()
    if not doc.exists:
        return None
    return DeploymentState(**doc.to_dict())


def record_evaluation(
    deployment_id: str,
    stage: str,
    decision: EvaluationDecision,
    canary_metrics: MetricSnapshot,
    baseline_metrics: MetricSnapshot,
    reason: str,
) -> None:
    """Append an evaluation result as a subcollection document."""
    db = _db()
    eval_ref = (
        db.collection("deployments")
        .document(deployment_id)
        .collection("evaluations")
        .document()  # auto-ID
    )
    eval_ref.set(
        {
            "stage": stage,
            "decision": decision.value,
            "reason": reason,
            "canary_metrics": canary_metrics.model_dump(),
            "baseline_metrics": baseline_metrics.model_dump(),
            "evaluated_at": _now(),
        }
    )


def get_latest_evaluation(deployment_id: str) -> Optional[dict]:
    """Fetch the most recent evaluation record for a deployment, if any."""
    db = _db()
    docs = (
        db.collection("deployments")
        .document(deployment_id)
        .collection("evaluations")
        .order_by("evaluated_at", direction=firestore.Query.DESCENDING)
        .limit(1)
        .stream()
    )
    for doc in docs:
        return doc.to_dict()
    return None


def update_deployment_status(
    deployment_id: str,
    status: RolloutStatus,
    current_stage: Optional[str] = None,
    postmortem_id: Optional[str] = None,
) -> None:
    """Update mutable fields on an existing deployment record."""
    db = _db()
    updates: dict = {
        "status": status.value,
        "updated_at": _now(),
    }
    if current_stage is not None:
        updates["current_stage"] = current_stage
    if postmortem_id is not None:
        updates["postmortem_id"] = postmortem_id
    if status in (RolloutStatus.PROMOTED, RolloutStatus.ROLLED_BACK, RolloutStatus.FAILED):
        updates["completed_at"] = _now()

    db.collection("deployments").document(deployment_id).update(updates)


# ---------------------------------------------------------------------------
# Post-mortem stub
# ---------------------------------------------------------------------------

def create_postmortem_stub(
    deployment_id: str,
    service_name: str,
    canary_revision: str,
    baseline_revision: str,
    rollback_reason: str,
) -> str:
    """
    Write a skeleton post-mortem document to Firestore.

    This gives on-call engineers a starting point after an auto-rollback.
    The stub is intentionally sparse — it records the facts (what failed,
    when, which revision) and leaves the 'why' for a human to fill in.
    """
    db = _db()
    pm_id = f"pm-{deployment_id}"
    db.collection("postmortems").document(pm_id).set(
        {
            "postmortem_id": pm_id,
            "deployment_id": deployment_id,
            "service_name": service_name,
            "canary_revision": canary_revision,
            "baseline_revision": baseline_revision,
            "rollback_reason": rollback_reason,
            "created_at": _now(),
            # Fields for the on-call engineer to fill in
            "root_cause": "",
            "timeline": [],
            "action_items": [],
            "status": "draft",
        }
    )
    logger.info("Created post-mortem stub", extra={"postmortem_id": pm_id})
    return pm_id
