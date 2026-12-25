> For automated rollouts with the private controller, use the [Phase 3 runbook](phase-3-workflow.md). This earlier demo changes service configuration manually.

# Demo Script for Deploy Guardian

This script guides you through testing the demo service and progressive delivery.

## Prerequisites

1. Phase 0 foundation configured (WIF and budget alert)
2. Phase 1 completed (Cloud Run service deployed)
3. `gcloud` authenticated: `gcloud auth application-default login`
4. `curl` available for testing

## Step 1: Deploy the Demo Service

```bash
cd terraform/envs/dev
terraform apply
```

This creates:
- Artifact Registry repository: `dev-deploy-guardian`
- Cloud Run service: `dev-demo-svc`
- Runtime SA: `dev-sa-demo-runtime@PROJECT_ID.iam.gserviceaccount.com`

The SLO alert module is currently disabled in the dev Terraform root. Do not expect steady-state SLO or burn-rate alerts from this manual walkthrough. The budget alert remains enabled.

## Step 2: Build and Push the Demo Image

```bash
cd ../../services/demo-svc

# Build the Docker image
docker build -t us-central1-docker.pkg.dev/PROJECT_ID/dev-deploy-guardian/demo-svc:v1 .

# Authenticate to Artifact Registry
gcloud auth configure-docker us-central1-docker.pkg.dev

# Push the image
docker push us-central1-docker.pkg.dev/PROJECT_ID/dev-deploy-guardian/demo-svc:v1
```

## Step 3: Deploy Initial Revision (Baseline)

```bash
# Get the service URL
SERVICE_URL=$(terraform output -raw service_url)
echo "Service URL: $SERVICE_URL"

# Deploy first revision (healthy baseline)
gcloud run deploy dev-demo-svc \
  --image=us-central1-docker.pkg.dev/PROJECT_ID/dev-deploy-guardian/demo-svc:v1 \
  --region=us-central1 \
  --no-traffic \
  --update-env-vars=FAULT_ERROR_RATE=0,FAULT_LATENCY_MS=0,SLO_TARGET=0.99
```

## Step 4: Test the Baseline Service

```bash
# Generate load for 2 minutes
python3 ../../loadgen/loadgen.py \
  --url $SERVICE_URL \
  --rps 10 \
  --duration 120

# Check health
curl $SERVICE_URL/health
```

Expected: 100% success rate, p95 latency < 200ms

## Step 5: Deploy a Bad Canary (Error Injection)

```bash
# Deploy second revision with 10% error rate
gcloud run deploy dev-demo-svc \
  --image=us-central1-docker.pkg.dev/PROJECT_ID/dev-deploy-guardian/demo-svc:v1 \
  --region=us-central1 \
  --no-traffic \
  --set-env-vars="FAULT_ERROR_RATE=0.1,FAULT_LATENCY_MS=0,SLO_TARGET=0.99"
```

## Step 6: Manual Traffic Split Test

```bash
# Split traffic: 90% baseline, 10% canary
gcloud run services update-traffic dev-demo-svc \
  --to-revisions dev-demo-svc-XXXX=90,dev-demo-svc-YYYY=10 \
  --region=us-central1

# Generate load
python3 ../../loadgen/loadgen.py \
  --url $SERVICE_URL \
  --rps 10 \
  --duration 120

# Check metrics in Cloud Monitoring
# Expected: ~10% error rate (from canary)
```

## Step 7: Verify Per-Revision Metrics

```bash
# List revisions
gcloud run revisions list --service=dev-demo-svc --region=us-central1

# Check per-revision request count in Cloud Monitoring Console:
# https://console.cloud.google.com/monitoring/metrics-explorer
# Filter: resource.type="cloud_run_revision" AND resource.label.service_name="dev-demo-svc"
```

## Step 8: Check Monitoring Policies

```bash
# The dev SLO alert module is disabled. The project currently has a budget alert.
gcloud monitoring policies list --project=PROJECT_ID --filter="display_name:Deploy Guardian"
```

## What to Look For

| Test | Expected Result |
|------|-----------------|
| Baseline (0% errors) | 100% success rate, p95 < 200ms |
| Canary (10% errors) | ~10% error rate visible in metrics |
| SLO burn | Not covered by this dev setup. The SLO alert module is disabled. |
| Per-revision metrics | Each revision shows separate request counts |

## Troubleshooting

**Service returns 403:**
```bash
# Allow public access for demo
gcloud run services add-iam-policy-binding dev-demo-svc \
  --member=allUsers \
  --role=roles/run.invoker \
  --region=us-central1
```

**No metrics appearing:**
```bash
# Check Cloud Logging
gcloud logging read "resource.type=cloud_run_revision" --limit=10

# Verify service account has metric writer role
gcloud projects get-iam-policy PROJECT_ID \
  --flatten="bindings[].members" \
  --filter="bindings.role:metricWriter"
```

**Terraform can't update service:**
```bash
# Terraform manages infrastructure, not traffic
# Traffic is managed by the rollout workflow
gcloud run services describe dev-demo-svc --region=us-central1
```
