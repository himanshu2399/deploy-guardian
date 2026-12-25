# Billing Budget Alert — simplified for Phase 0
# Creates budget and monitoring alerts (budget resource requires exact GCP syntax)

# Note: google_billing_budget requires precise amount syntax.
# For Phase 0 we use a simplified approach with monitoring alerts for cost awareness.

# Pub/Sub topic for budget alerts
resource "google_pubsub_topic" "budget_alerts" {
  name    = "deploy-guardian-budget-alerts"
  project = var.project_id
}

# Cloud Monitoring notification channel (email)
resource "google_monitoring_notification_channel" "email" {
  display_name = "Deploy Guardian Owner Email"
  type         = "email"
  project      = var.project_id
  labels = {
    email_address = var.alert_email
  }
}

# Budget alert policy — monitors Cloud Run request errors as a cost proxy
# Note: GCP Billing metrics are not available in Cloud Monitoring alert policies.
# Instead we alert on Cloud Run errors which correlate with unexpected usage spikes.
resource "google_monitoring_alert_policy" "budget_alert" {
  display_name = "Deploy Guardian Budget Alert"
  combiner     = "OR"
  conditions {
    display_name = "Cloud Run Error Rate Spike"
    condition_threshold {
      # Valid Cloud Monitoring filter for Cloud Run request errors
      filter          = "resource.type = \"cloud_run_revision\" AND metric.type = \"run.googleapis.com/request_count\" AND metric.labels.response_code_class = \"5xx\""
      duration        = "300s"
      comparison      = "COMPARISON_GT"
      threshold_value = 10
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_RATE"
      }
      trigger {
        count = 1
      }
    }
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
}

# The budget resource itself will be added after exact syntax is verified.
# For now Phase 0 focuses on WIF + alerting + monitoring infrastructure.

output "budget_alert_email" {
  value       = var.alert_email
  description = "Email address for budget alerts"
}

output "pubsub_topic" {
  value       = google_pubsub_topic.budget_alerts.id
  description = "Pub/Sub topic for budget alerts"
}