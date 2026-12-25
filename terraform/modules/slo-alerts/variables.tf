variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "service_name" {
  description = "Cloud Run service name to create SLOs for"
  type        = string
}

variable "env" {
  description = "Environment name (dev or prod)"
  type        = string
  default     = "dev"
}

variable "slo_target" {
  description = "Availability SLO target (e.g. 0.99 = 99%)"
  type        = number
  default     = 0.99
}

variable "latency_slo_target" {
  description = "Latency SLO target (fraction of requests under threshold)"
  type        = number
  default     = 0.95
}

variable "latency_threshold_ms" {
  description = "Latency threshold in milliseconds for the latency SLO"
  type        = number
  default     = 500
}

variable "rolling_window_days" {
  description = "SLO rolling window in days"
  type        = number
  default     = 30
}

variable "fast_burn_threshold" {
  description = "Burn rate multiplier for fast-burn alert (short window)"
  type        = number
  default     = 10
}

variable "slow_burn_threshold" {
  description = "Burn rate multiplier for slow-burn alert (long window)"
  type        = number
  default     = 2
}

variable "notification_channel_ids" {
  description = "List of Cloud Monitoring notification channel IDs"
  type        = list(string)
  default     = []
}