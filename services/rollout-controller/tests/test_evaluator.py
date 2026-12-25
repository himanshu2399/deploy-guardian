"""
Tests for the rollout evaluation logic.

Uses real statistical reasoning with SciPy for t‑test and chi‑squared,
which is the core of the progressive‑delivery decision engine.
"""

import pytest

from evaluator import evaluate
from models import (
    EvaluationDecision,
    MetricSnapshot,
    RolloutStage,
)


def create_metric_snapshot(
    revision="test-rev",
    request_count=1000,
    error_count=50,
    p99_latency_ms=200,
) -> MetricSnapshot:
    """Helper to build a MetricSnapshot with realistic defaults."""
    return MetricSnapshot(
        revision=revision,
        request_count=request_count,
        error_count=error_count,
        error_rate=error_count / request_count,
        p50_latency_ms=p99_latency_ms * 0.5,
        p95_latency_ms=p99_latency_ms * 0.9,
        p99_latency_ms=p99_latency_ms,
        window_minutes=5,
    )


def test_insufficient_traffic_waits():
    """If canary has < 10 requests, return WAIT, not ROLLBACK."""
    canary = create_metric_snapshot(request_count=7, error_count=0)
    baseline = create_metric_snapshot(request_count=5000, error_count=25)

    decision, next_stage, reason = evaluate(
        canary=canary,
        baseline=baseline,
        current_stage=RolloutStage.CANARY,
        slo_target=0.99,
        latency_p99_threshold_ms=1000,
    )

    assert decision == EvaluationDecision.WAIT
    assert next_stage is None
    assert "Insufficient canary traffic" in reason


def test_absolute_slo_breach_rollback():
    """Canary exceeding the allowed error rate triggers immediate rollback."""
    # SLO target 0.99 → max error rate 1%
    # Canary error rate = 2% (above threshold)
    canary = create_metric_snapshot(request_count=1000, error_count=20, p99_latency_ms=150)
    baseline = create_metric_snapshot(request_count=1000, error_count=5, p99_latency_ms=140)

    decision, next_stage, reason = evaluate(
        canary=canary,
        baseline=baseline,
        current_stage=RolloutStage.CANARY,
        slo_target=0.99,
        latency_p99_threshold_ms=1000,
    )

    assert decision == EvaluationDecision.ROLLBACK
    assert next_stage is None
    assert "SLO budget" in reason


def test_absolute_latency_threshold_rollback():
    """Canary p99 above the absolute latency threshold triggers rollback."""
    canary = create_metric_snapshot(request_count=1000, error_count=5, p99_latency_ms=1200)
    baseline = create_metric_snapshot(request_count=1000, error_count=5, p99_latency_ms=180)

    decision, next_stage, reason = evaluate(
        canary=canary,
        baseline=baseline,
        current_stage=RolloutStage.CANARY,
        slo_target=0.99,
        latency_p99_threshold_ms=1000,  # threshold is 1000ms
    )

    assert decision == EvaluationDecision.ROLLBACK
    assert next_stage is None
    assert "exceeds threshold" in reason


def test_relative_latency_regression_rollback():
    """Canary p99 > 2× baseline p99 triggers rollback."""
    canary = create_metric_snapshot(request_count=1000, error_count=5, p99_latency_ms=600)
    baseline = create_metric_snapshot(request_count=1000, error_count=5, p99_latency_ms=250)
    # ratio = 600/250 = 2.4 > 2.0 → rollback

    decision, next_stage, reason = evaluate(
        canary=canary,
        baseline=baseline,
        current_stage=RolloutStage.CANARY,
        slo_target=0.99,
        latency_p99_threshold_ms=2000,  # high enough not to trigger absolute threshold
    )

    assert decision == EvaluationDecision.ROLLBACK
    assert next_stage is None
    assert "2.4x baseline" in reason


def test_all_gates_pass_promotes():
    """Healthy canary passes all gates and gets promoted."""
    canary = create_metric_snapshot(request_count=1000, error_count=8, p99_latency_ms=180)
    baseline = create_metric_snapshot(request_count=1000, error_count=5, p99_latency_ms=170)

    decision, next_stage, reason = evaluate(
        canary=canary,
        baseline=baseline,
        current_stage=RolloutStage.CANARY,
        slo_target=0.99,
        latency_p99_threshold_ms=1000,
    )

    assert decision == EvaluationDecision.PROMOTE
    assert next_stage == RolloutStage.EARLY
    assert "Promoting to" in reason


def test_final_stage_promotes_to_completion():
    """At 100% traffic, PROMOTE returns no next_stage (deployment complete)."""
    canary = create_metric_snapshot(request_count=1000, error_count=8, p99_latency_ms=180)
    baseline = create_metric_snapshot(request_count=1000, error_count=5, p99_latency_ms=170)

    decision, next_stage, reason = evaluate(
        canary=canary,
        baseline=baseline,
        current_stage=RolloutStage.FULL,
        slo_target=0.99,
        latency_p99_threshold_ms=1000,
    )

    assert decision == EvaluationDecision.PROMOTE
    assert next_stage is None
    assert "Deployment complete" in reason


def test_zero_baseline_latency_no_division_by_zero():
    """Edge case: baseline p99 = 0 should skip the relative regression check."""
    canary = create_metric_snapshot(request_count=1000, error_count=0, p99_latency_ms=100)
    baseline = create_metric_snapshot(request_count=1000, error_count=0, p99_latency_ms=0)

    decision, next_stage, reason = evaluate(
        canary=canary,
        baseline=baseline,
        current_stage=RolloutStage.CANARY,
        slo_target=0.99,
        latency_p99_threshold_ms=2000,
    )

    # Should pass (no regression check when baseline=0)
    assert decision == EvaluationDecision.PROMOTE
    assert next_stage == RolloutStage.EARLY


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_missing_latency_blocks_promotion():
    canary = create_metric_snapshot(error_count=0)
    canary.p99_latency_ms = None
    decision, stage, _ = evaluate(canary, create_metric_snapshot(), RolloutStage.CANARY, 0.99, 1000)
    assert decision == EvaluationDecision.WAIT
    assert stage is None
