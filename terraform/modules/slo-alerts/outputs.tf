output "availability_slo_name" {
  value       = google_monitoring_slo.availability.name
  description = "Availability SLO resource name"
}

output "latency_slo_name" {
  value       = google_monitoring_slo.latency.name
  description = "Latency SLO resource name"
}

output "fast_burn_alert_name" {
  value       = google_monitoring_alert_policy.fast_burn.name
  description = "Fast burn alert policy name"
}

output "slow_burn_alert_name" {
  value       = google_monitoring_alert_policy.slow_burn.name
  description = "Slow burn alert policy name"
}