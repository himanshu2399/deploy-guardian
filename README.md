# Deploy Guardian

**SLO-gated progressive delivery for Cloud Run**

## Current status · 25 December 2026

The dev environment is running in `us-central1`. Cloud Workflows `dev-guardian-rollout` is deployed. The private controller is ready on revision `deploy-guardian-controller-00009-m79`. The demo is routed 100% to `dev-demo-svc-healthy-v2-1225`, with zero configured error rate and latency injection.

| Live service | Address | Access |
| --- | --- | --- |
| Demo service | [dev-demo-svc](https://dev-demo-svc-uop57ih32a-uc.a.run.app) | Public, for test traffic |
| Rollout controller | `https://deploy-guardian-controller-uop57ih32a-uc.a.run.app` | Private, authenticated callers only |
| Workflow | `dev-guardian-rollout` in `us-central1` | Start with `gcloud workflows execute` |

| Phase | Status | Evidence and remaining work |
| --- | --- | --- |
| 0 · Foundation | Implemented, validation incomplete | Billing budget and WIF are configured. The source now restricts WIF to `main`, but the live GCP provider still trusts the repository across branches until that Terraform change is applied. The first GitHub Actions run after upload failed before GCP authentication because the WIF provider repository variable was empty. |
| 1 · Demo service | Core deployed, SLO alerts incomplete | Cloud Run demo and fault injection are deployed and tested. The SLO alert module is commented out in dev. Only the budget alert is enabled. |
| 2 · Rollout controller | Complete and deployed | Controller, Firestore ledger and Monitoring evaluator are deployed. Fourteen unit tests passed. |
| 2b · Controller Terraform | Pending | There is no Terraform module for the controller service and its IAM setup. |
| 3 · Workflow orchestration | Complete and validated | Rollouts passed through 5%, 25%, 50% and 100%. Error, latency, low-traffic and simulated controller-failure paths were exercised. |
| 4 · Release CI/CD | Pending | The repository has a WIF smoke test and a controller Cloud Build config. It has no GitHub Actions release workflow to stage demo images, start a rollout and report the outcome. |
| 5 · Rollout dashboards | Pending | Rollout dashboards and success-rate or rollback-reason views are not implemented. |

**Deploy Guardian is not fully complete.** The core progressive delivery flow works and is tested. The remaining work is configuring and rerunning the WIF check, applying the live WIF branch restriction, enabling or replacing the dev SLO alerts, Phase 2b Terraform, release automation and rollout dashboards.

### Completed rollout checks

| Scenario | Result |
| --- | --- |
| Slow canary | Rolled back at 5%. Canary p99 was 5,394 ms against the 1,000 ms limit. |
| HTTP error canary | Rolled back at 5%. Cloud Monitoring counted 16 HTTP 500s in 47 canary requests, a 34.04% error rate against a 1% budget. |
| Healthy candidate | Promoted through 100%. Final window had 918 canary requests, zero 5xx responses and 12.1 ms estimated p99. |
| Low traffic | Five evaluations returned `wait` with zero requests. Workflow restored 100% baseline. |
| Simulated controller 503 | Workflow restored baseline, closed the record and surfaced the injected failure. |

Healthy promotion measurements by stage:

| Candidate share | Requests in evaluation window | 5xx responses | Estimated p99 | Outcome |
| --- | ---: | ---: | ---: | --- |
| 5% | 31 | 0 | 10 ms | Advanced to 25% |
| 25% | 242 | 0 | 11 ms | Advanced to 50% |
| 50% | 477 | 0 | 17.72 ms | Advanced to 100% |
| 100% | 918 | 0 | 12.1 ms | Promoted |

The workflow and Firestore identifiers are:

| Scenario | Workflow execution | Deployment record |
| --- | --- | --- |
| Latency rollback | `11c72249-2950-4dcd-8f36-61f450b3efcc` | `deploy-91e64b2a` |
| HTTP error rollback | `0ca2b097-2d75-4ecc-99eb-552a6272a934` | `deploy-af00a506` |
| Low-traffic timeout | `46627dfa-3b9b-4aee-a084-38ebd7afb6e1` | `deploy-327a2f1f` |
| Simulated controller failure | `2e941d88-2afe-4bef-a365-28bd3f1b2a5b` | `deploy-7ffc2b6a` |
| Healthy promotion | `a2632f1d-31c4-455e-8171-389167b260d1` | `deploy-389b0d04` |

The local HTTP error load test made 1,350 attempts. It received 805 HTTP 200 responses and 16 HTTP 500 responses. Another 529 attempts received no HTTP response, with cause unconfirmed. The rollback decision used Cloud Monitoring's per-revision counts in the controller's evaluation window.

After the healthy promotion, a newer revision appeared with 30% error injection and 500 ms latency settings. Its source could not be determined from the workflow history. Traffic was restored to the tested healthy revision and its health endpoint reported zero injected faults.

## What Deploy Guardian is for

Deploy Guardian demonstrates progressive delivery for a Cloud Run service. It helps catch a faulty revision while only a small share of traffic reaches it. A workflow gradually increases the candidate's traffic share, checks errors and latency at each step, and restores the stable revision when a check fails. Decisions are stored for review.

The project is a portfolio and learning system. The dev setup has been exercised against live GCP services. Phase 4 release automation is planned, so an operator currently stages revisions and starts rollouts. It is a tested demo, not a production-ready delivery platform.

## Architecture

```mermaid
graph TD
    OP[Operator] -->|stage at 0%| CR[Cloud Run Service]
    OP -->|execute| WF[Cloud Workflows]

    WF -->|start| RC[Rollout Controller<br/>Cloud Run]
    RC -->|read/write| FS[(Firestore)]

    WF -->|patch traffic split| CR
    WF -->|wait| WAIT

    WF -->|evaluate| RC
    RC -->|read metrics| CM[Cloud Monitoring]
    RC -->|decision| WF

    WF -->|promote/rollback| CR
    RC -->|post-mortem| FS

    style RC fill:#e1f5fe
    style WF fill:#f3e5f5
    style CM fill:#fff3e0
```

**Core principle**: The controller decides, the workflow acts.
- **Controller** reads metrics, writes to Firestore ledger → zero permission to change traffic
- **Workflow** changes traffic splits, calls controller → zero decision logic
- **Release CI/CD** is planned for Phase 4. Current test runs are operator-triggered.

## Rollout flow

1. Build and stage a new demo revision at 0% traffic, with the stable revision still serving 100%.
2. Start `dev-guardian-rollout` with the candidate revision name. The workflow checks the service, asks the controller to open a Firestore deployment record and acquire a per-service lock.
3. Route 5% to the candidate and 95% to the baseline. Wait 185 seconds for a full three-minute Cloud Monitoring window.
4. The controller reads request counts, 5xx counts and latency distributions for both revisions. It returns `promote`, `rollback` or `wait`. On promotion, the workflow advances through 25%, 50% and 100%.
5. On failure, the workflow restores 100% baseline traffic and asks the controller to close the record. A rollback also creates a draft Firestore postmortem.

The workflow checks that Cloud Run has reached each requested traffic split. If a sample is too small or canary p99 is missing, it retries up to four times with 30-second pauses. If it still cannot evaluate, it restores the baseline.

## Rollout limits and API

| Check | Rule | Result when exceeded or unavailable |
| --- | --- | --- |
| Minimum sample | At least 10 canary requests in the evaluation window | `wait` |
| Error rate | At most 1% 5xx responses with the default 99% SLO target | `rollback` |
| Absolute latency | Canary p99 at most 1,000 ms | `rollback` |
| Relative latency | Canary p99 at most 2× baseline p99 when baseline p99 is positive | `rollback` |
| Missing latency | Canary p99 must be available | `wait` |

The FastAPI controller exposes `GET /health`, `POST /deployments`, `GET /deployments/{id}`, `POST /deployments/{id}/evaluate` and `POST /deployments/{id}/finish`. The controller is private and Cloud Workflows invokes it with OIDC. The controller identity has Monitoring Viewer and Firestore Datastore User access. The workflow identity has controller Invoker access and a custom demo-service role with `run.services.get` and `run.services.update`. It can act as the demo runtime service account.

The [controller README](services/rollout-controller/README.md) contains request and response examples for each endpoint.

The demo service has `/health` for health checks, `/info` for service details, `/ready` for readiness and `/` for load traffic. Fault injection applies to `/` through `FAULT_ERROR_RATE` and `FAULT_LATENCY_MS`. Health checks bypass injected faults.

## Components and responsibilities

| Component | What it does | Current implementation |
| --- | --- | --- |
| Terraform foundation | Creates the billing budget, GitHub WIF, Artifact Registry and demo service infrastructure | Dev configuration is in `terraform/envs/dev`. The controller and workflow are not managed by this Terraform root. |
| Demo service | Generates healthy, error-injected or slow responses for rollout exercises | Cloud Run service `dev-demo-svc`. Demo images use `dev-deploy-guardian`. |
| Rollout controller | Starts and locks a deployment, fetches per-revision metrics, records evaluations and creates rollback postmortems | FastAPI service on private Cloud Run. Controller images use `deploy-guardian`. |
| Cloud Workflow | Sets and verifies traffic splits, waits for metrics, calls the controller and restores the baseline on failure | `workflows/rollout.yaml`, installed with `workflows/deploy.sh`. |
| Load generator | Sends sustained requests to the demo service so Cloud Monitoring has enough samples | `loadgen/loadgen.py`. |

## What this demonstrates (portfolio)

1. **SLO-gated progressive delivery** — canary checks use request failures and latency
2. **Separate service identities** — controller and workflow have separate GCP service accounts
3. **Observability** — per-revision Cloud Monitoring metrics drive rollout gates. Dev SLO alert policies and dashboards remain unfinished.
4. **Cost-aware infrastructure** — a $10 budget alert is configured and Cloud Run scales to zero.
5. **Production incident workflow** — auto-generated post-mortems for every rollback

## Quick start

1. **Clone & configure**
   ```bash
   git clone https://github.com/himanshu2399/deploy-guardian
   cd deploy-guardian
   ```

2. **Prepare the GCP project**
   ```bash
   gcloud config set project <your-project-id>
   ```
   Follow [`docs/phase-0-foundation.md`](docs/phase-0-foundation.md) for API enablement, billing, Firestore and state-bucket setup. In `terraform/envs/dev`, copy `terraform.tfvars.example` to `terraform.tfvars` and `backend.hcl.example` to `backend.hcl`, then fill in your own project, billing, email, repository and state-bucket values. Both local files are ignored by Git.

3. **Plan and apply dev infrastructure**
   ```bash
   cd terraform/envs/dev
   terraform init -backend-config=backend.hcl
   terraform plan
   terraform apply
   ```

4. **Deploy the controller and workflow** using [`docs/phase-3-workflow.md`](docs/phase-3-workflow.md).

5. **Run the validated rollout scenarios** using [`docs/phase-3-workflow.md`](docs/phase-3-workflow.md). The manual traffic-split tutorial in `docs/demo-script.md` is an earlier exercise.
   - Healthy deploy → promotes to 100%
   - Bad deploy (high error rate) → rolls back at 5%
   - Latency regression → rolls back
   - Low traffic → holds, times out safely
   - Controller unavailable → fails closed

The Phase 3 runbook has the exact commands to build and stage an immutable demo image, start a rollout, send test traffic, inspect the execution and recover a stranded rollout. A full healthy promotion takes roughly 13 minutes because each of the four stages waits 185 seconds.

## Repository layout

```
deploy-guardian/
├── terraform/
│   ├── modules/              # Reusable Terraform modules
│   │   ├── billing-budget/   # Budget and budget alert
│   │   ├── guarded-service/  # Artifact Registry and demo Cloud Run service
│   │   ├── slo-alerts/       # Defined module, disabled in dev
│   │   └── wif-github/       # Workload Identity Federation
│   └── envs/dev/             # Dev project and demo service
├── services/
│   ├── demo-svc/             # Demo app with fault injection
│   └── rollout-controller/   # FastAPI, metrics, ledger and tests
├── workflows/                # Rollout workflow and installer
├── loadgen/                  # Synthetic test traffic
├── .github/workflows/        # WIF authentication smoke test
└── docs/                     # Phase guides and runbooks
```

## Tech stack

| Component | Technology | Choice reason |
|-----------|------------|---------------|
| Infrastructure | Terraform | Reproducible, modular, stateful |
| Compute | Cloud Run | Serverless containers with revision traffic splitting |
| Orchestration | Cloud Workflows | Managed, stateful GCP workflow engine |
| Data store | Firestore | Deployment records, lock, evaluations and postmortems |
| Metrics | Cloud Monitoring | Per-revision request and latency metrics for rollout decisions |
| Auth | Workload Identity Federation | Keyless GitHub-to-GCP authentication. The Terraform source scopes the provider to the configured repository and branch; the current live provider still needs that branch condition applied. |
| Language | Python 3.12 | Typed, fastapi, unit-testable |
| CI/CD | GitHub Actions | WIF smoke test exists. Release workflow remains planned. |

## Design decisions

Current implementation choices:

1. **Per-revision metrics** — measure the candidate and baseline separately
2. **Absolute and relative limits** — enforce a 1% 5xx budget and 1,000 ms p99 ceiling, with a 2× baseline latency comparison
3. **Three-minute monitoring window** — the workflow waits 185 seconds before evaluating each stage
4. **Minimum-request gate** — wait when canary traffic has fewer than ten requests
5. **Fail closed** — workflow errors trigger baseline restoration
6. **Separate service accounts** — the controller evaluates and stores decisions. The workflow invokes the controller and updates demo traffic.
7. **One rollout per service** — a Firestore lock expires after two hours

## Cost guardrails

Configured cost controls include a $10 billing budget alert, Cloud Run scale-to-zero and a three-instance maximum on the current controller revision. The budget sends alerts. It does not cap spending. No external load balancer is configured. Actual charges depend on usage and current GCP pricing.

## Security and operational limits

- The rollout controller is private. Workflow calls use OIDC. The controller service account can read Cloud Monitoring data and use Firestore.
- The source Terraform restricts GitHub WIF token exchange to the configured repository and branch. The live provider condition is still repository-wide until the pending Terraform update is applied. The first post-upload WIF run failed before GCP authentication because the provider variable was empty. Configure the repository Actions variables and rerun the check.
- The workflow service account can invoke the controller and update the demo service. Cloud Run's `run.services.update` permission applies to service updates generally, not only traffic changes. Keep workflow edit and execute access limited.
- The demo service is publicly reachable for synthetic traffic. Its health endpoint does not apply faults.
- The demo is a test service, not a production control plane. There is no release pipeline, alert dashboard or pager integration yet.
- The dev Terraform configuration disables the steady-state SLO alert module. The controller still evaluates per-revision metrics during a rollout.

## Interview notes

**Hardest technical problem**: Handling Cloud Monitoring metric lag while maintaining statistical validity. The workflow waits 185 seconds and the controller evaluates a three-minute window. This has been exercised in the dev project.

**What I'd add to production**:
1. Integration with business metrics (cart abandonment, user drop-off)
2. Multi-region rollout (canary in one region first)
3. Error-budget forecasting (predict when SLO will be exhausted)
4. Rollback notifications to Slack/Teams with RCA summary

**GCP nuance learned**: Cloud Run revision names are immutable labels in Monitoring metrics. Filtering by `resource.labels.revision_name` gives you per-revision metrics without custom instrumentation.

---

*Built for DevOps/SRE portfolio. Infrastructure is the deliverable.*
