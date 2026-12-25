# Phase 3 rollout runbook

Cloud Workflows owns traffic on `dev-demo-svc` in `us-central1`. The private controller checks Cloud Monitoring and records its decisions in Firestore. The workflow identity can read and update this demo service, act as its runtime account and invoke the controller. Restrict who can run and edit this workflow. Updating a Cloud Run service allows more than changing traffic.

## Installation

Run from the project root. The existing dev project must have Cloud Run, Cloud Monitoring, Firestore Native Mode, Artifact Registry, Workflows and Workflow Executions enabled. The controller uses the `deploy-guardian` Docker repository and the `dev-sa-rollout-controller` identity with Monitoring Viewer and Datastore User. The demo uses the separate `dev-deploy-guardian` repository.

```bash
PROJECT=$(gcloud config get-value project)
# For future controller releases, choose a fresh tag.
gcloud builds submit . --project="$PROJECT" \
  --config=services/rollout-controller/cloudbuild.yaml --substitutions=_TAG=v3
bash workflows/deploy.sh "$PROJECT"
```

The installer creates the workflow identity and service-scoped grants, removes the controller's public invoker binding if present, and deploys the workflow. The controller stays private. These resources are managed outside the dev Terraform state. The controller build requires a Cloud Build identity with access to push the image and deploy the service.

## Start a rollout

Start with a single baseline at 100% without traffic tags. Stage a fresh, immutable demo image with zero traffic. Set both fault variables explicitly because revisions can inherit previous values. Use a unique revision suffix for each run.

```bash
PROJECT=$(gcloud config get-value project)
REGION=us-central1
SUFFIX="candidate-$(date +%s)"
SERVICE=dev-demo-svc
BASELINE=$(gcloud run services describe "$SERVICE" --region="$REGION" --project="$PROJECT" --format='value(status.traffic[0].revisionName)')
gcloud run deploy "$SERVICE" --image="${IMAGE:?Set IMAGE to the demo image digest URI}" \
  --project="$PROJECT" --region="$REGION" --revision-suffix="$SUFFIX" --no-traffic \
  --update-env-vars=FAULT_ERROR_RATE=0,FAULT_LATENCY_MS=0
gcloud workflows execute dev-guardian-rollout --project="$PROJECT" --location="$REGION" \
  --data="{\"canary_revision\":\"$SERVICE-$SUFFIX\"}"
```

Use `FAULT_LATENCY_MS=1400` for a slow candidate or `FAULT_ERROR_RATE=0.3` for an error test. Keep the baseline clean. Send traffic to the default service URL, including during the wait for metrics. The root path applies fault injection. The health endpoint bypasses it.

```bash
URL=$(gcloud run services describe "$SERVICE" --region="$REGION" --project="$PROJECT" --format='value(status.url)')
python3 loadgen/loadgen.py --url "$URL/" --rps 10 --duration 900
gcloud workflows executions describe "$EXECUTION_ID" --workflow=dev-guardian-rollout \
  --location="$REGION" --project="$PROJECT" --format='yaml(state,status,error,result)'
gcloud run services describe "$SERVICE" --region="$REGION" --project="$PROJECT" --format='yaml(status.traffic)'
```

Install `loadgen/requirements.txt` in a virtual environment first. For a full healthy promotion, sustain traffic through all four stages. The workflow verifies the actual split at 5%, 25%, 50% and 100%, waits 185 seconds per stage and evaluates a three-minute window. Fewer than ten canary requests or missing canary p99 latency causes a hold unless errors already require rollback. Four additional attempts are spaced 30 seconds apart. Exhausting them restores the baseline.

A successful workflow execution can represent a successful rollback. Deployment automation must check `result.record.final_status` for `promoted` and fail the release otherwise. Inspect `result.evaluation.reason` and the Firestore postmortem ID on rollback.

## Recovery

If an execution is cancelled or restoration fails, verify live routing immediately. Confirm the baseline name against the original deployment record before intervening. Do not run a second rollout while the first is active.

```bash
gcloud run services update-traffic "$SERVICE" --project="$PROJECT" --region="$REGION" \
  --to-revisions="${BASELINE:?Verify the original baseline}=100"
gcloud run services describe "$SERVICE" --region="$REGION" --project="$PROJECT" --format='yaml(status.traffic)'
```

Once the original baseline is confirmed at 100%, an authorized operator can close a stranded in-progress record and release the lock.

```bash
CONTROLLER=$(gcloud run services describe deploy-guardian-controller --region="$REGION" --project="$PROJECT" --format='value(status.url)')
curl -fsS -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  -H 'Content-Type: application/json' -d '{"force_rollback":true,"notes":"Operator verified baseline restoration"}' \
  "$CONTROLLER/deployments/${DEPLOYMENT_ID:?Verify the active deployment}/finish"
```

## Live validation on 25 December 2026

These executions ran in the dev project. The test-only 503 workflow was deleted after its run. Its simulated evaluation error did not take down the deployed controller.

| Scenario | Workflow execution | Deployment | Result |
| --- | --- | --- | --- |
| Latency rollback | `11c72249-2950-4dcd-8f36-61f450b3efcc` | `deploy-91e64b2a` | 46 canary requests, zero 5xx. Canary p99 5,394 ms against 14.64 ms baseline and 1,000 ms limit. Restored baseline and created `pm-deploy-91e64b2a`. |
| HTTP error rollback | `0ca2b097-2d75-4ecc-99eb-552a6272a934` | `deploy-af00a506` | 16 HTTP 500s in 47 canary requests, 34.04% error rate. Restored baseline and created `pm-deploy-af00a506`. |
| Low traffic | `46627dfa-3b9b-4aee-a084-38ebd7afb6e1` | `deploy-327a2f1f` | Five `wait` evaluations with zero requests. Restored baseline and created `pm-deploy-327a2f1f`. |
| Simulated controller 503 | `2e941d88-2afe-4bef-a365-28bd3f1b2a5b` | `deploy-7ffc2b6a` | Test workflow raised HTTP 503 during evaluation, restored baseline, closed the record and then reported `FAILED`. Created `pm-deploy-7ffc2b6a`. |
| Healthy promotion | `a2632f1d-31c4-455e-8171-389167b260d1` | `deploy-389b0d04` | Passed all stages and promoted at 100%. Final window had 918 canary requests, zero 5xx and 12.1 ms estimated p99. |

After the healthy workflow completed, Cloud Run had a later revision with 30% error injection and 500 ms latency settings. Its source was not determined from workflow history. Traffic was restored to `dev-demo-svc-healthy-v2-1225` and its health endpoint reported zero configured faults.
