output "alert_email" {
  value       = google_monitoring_notification_channel.email.display_name
  description = "Display name of the email notification channel"
}