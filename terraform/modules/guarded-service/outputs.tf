output "service_url" {
  value       = google_cloud_run_v2_service.demo.uri
  description = "Cloud Run service URL"
}

output "service_name" {
  value       = google_cloud_run_v2_service.demo.name
  description = "Cloud Run service name"
}

output "runtime_sa_email" {
  value       = google_service_account.demo_runtime.email
  description = "Runtime service account email"
}

output "registry_url" {
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
  description = "Artifact Registry URL for pushing images"
}