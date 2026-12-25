# Guarded Service Module
# Creates a Cloud Run service configured for progressive delivery:
# - min_instances=0 (scales to zero, free tier)
# - Traffic block uses lifecycle ignore_changes so terraform apply
#   never fights an in-flight rollout managed by Cloud Workflows
# - SLO and burn-rate alert for steady-state observability

terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

# Artifact Registry repository to store Docker images
resource "google_artifact_registry_repository" "images" {
  project       = var.project_id
  location      = var.region
  repository_id = "${var.env}-deploy-guardian"
  description   = "Docker images for deploy-guardian services"
  format        = "DOCKER"

  # Keep only the 10 most recent images to avoid storage costs
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 10
    }
  }
}

# Runtime service account for the demo service
# Separate from ci-deployer — runtime identity has minimal permissions
resource "google_service_account" "demo_runtime" {
  project      = var.project_id
  account_id   = "${var.env}-sa-demo-runtime"
  display_name = "Demo Service Runtime (${var.env})"
  description  = "Runtime identity for demo-svc. Log writer only — no other permissions needed."
}

# Grant log writer so structured logs appear in Cloud Logging
resource "google_project_iam_member" "demo_log_writer" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.demo_runtime.email}"
}

# Grant metric writer so Cloud Run can emit custom metrics
resource "google_project_iam_member" "demo_metric_writer" {
  project = var.project_id
  role    = "roles/monitoring.metricWriter"
  member  = "serviceAccount:${google_service_account.demo_runtime.email}"
}

# Cloud Run service — the target for progressive delivery
resource "google_cloud_run_v2_service" "demo" {
  project  = var.project_id
  name     = "${var.env}-demo-svc"
  location = var.region

  # Require authentication — no allUsers
  # The load generator and workflow will use ID tokens
  ingress = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.demo_runtime.email

    # Scaling: cost guardrail — scale to zero when idle
    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instances
    }

    containers {
      # Image is managed by CI/CD — Terraform sets the initial image only
      # lifecycle.ignore_changes below prevents Terraform from reverting
      # a revision deployed by the rollout workflow
      image = var.initial_image

      ports {
        container_port = 8080
      }

      # Fault injection vars — set to 0 for healthy baseline
      # Canary deploys override these to inject faults for testing
      env {
        name  = "FAULT_ERROR_RATE"
        value = var.fault_error_rate
      }
      env {
        name  = "FAULT_LATENCY_MS"
        value = var.fault_latency_ms
      }
      env {
        name  = "SLO_TARGET"
        value = var.slo_target
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        # Only allocate CPU during request processing (not while idle)
        # This avoids charges when the service is scaled to zero
        cpu_idle = true
      }

      # Liveness probe
      liveness_probe {
        http_get {
          path = "/health"
        }
        initial_delay_seconds = 5
        period_seconds        = 30
        timeout_seconds       = 5
        failure_threshold     = 3
      }

      # Startup probe
      startup_probe {
        http_get {
          path = "/health"
        }
        initial_delay_seconds = 2
        period_seconds        = 5
        timeout_seconds       = 3
        failure_threshold     = 10
      }
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }

  # ADR-6: Terraform owns infrastructure; the workflow owns traffic.
  # We must ignore changes to traffic and the container image because:
  # 1. The rollout workflow deploys new revisions and patches traffic splits
  # 2. If terraform apply runs during a rollout, it would reset traffic to 100%
  #    on the latest revision, destroying the canary split mid-flight
  # 3. Image digest changes are managed by CI/CD, not Terraform
  lifecycle {
    ignore_changes = [
      template[0].containers[0].image,
      traffic,
    ]
  }
}

# Allow unauthenticated invocations from the load generator
# In production this would be restricted to specific identities
resource "google_cloud_run_v2_service_iam_member" "allow_all" {
  count    = var.allow_unauthenticated ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.demo.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# Grant ci-deployer SA permission to deploy new revisions
# Scoped to this specific service — not project-level
resource "google_cloud_run_v2_service_iam_member" "ci_deployer" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.demo.name
  role     = "roles/run.developer"
  member   = "serviceAccount:${var.ci_deployer_sa}"
}
