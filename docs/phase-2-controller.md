# Phase 2 — Rollout Controller (Complete)

## What We Built

A FastAPI decision service for SLO‑gated progressive delivery on Cloud Run.
Cloud Workflows moves traffic through 5% → 25% → 50% → 100% stages. The controller fetches per‑revision request and latency metrics, applies the configured gates and records its decisions in Firestore.

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                   Rollout Controller                 │
│                    (Cloud Run)                       │
├─────────────────────────────────────────────────────┤
│  POST /deployments   – start, acquire lock          │
│  POST /evaluate      – fetch metrics, run gates     │
│  POST /finish        – finalize (promote|rollback)  │
│  GET  /deployments   – read current state           │
└─────────────────┬─────────────────────────────────┘
                  │
    ┌─────────────▼─────────────┬────────────────┐
    │                           │                 │
┌───▼─────┐               ┌─────▼───┐      ┌─────▼─────┐
│Firestore│               │Cloud    │      │Cloud      │
│Audit DB │               │Monitoring│      │Run        │
│         │               │(Metrics) │      │(Traffic)  │
└─────────┘               └──────────┘      └───────────┘
   ├─ deployments/*       ├─ request_count   ├─ baseline
   ├─ locks/*             ├─ error_count     │  revision
   └─ postmortems/*       └─ p95/p99 latency └─ canary
                                        (5%,25%,50%,100%)
```

## Core Components

### 1. `/services/rollout-controller/`

| File | Purpose |
|------|---------|
| `main.py` | FastAPI endpoints, orchestration glue |
| `models.py` | Pydantic request/response schemas |
| `evaluator.py` | Decision gates: SLO breach, latency regression |
| `metrics.py` | Cloud Monitoring API client (fetches per‑revision metrics) |
| `ledger.py` | Firestore operations (locks, deployment records, post‑mortems) |
| `Dockerfile` | Container image definition (Python 3.12‑slim, non‑root user) |
| `requirements.txt` | Dependencies (FastAPI, google‑cloud‑*, scipy, numpy) |
| `tests/test_evaluator.py` | Unit tests for decision logic |
| `cloudbuild.yaml` | CI/CD pipeline (test → build → deploy) |
| `README.md` | Developer guide, API reference |

### 2. API Endpoints

#### `POST /deployments`
- **Input**: service name, canary revision, baseline revision, SLO target, latency threshold
- **Output**: deployment ID, initial status, lock acquired
- **Error**: `409 Conflict` if another rollout is already running (lock TTL 2h)

#### `POST /deployments/{id}/evaluate`
- **Input**: current traffic stage (5, 25, 50, 100)
- **Actions**:
  1. Fetch request count, error count, latency p99 for both revisions from Cloud Monitoring
  2. Apply 4 gates (minimum sample size, absolute SLO, absolute latency, relative regression)
  3. Return `promote`, `rollback`, or `wait` (insufficient traffic)
  4. Persist evaluation result to Firestore for audit trail
- **Output**: decision, next stage, metric snapshots, human‑readable reason

#### `POST /deployments/{id}/finish`
- **Input**: optional `force_rollback`, notes
- **Actions**:
  1. If rollback (automatic or forced), create post‑mortem stub in Firestore
  2. Update deployment status to `promoted` or `rolled_back`
  3. Release service lock
- **Output**: final status, post‑mortem ID (if rollback), message

#### `GET /deployments/{id}`
- **Output**: full deployment record from Firestore

## Decision Gates (Evaluator Logic)

### Gate 1: Minimum Sample Size
```python
if canary.request_count < 10:
    return WAIT, "Insufficient canary traffic"
```

Prevents false rollbacks on a cold‑start canary with 3 requests (33% error rate would be misleading).

### Gate 2: Absolute SLO Breach
```python
max_error_rate = 1.0 - slo_target  # e.g., 1% for slo_target=0.99
if canary.error_rate > max_error_rate:
    return ROLLBACK, "Canary exceeds SLO budget"
```

Catches severe regressions fast — if the canary is over the error budget at 5% traffic, rollback immediately.

### Gate 3: Absolute Latency Threshold
```python
if canary.p99_latency_ms > latency_p99_threshold_ms:
    return ROLLBACK, "Canary p99 exceeds absolute threshold"
```

Protects against pathological slowdowns (e.g., database deadlock, memory leak).

### Gate 4: Relative Latency Regression
```python
if baseline.p99_latency_ms > 0:
    ratio = canary.p99_latency_ms / baseline.p99_latency_ms
    if ratio > 2.0:
        return ROLLBACK, f"Canary p99 is {ratio}x baseline"
```

Adapts to services that are inherently slow vs fast. A 100ms → 210ms regression (2.1×) triggers rollback; a 10ms → 19ms regression does not.

## Firestore Schema

### Collection: `deployments`
```json
{
  "deployment_id": "deploy-abcd1234",
  "service_name": "dev-demo-svc",
  "canary_revision": "dev-demo-svc-00004-8f6",
  "baseline_revision": "dev-demo-svc-00003-fjc",
  "project_id": "YOUR_GCP_PROJECT_ID",
  "status": "in_progress",
  "current_stage": "5",
  "slo_target": 0.99,
  "latency_p99_threshold_ms": 1000,
  "evaluation_window_minutes": 5,
  "created_at": "2026-10-24T15:40:00Z",
  "updated_at": "2026-10-24T15:45:00Z",
  "completed_at": null,
  "postmortem_id": null
}
```

### Subcollection: `deployments/{id}/evaluations`
```json
{
  "stage": "5",
  "decision": "promote",
  "reason": "All gates passed at 5% traffic.",
  "canary_metrics": { … },
  "baseline_metrics": { … },
  "evaluated_at": "2026-10-24T15:45:00Z"
}
```

### Collection: `locks`
```json
{
  "deployment_id": "deploy-abcd1234",
  "service_name": "dev-demo-svc",
  "acquired_at": "2026-10-24T15:40:00Z",
  "expires_at": "2026-10-24T17:40:00Z"  // 2‑hour TTL
}
```

### Collection: `postmortems`
```json
{
  "postmortem_id": "pm-deploy-abcd1234",
  "deployment_id": "deploy-abcd1234",
  "service_name": "dev-demo-svc",
  "canary_revision": "dev-demo-svc-00004-8f6",
  "baseline_revision": "dev-demo-svc-00003-fjc",
  "rollback_reason": "Automatic rollback triggered by SLO gate failure.",
  "created_at": "2026-10-24T15:50:00Z",
  "root_cause": "",
  "timeline": [],
  "action_items": [],
  "status": "draft"
}
```

## IAM Roles Required

Runtime service account (`dev-sa-demo-runtime@…`):

- `roles/monitoring.viewer` — read per‑revision metrics
- `roles/datastore.user` — read/write Firestore
- `roles/run.developer` — read revision metadata (optional, but useful)

CI deployer service account (`dev-sa-ci-deployer@…`):

- `roles/artifactregistry.writer` — push container image
- `roles/run.developer` — deploy Cloud Run service
- `roles/iam.serviceAccountUser` — act as runtime SA

## Testing

Run unit tests:
```bash
cd services/rollout-controller
pip install -r requirements.txt
python -m pytest tests/ -v
```

Tests cover:
- Decision gates with synthetic metric snapshots
- Edge cases (zero baseline latency, insufficient traffic)
- Promotion/rollback/WAIT scenarios

## Deployment

### Local development
```bash
uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

### Cloud Run (via Cloud Build)
```bash
# Uses cloudbuild.yaml in the service directory
gcloud builds submit --config services/rollout-controller/cloudbuild.yaml .
```

## Integration with Phase 1 Demo Service

The controller works with any Cloud Run service that emits per‑revision metrics:
- No custom instrumentation needed — Cloud Run tags each request with revision name
- Controller fetches `run.googleapis.com/request_count`, `run.googleapis.com/request_latencies`
- Gates compare canary vs baseline using those metrics

## Phase 3 orchestration status

Phase 3 has been implemented in [`phase-3-workflow.md`](phase-3-workflow.md) and exercised against the dev project. Cloud Workflows calls the controller, changes and verifies Cloud Run traffic, retries `wait` decisions, restores the baseline on failure and finalizes the Firestore record. A simulated controller 503 test validated baseline restoration and error reporting.

## Trade‑offs and Assumptions

### Pros
- **Stateless API**: can be scaled horizontally, restarted without losing state
- **Audit trail**: every decision is logged to Firestore (auditable, supports post‑mortems)
- **No custom metrics needed**: uses Cloud Run’s built‑in per‑revision telemetry
- **Fail‑closed**: if metric fetch fails, we never promote (safer than false positive)

### Cons
- **Minimum traffic requirement**: needs ≥10 requests per evaluation window
- **Firestore dependency**: adds operational complexity vs Cloud SQL
- **Latency p99 heuristic**: uses distribution buckets from Cloud Monitoring; true quantile would require log‑based metrics

### Cost controls
- **Min instances = 0** (controller scales to zero)
- **No external load balancers** (Cloud Run native ingress)
- **Dev budget alert**: configured at $10. This is an alert threshold, not a spending cap.
- Actual charges depend on usage and current GCP pricing.

## Verification Checklist

- [x] FastAPI service with five routes
- [x] Pydantic models for request/response validation
- [x] Firestore ledger with transactional locks
- [x] Cloud Monitoring metric fetcher (per‑revision)
- [x] Decision gates (SLO, latency, sample size)
- [x] Post‑mortem stub generation on rollback
- [x] Unit tests for evaluator logic
- [x] Dockerfile (non‑root user, health check)
- [x] Cloud Build pipeline definition
- [x] README with API reference and deployment guide

Phase 2 is complete and deployed. Phase 3 is complete and validated. Phase 2b Terraform, Phase 4 release automation and Phase 5 dashboards remain planned. See the project [phase status](../README.md#current-status--25-december-2026).
