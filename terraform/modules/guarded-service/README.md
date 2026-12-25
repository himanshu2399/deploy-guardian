# Guarded Service Module

Creates a Cloud Run service configured for progressive delivery testing.

## What it creates

| Resource | Purpose |
|----------|---------|
| `google_artifact_registry_repository` | Docker registry for service images |
| `google_service_account.demo_runtime` | Runtime identity (log writer, metric writer) |
| `google_cloud_run_v2_service.demo` | Cloud Run service with progressive delivery config |
| `google_cloud_run_v2_service_iam_member` | Permissions for ci-deployer SA |

## IAM granted

| Role | Member | Why |
|------|--------|-----|
| `roles/logging.logWriter` | Demo runtime SA | Write structured logs |
| `roles/monitoring.metricWriter` | Demo runtime SA | Emit custom metrics |
| `roles/run.developer` | ci-deployer SA | Deploy new revisions |
| `roles/run.invoker` | `allUsers` (optional) | Allow unauthenticated requests (demo only) |

## Progressive delivery configuration

**Key design decisions (ADR-6):**
- `min_instances = 0` — scales to zero, free tier compliant
- `lifecycle.ignore_changes` on `template[0].containers[0].image` — Terraform doesn't revert CI/CD image changes
- `lifecycle.ignore_changes` on `traffic` — Terraform doesn't fight Cloud Workflows traffic split changes

This means:
- **Terraform owns infrastructure** — creates service, runtime SA, registry
- **Workflow owns traffic** — deploys revisions, splits traffic, manages rollout
- Terraform `apply` will never interrupt an in-flight rollout

## Usage

```hcl
module "demo_service" {
  source = "../../modules/guarded-service"

  project_id    = "my-project"
  region        = "us-central1"
  env           = "dev"
  ci_deployer_sa = "sa-ci-deployer@my-project.iam.gserviceaccount.com"

  fault_error_rate = "0"     # Baseline: 0 = healthy
  fault_latency_ms = "0"     # Baseline: 0 = no extra latency
  slo_target       = "0.99"  # 99% SLO for error budget

  initial_image    = "${local.region}-docker.pkg.dev/my-project/dev-deploy-guardian/hello:latest"
}
```

## Cost guardrails

- `min_instances = 0` — free tier scales to zero when idle
- `max_instances = 3` (configurable) — prevents runaway scaling
- `cpu_idle = true` — only allocate CPU during request processing
- Artifact Registry cleanup policy — keeps only 10 most recent images

**Estimated monthly cost: $0** (within Cloud Run free tier)
