terraform {
  required_version = ">= 1.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }

  backend "gcs" {
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# Billing budget module
module "billing_budget" {
  source = "../../modules/billing-budget"

  project_id         = var.project_id
  billing_account_id = var.billing_account_id
  alert_email        = var.alert_email
  budget_amount      = var.budget_amount
}

# Workload Identity Federation module
module "wif_github" {
  source = "../../modules/wif-github"

  project_id       = var.project_id
  repository       = var.repository
  repository_owner = var.repository_owner
  branch           = var.branch
}

# Guarded service module (Phase 1)
module "demo_service" {
  source = "../../modules/guarded-service"

  project_id    = var.project_id
  region        = var.region
  env           = var.environment

  # Use outputs from WIF module
  ci_deployer_sa = module.wif_github.service_account_email

  # Demo service configuration
  fault_error_rate = var.fault_error_rate
  fault_latency_ms = var.fault_latency_ms
  slo_target       = var.slo_target
  max_instances    = var.max_instances
  allow_unauthenticated = var.allow_unauthenticated

  # Initial image (placeholder) — CI/CD will deploy actual image
  initial_image = "us-docker.pkg.dev/cloudrun/container/hello:latest"
}

# SLO Alerts module (steady-state observability)
# Temporarily disabled — will fix SLO service ID and alert rate limit issues in Phase 2
# module "slo_alerts" {
#   source = "../../modules/slo-alerts"
#
#   project_id  = var.project_id
#   env         = var.environment
#   service_name = module.demo_service.service_name
#
#   slo_target       = var.slo_target
#   rolling_window_days = var.rolling_window_days
#   fast_burn_threshold = var.fast_burn_threshold
#   slow_burn_threshold = var.slow_burn_threshold
# }

output "ci_deployer_sa" {
  value       = module.wif_github.service_account_email
  description = "Service account email for GitHub Actions"
}

output "workload_identity_provider" {
  value       = module.wif_github.workload_identity_provider
  description = "Workload identity provider for GitHub Actions"
}

output "service_url" {
  value       = module.demo_service.service_url
  description = "Cloud Run service URL"
}

output "runtime_sa_email" {
  value       = module.demo_service.runtime_sa_email
  description = "Runtime service account email"
}

output "registry_url" {
  value       = module.demo_service.registry_url
  description = "Artifact Registry URL for pushing images"
}
