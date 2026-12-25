"""
Rollout evaluation logic.

Takes metric snapshots for canary and baseline, applies SLO gates,
and returns a decision: PROMOTE, ROLLBACK, or WAIT.

Design decisions:
- Minimum sample size (MIN_REQUEST_SAMPLE) before we trust metrics.
  Below this threshold we return WAIT, not ROLLBACK — a cold-start
  canary with 3 requests shouldn't be auto-rolled-back.
- We check absolute SLO breach (canary error rate > slo_target) before
  running a relative comparison. This catches severe regressions fast.
- Latency is compared relatively: canary p99 > 2x baseline p99 triggers
  rollback. This adapts to services that are inherently slow vs fast.
"""

import logging

from models import (
    EvaluationDecision,
    MetricSnapshot,
    RolloutStage,
)

logger = logging.getLogger(__name__)

# Minimum requests in the window before we trust the error rate.
# With fewer than this, even 1 error gives a 33% error rate — misleading.
MIN_REQUEST_SAMPLE = 10

# Maximum canary p99 latency relative to baseline before we rollback.
# 2.0 = canary is more than 2x slower than baseline at p99.
LATENCY_REGRESSION_FACTOR = 2.0


def _next_stage(current: RolloutStage) -> RolloutStage | None:
    """Return the next traffic stage, or None if already at 100%."""
    stages = [RolloutStage.CANARY, RolloutStage.EARLY, RolloutStage.HALF, RolloutStage.FULL]
    idx = stages.index(current)
    return stages[idx + 1] if idx < len(stages) - 1 else None


def evaluate(
    canary: MetricSnapshot,
    baseline: MetricSnapshot,
    current_stage: RolloutStage,
    slo_target: float,
    latency_p99_threshold_ms: float,
) -> tuple[EvaluationDecision, RolloutStage | None, str]:
    """
    Evaluate whether to promote, rollback, or wait.

    Returns:
        decision: PROMOTE | ROLLBACK | WAIT
        next_stage: the stage to move to on PROMOTE (None on ROLLBACK/WAIT)
        reason: human-readable explanation
    """
    # Gate 1: Not enough traffic yet — tell the orchestrator to wait
    if canary.request_count < MIN_REQUEST_SAMPLE:
        return (
            EvaluationDecision.WAIT,
            None,
            f"Insufficient canary traffic: {canary.request_count} requests "
            f"(need {MIN_REQUEST_SAMPLE}). Wait for more traffic.",
        )

    # Gate 2: Absolute SLO breach — canary error rate exceeds the SLO target
    # (e.g. SLO target 0.99 means we allow at most 1% errors)
    max_error_rate = 1.0 - slo_target
    if canary.error_rate > max_error_rate:
        return (
            EvaluationDecision.ROLLBACK,
            None,
            f"Canary error rate {canary.error_rate:.2%} exceeds SLO budget "
            f"{max_error_rate:.2%} (slo_target={slo_target}). Rolling back.",
        )

    if canary.p99_latency_ms is None:
        return EvaluationDecision.WAIT, None, "Waiting for canary p99 latency."

    # Gate 3: Absolute latency threshold breach
    if canary.p99_latency_ms is not None and canary.p99_latency_ms > latency_p99_threshold_ms:
        return (
            EvaluationDecision.ROLLBACK,
            None,
            f"Canary p99 latency {canary.p99_latency_ms:.0f}ms exceeds "
            f"threshold {latency_p99_threshold_ms:.0f}ms. Rolling back.",
        )

    # Gate 4: Relative latency regression vs baseline
    # Only fires when baseline has valid p99 data too
    if (
        canary.p99_latency_ms is not None
        and baseline.p99_latency_ms is not None
        and baseline.p99_latency_ms > 0
    ):
        ratio = canary.p99_latency_ms / baseline.p99_latency_ms
        if ratio > LATENCY_REGRESSION_FACTOR:
            return (
                EvaluationDecision.ROLLBACK,
                None,
                f"Canary p99 {canary.p99_latency_ms:.0f}ms is "
                f"{ratio:.1f}x baseline {baseline.p99_latency_ms:.0f}ms "
                f"(threshold {LATENCY_REGRESSION_FACTOR}x). Rolling back.",
            )

    # All gates passed — promote to the next stage
    next_stage = _next_stage(current_stage)
    if next_stage is None:
        # Already at 100% — deployment complete
        return (
            EvaluationDecision.PROMOTE,
            None,
            f"All gates passed at 100% traffic. "
            f"Canary error_rate={canary.error_rate:.2%}, "
            f"p99={canary.p99_latency_ms}ms. Deployment complete.",
        )

    logger.info(
        "Evaluation passed",
        extra={
            "current_stage": current_stage,
            "next_stage": next_stage,
            "canary_error_rate": canary.error_rate,
            "canary_p99_ms": canary.p99_latency_ms,
            "baseline_p99_ms": baseline.p99_latency_ms,
        },
    )

    return (
        EvaluationDecision.PROMOTE,
        next_stage,
        f"All gates passed at {current_stage}% traffic. "
        f"Canary error_rate={canary.error_rate:.2%}, "
        f"p99={canary.p99_latency_ms}ms. Promoting to {next_stage}%.",
    )
