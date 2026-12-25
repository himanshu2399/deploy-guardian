"""
Pydantic models for the Rollout Controller API.

Keeping models in a separate file so main.py stays focused on
routing and the evaluator stays focused on math.
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class RolloutStage(str, Enum):
    """Traffic percentages in the progressive delivery ramp."""
    CANARY = "5"
    EARLY = "25"
    HALF = "50"
    FULL = "100"


class RolloutStatus(str, Enum):
    IN_PROGRESS = "in_progress"
    PROMOTED = "promoted"
    ROLLED_BACK = "rolled_back"
    FAILED = "failed"


class EvaluationDecision(str, Enum):
    PROMOTE = "promote"
    ROLLBACK = "rollback"
    WAIT = "wait"  # Not enough data yet — low traffic window


class StartRolloutRequest(BaseModel):
    service_name: str = Field(..., description="Cloud Run service name, e.g. dev-demo-svc")
    canary_revision: str = Field(..., description="New revision to evaluate, e.g. dev-demo-svc-00004-8f6")
    baseline_revision: str = Field(..., description="Current stable revision to compare against")
    project_id: str = Field(..., description="GCP project ID")
    region: str = Field(default="us-central1")
    slo_target: float = Field(default=0.99, ge=0.0, le=1.0, description="Minimum acceptable success rate")
    latency_p99_threshold_ms: float = Field(default=1000.0, description="Max acceptable p99 latency in ms")
    # How many minutes of data to look back when evaluating each stage
    evaluation_window_minutes: int = Field(default=5, ge=1, le=60)


class StartRolloutResponse(BaseModel):
    deployment_id: str
    status: RolloutStatus
    canary_revision: str
    baseline_revision: str
    created_at: datetime
    message: str


class MetricSnapshot(BaseModel):
    """Metrics captured for a single revision during an evaluation window."""
    revision: str
    request_count: int
    error_count: int
    error_rate: float
    p50_latency_ms: Optional[float] = None
    p95_latency_ms: Optional[float] = None
    p99_latency_ms: Optional[float] = None
    window_minutes: int


class EvaluateRequest(BaseModel):
    current_stage: RolloutStage = Field(..., description="Traffic % the canary is currently at")


class EvaluateResponse(BaseModel):
    deployment_id: str
    decision: EvaluationDecision
    current_stage: RolloutStage
    next_stage: Optional[RolloutStage] = None
    canary_metrics: MetricSnapshot
    baseline_metrics: MetricSnapshot
    reason: str  # Human-readable explanation of the decision


class FinishRequest(BaseModel):
    # Allow caller to force a rollback even if metrics look ok (e.g. external alert fired)
    force_rollback: bool = False
    notes: Optional[str] = None


class FinishResponse(BaseModel):
    deployment_id: str
    final_status: RolloutStatus
    canary_revision: str
    baseline_revision: str
    completed_at: datetime
    # Link to Firestore post-mortem doc (populated on rollback)
    postmortem_id: Optional[str] = None
    message: str


class DeploymentState(BaseModel):
    """Full deployment record as stored in Firestore."""
    deployment_id: str
    service_name: str
    canary_revision: str
    baseline_revision: str
    project_id: str
    region: str
    slo_target: float
    latency_p99_threshold_ms: float
    evaluation_window_minutes: int
    status: RolloutStatus
    current_stage: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    completed_at: Optional[datetime] = None
    evaluations: list = Field(default_factory=list)
    postmortem_id: Optional[str] = None
