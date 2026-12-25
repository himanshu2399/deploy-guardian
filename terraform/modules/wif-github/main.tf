# Workload Identity Federation for GitHub Actions
# Allows GitHub Actions to authenticate to GCP without storing service account keys
# See: https://cloud.google.com/iam/docs/workload-identity-federation

# Create the Workload Identity Pool
resource "google_iam_workload_identity_pool" "github" {
  project                   = var.project_id
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions Pool"
  description               = "Pool for authenticating GitHub Actions workflows"
  disabled                  = false
}

# Create the Workload Identity Pool Provider
resource "google_iam_workload_identity_pool_provider" "github" {
  project                            = var.project_id
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "deploy-guardian"
  display_name                       = "Deploy Guardian Provider"
  description                        = "Provider for deploy-guardian repository"
  # Restrict token exchange to the configured repository and branch.
  # Pull-request refs such as refs/pull/123/merge do not match this condition.
  attribute_condition                = "attribute.repository == \"${var.repository}\" && assertion.ref == \"refs/heads/${var.branch}\""
  attribute_mapping = {
    "google.subject"                   = "assertion.sub"
    "google.groups"                    = "assertion.groups"
    "attribute.repository"             = "assertion.repository"
    "attribute.repository_owner"       = "assertion.repository_owner"
    "attribute.actor"                  = "assertion.actor"
    "attribute.workflow"               = "assertion.workflow"
  }

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

# Service Account that GitHub Actions will impersonate
resource "google_service_account" "ci_deployer" {
  project      = var.project_id
  account_id   = "sa-ci-deployer"
  display_name = "CI Deployer (via WIF)"
  description  = "Service account for GitHub Actions to deploy to Cloud Run"
}

# Grant the Workload Identity Pool permission to impersonate the SA
# This is the key security piece: only the specific repo/branch can impersonate this SA
resource "google_service_account_iam_member" "wi_principal" {
  service_account_id = google_service_account.ci_deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.repository}"
}

# Output the pool and provider names for use in GitHub Actions
output "pool_name" {
  value       = google_iam_workload_identity_pool.github.name
  description = "Full pool resource name"
}

output "provider_name" {
  value       = google_iam_workload_identity_pool_provider.github.name
  description = "Full provider resource name"
}

output "service_account_email" {
  value       = google_service_account.ci_deployer.email
  description = "Email of the CI deployer service account"
}

output "workload_identity_provider" {
  value       = "projects/${var.project_id}/locations/global/workloadIdentityPools/${google_iam_workload_identity_pool.github.workload_identity_pool_id}/providers/${google_iam_workload_identity_pool_provider.github.workload_identity_pool_provider_id}"
  description = "Workload identity provider resource name for GitHub Actions"
}
