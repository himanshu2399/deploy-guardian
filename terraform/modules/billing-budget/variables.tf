variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "billing_account_id" {
  description = "GCP billing account ID (format: 01XXXX-XXXXXX-XXXXXX)"
  type        = string
}

variable "billing_account_sa" {
  description = "Service account for billing account to publish to Pub/Sub"
  type        = string
  default     = "cloudbilling.gserviceaccount.com"
}

variable "alert_email" {
  description = "Email address for budget alerts"
  type        = string
}

variable "budget_amount" {
  description = "Monthly budget limit in USD"
  type        = number
  default     = 10
  nullable    = false
}