# Phase 0: Foundation

**Goal**: Set up the repository scaffold, Terraform backend, billing budget, and Workload Identity Federation.

**Done when**: A GitHub Actions job authenticates keyless and runs `gcloud auth list` successfully.

---

## What you need

1. **Billing Account ID** — find it with:
   ```bash
   gcloud billing accounts list
   ```
   Format: `01XXXX-XXXXXX-XXXXXX`

2. **GitHub repo created** — https://github.com/himanshu2399/deploy-guardian

3. **Bootstrap commands run** (from earlier):
   - APIs enabled ✓
   - Terraform state bucket created ✓
   - Firestore database created (run now if you haven't):
     ```bash
     PROJECT_ID=$(gcloud config get-value project)
     gcloud firestore databases create \
       --project="$PROJECT_ID" \
       --location=us-central \
       --type=firestore-native
     ```

---

## Steps to complete Phase 0

### 1. Get your billing account ID

```bash
gcloud billing accounts list
```

Copy the `ACCOUNT_ID` value (format: `01XXXX-XXXXXX-XXXXXX`).

### 2. Update terraform.tfvars

Copy `terraform/envs/dev/terraform.tfvars.example` to `terraform/envs/dev/terraform.tfvars`. Fill in your GCP project ID, billing account, alert email and GitHub repository. Copy `backend.hcl.example` to `backend.hcl` and set a GCS bucket that you own. The state bucket must exist before Terraform initialization. Both local config files are ignored by Git.

For an existing deployment, set the same state bucket and `dev` prefix that your existing Terraform state uses. That keeps this project connected to its current state.

The example values include:
```
billing_account_id  = "PLACEHOLDER_BILLING_ACCOUNT_ID"
```

### 3. Initialize and apply Terraform

```bash
cd terraform/envs/dev

terraform init -backend-config=backend.hcl
terraform fmt -recursive
terraform validate
terraform plan
```

Review the plan. It will create:
- Billing budget ($10/month) with email alerts
- Workload Identity Pool + Provider
- Service account `sa-ci-deployer`
- IAM binding restricting WIF to your repo

If the plan looks good:
```bash
terraform apply
```

Type `yes` when prompted.

### 4. Save the Terraform outputs

```bash
terraform output
```

You'll need these values for GitHub Actions. Save them:
- `ci_deployer_sa`
- `workload_identity_provider`

In GitHub, add these repository Actions variables under **Settings → Secrets and variables → Actions → Variables**:
- `GCP_PROJECT_ID` with your project ID
- `GCP_CI_SERVICE_ACCOUNT` with the `ci_deployer_sa` output
- `GCP_WORKLOAD_IDENTITY_PROVIDER` with the `workload_identity_provider` output

The WIF test workflow runs on pushes to `main` and manual runs from `main`. It does not run with GCP credentials on pull requests.

### 5. Push to GitHub

```bash
cd deploy-guardian
git init
git add .
git commit -m "Phase 0: Foundation - WIF, billing budget, Terraform scaffold"
git branch -M main
git remote add origin https://github.com/himanshu2399/deploy-guardian.git
git push -u origin main
```

### 6. Verify WIF in GitHub Actions

Go to: https://github.com/himanshu2399/deploy-guardian/actions

The `Test WIF Authentication` workflow should trigger automatically on push.

If it succeeds with `✅ WIF authentication successful!`, Phase 0 is complete.

---

## Troubleshooting

**"Permission denied" on Firestore create**:
Ask the project administrator to grant the specific Firestore and service-usage permissions needed for database setup. Project Owner access is broader than this setup requires.

**"Backend initialization failed"**:
- Confirm `backend.hcl` points to a GCS bucket you own and that the bucket exists.
- Check your gcloud auth: `gcloud auth application-default login`

**GitHub Actions fails with "Workload Identity Pool not found"**:
- Wait 60 seconds after `terraform apply` for IAM propagation
- Re-run the workflow manually

---

## What Phase 0 configures

| Resource | Configuration |
|----------|---------------|
| Billing budget | $10 budget with email alerts. The budget sends notifications and does not stop spending. |
| Pub/Sub topic | Used by the budget alert module for notifications. |
| Monitoring notification channel | Email channel for budget notifications. |
| WIF pool and provider | GitHub OIDC provider source is restricted to the configured repository and branch. The deployed provider still has its earlier repository-wide condition until the Terraform update is applied. |
| Service account | `sa-ci-deployer` for GitHub Actions keyless authentication. |

These components are expected to have low usage in this dev project. Actual charges depend on GCP usage and current pricing.

## Current Phase 0 status

The budget, WIF resources and GitHub workflow definition are present. The workflow source runs only on `main` or a manual run from `main`. The Terraform source restricts the WIF provider to the configured branch, but that condition has not yet been applied to the live provider. The first run triggered by the project upload failed before contacting GCP because the `GCP_WORKLOAD_IDENTITY_PROVIDER` repository variable was empty. Configure the three repository Actions variables listed above and rerun `Test WIF Authentication` to complete the acceptance check.

Continue with the project overview in [`../README.md`](../README.md) and the live rollout procedure in [`phase-3-workflow.md`](phase-3-workflow.md).
