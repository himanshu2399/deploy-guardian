"""
Unit tests for Cloud Monitoring distribution percentile extraction
and rollout finalization rollback detection.
"""

import sys
import types
from datetime import datetime, timezone
from unittest.mock import patch

# Stub Google Cloud SDK modules if running in local minimal test env (requirements.txt)
for mod_name in (
    "google",
    "google.cloud",
    "google.cloud.monitoring_v3",
    "google.cloud.firestore",
    "google.protobuf",
    "google.protobuf.timestamp_pb2",
):
    if mod_name not in sys.modules:
        sys.modules[mod_name] = types.ModuleType(mod_name)

if not hasattr(sys.modules["google.cloud"], "monitoring_v3"):
    sys.modules["google.cloud"].monitoring_v3 = sys.modules["google.cloud.monitoring_v3"]
if not hasattr(sys.modules["google.cloud"], "firestore"):
    sys.modules["google.cloud"].firestore = sys.modules["google.cloud.firestore"]
if not hasattr(sys.modules["google.cloud.firestore"], "Query"):
    class _FakeQuery:
        DESCENDING = "DESCENDING"
    sys.modules["google.cloud.firestore"].Query = _FakeQuery
if not hasattr(sys.modules["google.cloud.firestore"], "transactional"):
    sys.modules["google.cloud.firestore"].transactional = lambda fn: fn
if not hasattr(sys.modules["google.protobuf.timestamp_pb2"], "Timestamp"):
    sys.modules["google.protobuf.timestamp_pb2"].Timestamp = object

from fastapi.testclient import TestClient

import main as controller_main
from metrics import _extract_distribution_percentile
from models import DeploymentState, EvaluationDecision, RolloutStage, RolloutStatus


class _FakeExponentialBuckets:
    def __init__(self, scale: float, growth_factor: float, num_finite_buckets: int):
        self.scale = scale
        self.growth_factor = growth_factor
        self.num_finite_buckets = num_finite_buckets


class _FakeExplicitBuckets:
    def __init__(self, bounds: list[float]):
        self.bounds = bounds


class _FakeBucketOptions:
    def __init__(self, explicit_buckets=None, exponential_buckets=None):
        self.explicit_buckets = explicit_buckets
        self.exponential_buckets = exponential_buckets

    def HasField(self, name: str) -> bool:
        return getattr(self, name) is not None


class _FakeDistribution:
    def __init__(self, bucket_counts: list[int], bucket_options: _FakeBucketOptions):
        self.bucket_counts = bucket_counts
        self.bucket_options = bucket_options
        self.count = sum(bucket_counts)


class _FakeValue:
    def __init__(self, distribution_value: _FakeDistribution):
        self.distribution_value = distribution_value


class _FakePoint:
    def __init__(self, distribution_value: _FakeDistribution):
        self.value = _FakeValue(distribution_value)


class _FakeTimeSeries:
    def __init__(self, points: list[_FakePoint]):
        self.points = points


def test_exponential_buckets_return_milliseconds():
    """Verify request_latencies bounds stay in milliseconds (no /1000 bug)."""
    # scale=10ms, growth=2, num_finite_buckets=4
    # finite boundaries: [10, 20, 40, 80, 160]
    # bucket 0: <10ms, bucket 1: [10,20), bucket 2: [20,40),
    # bucket 3: [40,80), bucket 4: [80,160), bucket 5: >=160ms
    opts = _FakeBucketOptions(
        exponential_buckets=_FakeExponentialBuckets(
            scale=10.0, growth_factor=2.0, num_finite_buckets=4
        )
    )
    # 95 requests in [20,40) (bucket 2), 5 requests in [80,160) (bucket 4)
    dist = _FakeDistribution([0, 0, 95, 0, 5, 0], opts)
    ts = [_FakeTimeSeries([_FakePoint(dist)])]

    p50 = _extract_distribution_percentile(ts, 0.50)
    p99 = _extract_distribution_percentile(ts, 0.99)

    assert p50 == 40.0
    assert p99 == 160.0


def test_overflow_bucket_returns_highest_boundary():
    """Extreme latencies in overflow bucket return highest finite boundary, not None."""
    opts = _FakeBucketOptions(explicit_buckets=_FakeExplicitBuckets([50.0, 200.0, 1000.0]))
    # 90 fast requests, 10 overflow (>1000ms)
    dist = _FakeDistribution([90, 0, 0, 10], opts)
    ts = [_FakeTimeSeries([_FakePoint(dist)])]

    p99 = _extract_distribution_percentile(ts, 0.99)
    assert p99 == 1000.0


def test_empty_distribution_returns_none():
    opts = _FakeBucketOptions(explicit_buckets=_FakeExplicitBuckets([50.0, 200.0]))
    dist = _FakeDistribution([0, 0, 0], opts)
    ts = [_FakeTimeSeries([_FakePoint(dist)])]

    assert _extract_distribution_percentile(ts, 0.99) is None


def test_finish_rollout_detects_rollback_at_later_stage():
    """If evaluation failed at 25% stage, /finish must record ROLLED_BACK even without force_rollback."""
    state = DeploymentState(
        deployment_id="deploy-test1234",
        service_name="dev-demo-svc",
        canary_revision="dev-demo-svc-00004-8f6",
        baseline_revision="dev-demo-svc-00003-fjc",
        project_id="test-proj",
        region="us-central1",
        slo_target=0.99,
        latency_p99_threshold_ms=1000.0,
        evaluation_window_minutes=5,
        status=RolloutStatus.IN_PROGRESS,
        current_stage=RolloutStage.EARLY.value,  # 25%
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    client = TestClient(controller_main.app)
    with (
        patch.object(controller_main.ledger, "get_deployment", return_value=state),
        patch.object(
            controller_main.ledger,
            "get_latest_evaluation",
            return_value={"decision": EvaluationDecision.ROLLBACK.value, "reason": "Canary error rate 10%"},
        ),
        patch.object(controller_main.ledger, "create_postmortem_stub", return_value="pm-deploy-test1234") as pm_mock,
        patch.object(controller_main.ledger, "update_deployment_status") as update_mock,
        patch.object(controller_main.ledger, "release_lock") as release_mock,
    ):
        resp = client.post("/deployments/deploy-test1234/finish", json={})

    assert resp.status_code == 200
    body = resp.json()
    assert body["final_status"] == RolloutStatus.ROLLED_BACK.value
    assert body["postmortem_id"] == "pm-deploy-test1234"
    pm_mock.assert_called_once()
    update_mock.assert_called_once()
    release_mock.assert_called_once_with("dev-demo-svc")


import pytest

@pytest.mark.parametrize("stage,expected", [("100", "promoted"), ("50", "rolled_back")])
def test_finish_rollout_requires_passing_full_stage(stage, expected):
    state = DeploymentState(
        deployment_id="deploy-pass1234",
        service_name="dev-demo-svc",
        canary_revision="dev-demo-svc-00005-abc",
        baseline_revision="dev-demo-svc-00003-fjc",
        project_id="test-proj",
        region="us-central1",
        slo_target=0.99,
        latency_p99_threshold_ms=1000.0,
        evaluation_window_minutes=5,
        status=RolloutStatus.IN_PROGRESS,
        current_stage=RolloutStage.FULL.value,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    client = TestClient(controller_main.app)
    with (
        patch.object(controller_main.ledger, "get_deployment", return_value=state),
        patch.object(
            controller_main.ledger,
            "get_latest_evaluation",
            return_value={"stage": stage, "decision": EvaluationDecision.PROMOTE.value, "reason": "All gates passed"},
        ),
        patch.object(controller_main.ledger, "create_postmortem_stub", return_value="pm-test"),
        patch.object(controller_main.ledger, "update_deployment_status") as update_mock,
        patch.object(controller_main.ledger, "release_lock") as release_mock,
    ):
        resp = client.post("/deployments/deploy-pass1234/finish", json={})

    assert resp.status_code == 200
    body = resp.json()
    assert body["final_status"] == expected
    assert body["postmortem_id"] == (None if expected == "promoted" else "pm-test")
    update_mock.assert_called_once()
    release_mock.assert_called_once_with("dev-demo-svc")
