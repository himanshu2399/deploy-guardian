# WIF GitHub Module

Workload Identity Federation module for authenticating GitHub Actions to GCP without service account keys.

## What it creates

| Resource | Purpose |
|----------|---------|
| `google_iam_workload_identity_pool.github` | Pool for GitHub Actions |
| `google_iam_workload_identity_pool_provider.github` | OIDC provider pointing to GitHub |
| `google_service_account.ci_deployer` | Service account that GitHub impersonates |
| IAM binding | Grants `roles/iam.workloadIdentityUser` with attribute condition |

## IAM granted

| Role | Member | Why |
|------|--------|-----|
| `roles/iam.workloadIdentityUser` | `principalSet://.../attribute.repository/<repo>` | Grants the repository principal set access. The provider condition additionally checks the configured branch before token exchange. |

## Usage

```hcl
module "wif_github" {
  source = "./terraform/modules/wif-github"

  project_id  = "YOUR_GCP_PROJECT_ID"
  repository  = "himanshu2399/deploy-guardian"
  branch      = "main"
}
```

## GitHub Actions configuration

```yaml
- uses: google-github-actions/auth@v2
  with:
    workload_identity_provider: projects/PROJECT_ID/locations/global/workloadIdentityPools/github/providers/deploy-guardian
    service_account: sa-ci-deployer@PROJECT_ID.iam.gserviceaccount.com
```

See `docs/demo-script.md` for the complete setup flow.

The Terraform source restricts token exchange to the configured repository and branch. The current deployed provider has a repository-wide condition until the branch restriction is applied.
