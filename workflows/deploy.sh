#!/usr/bin/env bash
# Install or update the dev workflow in an existing Deploy Guardian project.
set -euo pipefail
project=${1:?Supply a GCP project ID}
region=us-central1
identity="dev-sa-rollout-workflow@$project.iam.gserviceaccount.com"
runtime="dev-sa-demo-runtime@$project.iam.gserviceaccount.com"
member="serviceAccount:$identity"
run_flags=(--project="$project" --region="$region")
controller=$(gcloud run services describe deploy-guardian-controller "${run_flags[@]}" --format='value(status.url)')
test -n "$controller"

if ! gcloud iam service-accounts describe "$identity" --project="$project" >/dev/null; then
  gcloud iam service-accounts create dev-sa-rollout-workflow --project="$project" --display-name="Demo traffic workflow"
fi
if ! gcloud iam roles describe guardianTraffic --project="$project" >/dev/null; then
  gcloud iam roles create guardianTraffic --project="$project" --title="Guardian demo traffic" \
    --permissions=run.services.get,run.services.update --stage=GA
fi
gcloud run services add-iam-policy-binding dev-demo-svc "${run_flags[@]}" \
  --member="$member" --role="projects/$project/roles/guardianTraffic"
gcloud iam service-accounts add-iam-policy-binding "$runtime" --project="$project" \
  --member="$member" --role=roles/iam.serviceAccountUser
gcloud run services add-iam-policy-binding deploy-guardian-controller "${run_flags[@]}" \
  --member="$member" --role=roles/run.invoker
if gcloud run services get-iam-policy deploy-guardian-controller "${run_flags[@]}" \
    --flatten='bindings[].members' --filter='bindings.role=roles/run.invoker AND bindings.members=allUsers' \
    --format='value(bindings.members)' | grep -qx allUsers; then
  gcloud run services remove-iam-policy-binding deploy-guardian-controller "${run_flags[@]}" \
    --member=allUsers --role=roles/run.invoker
fi

gcloud workflows deploy dev-guardian-rollout --location="$region" --project="$project" \
  --source="$(dirname "$0")/rollout.yaml" --service-account="$identity" \
  --set-env-vars="CONTROLLER_URL=$controller" --format='value(state)'
