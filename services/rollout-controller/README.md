# Deploy Guardian — Rollout Controller

FastAPI decision service for SLO‑gated progressive delivery on Cloud Run.
Cloud Workflows changes traffic through 5% → 25% → 50% → 100% stages. The controller checks each stage against the error-rate and latency limits, then records its decision.

**Key decisions are data‑driven**:
- Fetch per‑revision metrics from Cloud Monitoring (error rate, p95/p99 latency)
- Compare canary vs baseline with absolute SLO thresholds + relative regression gates
- Minimum sample size (≥10 requests) before making a decision — prevents false rollbacks during low‑traffic windows
- All decisions logged to Firestore (audit trail for post‑mortems)

## Endpoints

### `POST /deployments`
Start a new rollout.

```json
{
  "service_name": "dev-demo-svc",
  "canary_revision": "dev-demo-svc-00004-8f6",
  "baseline_revision": "dev-demo-svc-00003-fjc",
  "project_id": "YOUR_GCP_PROJECT_ID",
  "region": "us-central1",
  "slo_target": 0.99,
  "latency_p99_threshold_ms": 1000,
  "evaluation_window_minutes": 5
}
```

**Response**:
```json
{
  "deployment_id": "deploy-abcd1234",
  "status": "in_progress",
  "canary_revision": "dev-demo-svc-00004-8f6",
  "baseline_revision": "dev-demo-svc-00003-fjc",
  "created_at": "2026-10-24T15:40:00Z",
  "message": "Set canary traffic to 5%. Call /evaluate to assess."
}
```

Acquires an exclusive service‑level lock in Firestore (2‑hour TTL).
Returns `409 Conflict` if another rollout is already running.

---

### `GET /deployments/{deployment_id}`
Fetch current rollout state (Firestore record).

---

### `POST /deployments/{deployment_id}/evaluate`
Evaluate the current traffic stage.

```json
{
  "current_stage": "5"
}
```

**Response**:
```json
{
  "deployment_id": "deploy-abcd1234",
  "decision": "promote",  // or "rollback" or "wait"
  "current_stage": "5",
  "next_stage": "25",  // present only on "promote"
  "canary_metrics": { … },
  "baseline_metrics": { … },
  "reason": "All gates passed at 5% traffic. Canary error_rate=0.3%, p99=180ms."
}
```

The caller (Cloud Workflows, CI/CD job) should:
1. Set Cloud Run traffic to `current_stage`% for the canary
2. Wait `evaluation_window_minutes` (default: 5)
3. Call this endpoint
4. Act on the returned decision:
   - `promote`: ramp traffic to `next_stage`%
   - `rollback`: revert traffic to 0% canary, 100% baseline
   - `wait`: not enough traffic yet — retry after another minute

---

### `POST /deployments/{deployment_id}/finish`
Finalize the rollout as promoted or rolled back.

```json
{
  "force_rollback": false,
  "notes": "optional context for the post‑mortem"
}
```

**On successful promotion**:
```json
{
  "deployment_id": "deploy-abcd1234",
  "final_status": "promoted",
  "canary_revision": "dev-demo-svc-00004-8f6",
  "baseline_revision": "dev-demo-svc-00003-fjc",
  "completed_at": "2026-10-24T16:00:00Z",
  "postmortem_id": null,
  "message": "Rollout complete. Canary promoted to 100% traffic."
}
```

**On rollback** (automatic or forced):
```json
{
  "deployment_id": "deploy-abcd1234",
  "final_status": "rolled_back",
  "canary_revision": "dev-demo-svc-00004-8f6",
  "baseline_revision": "dev-demo-svc-00003-fjc",
  "completed_at": "2026-10-24T16:00:00Z",
  "postmortem_id": "pm-deploy-abcd1234",
  "message": "Rollout rolled back. Post‑mortem stub created: pm-deploy-abcd1234"
}
```

Creates a Firestore post‑mortem stub on rollback with `root_cause`, `timeline`, `action_items` fields left blank for the on‑call engineer to fill in.

---

### `GET /health`
Liveness probe — no side effects, safe for Cloud Run health checks.

```json
{
  "status": "healthy",
  "version": "0.1.0"
}
```

## Decision Gates (per traffic stage)

1. **Minimum sample size**: ≥10 requests in the evaluation window
   - Fewer → `wait`
2. **Absolute SLO breach**: canary error rate ≤ `1 - slo_target`
   - Example: `slo_target=0.99` → max error rate 1%
   - Exceeds → `rollback`
3. **Absolute latency threshold**: canary p99 ≤ `latency_p99_threshold_ms`
   - Exceeds → `rollback`
4. **Relative latency regression**: canary p99 ≤ `2× baseline p99`
   - Exceeds → `rollback`
   - (Skipped if baseline p99 = 0)

All gates pass → `promote` to next stage (5% → 25% → 50% → 100%).

## Running Locally

### Prerequisites
- **Python 3.12** (the project is tested on 3.12, not 3.14)
- GCP project with Cloud Run and Firestore enabled
- `gcloud auth application-default login` (for local metric fetching)

### Setup
```bash
cd services/rollout-controller
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt
```

**Note**: The system has Python 3.14 installed but the code was developed/tested with Python 3.12. If you encounter module build errors like "Python interpreter version (3.14) is newer than PyO3's maximum supported version (3.13)", it's because the requirements.txt dependencies were built for Python 3.12. For local development only, you can temporarily use `python3.12` if available, or upgrade the dependencies. The Docker image (Python 3.12) will work perfectly in production.

### Environment Check
```bash
python3 -c "import sys; print(f'Python {sys.version}')"
python3 -m pip list | grep -E "fastapi|uvicorn|pydantic|httpx|numpy"
```

### Run
```bash
uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

Swagger UI: http://localhost:8080/docs

### Testing
```bash
python -m pytest tests/ -v
```

## Deployment (Cloud Run)

Use the [Phase 3 runbook](../../docs/phase-3-workflow.md) to deploy the private controller and its authenticated workflow. The runtime identity is `dev-sa-rollout-controller` with Monitoring Viewer and Datastore User. Cloud Workflows handles all traffic changes.

For local access to the deployed controller, run `gcloud run services proxy deploy-guardian-controller --region us-central1 --port 8080` as an authorized invoker.

## Design Decisions

### Why Firestore over Cloud SQL?
- Document model fits deployment records and evaluation subcollections
- Auto‑scaling supports variable rollout activity
- Transactional lock acquire/release with TTL
- No schema migrations

### Why fetch metrics via Monitoring API, not Cloud Run logs?
- Per‑revision metrics are automatic (Cloud Run tags every request with revision)
- No need for custom logging in the demo service
- Monitoring provides built-in request count and latency metrics for the evaluator
- Latency distributions (buckets) give us p50/p95/p99 without running quantile queries

### Lock TTL: 2 hours
Prevents a crashed controller from blocking future deployments forever.
If a rollout doesn’t complete in 2 hours, the lock expires and a new one can be acquired.

## Next Steps

1. **Terraform module for rollout‑controller** (Phase 2b)
   - Cloud Run service, IAM roles, Firestore DB
2. **CI/CD integration** (Phase 4)
   - Build a new demo image and stage it at zero traffic.
   - Execute the workflow with the revision name. The workflow opens the deployment record.
   - Check the final rollout status before marking the release successful.
3. **Monitoring dashboards** (Phase 5)
   - Deployment success rate, average time to promote, rollback reasons
