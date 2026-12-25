variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region"
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Environment name (dev or prod)"
  type        = string
  default     = "dev"
}

variable "billing_account_id" {
  description = "GCP billing account ID (format: 01XXXX-XXXXXX-XXXXXX)"
  type        = string
}

variable "alert_email" {
  description = "Email address for budget alerts"
  type        = string
}

variable "budget_amount" {
  description = "Monthly budget limit in USD"
  type        = number
  default     = 10
}

variable "repository" {
  description = "GitHub repository (owner/repo)"
  type        = string
}

variable "repository_owner" {
  description = "GitHub repository owner"
  type        = string
  default     = "himanshu2399"
}

variable "branch" {
  description = "GitHub branch that can deploy"
  type        = string
  default     = "main"
}

# Phase 1: Demo Service Variables
variable "fault_error_rate" {
  description = "Probability (0-1) of returning a 500 error. 0 = healthy baseline."
  type        = string
  default     = "0"
}

variable "fault_latency_ms" {
  description = "Additional latency in milliseconds. 0 = no extra latency."
  type        = string
  default     = "0"
}

variable "slo_target" {
  description = "SLO target for the service (e.g. 0.99 = 99% availability)."
  type        = string
  default     = "0.99"
}

variable "max_instances" {
  description = "Maximum number of Cloud Run instances. Keep low for cost safety."
  type        = number
  default     = 3
}

variable "allow_unauthenticated" {
  description = "Allow unauthenticated invocations. True for demo; false for production."
  type        = bool
  default     = true
}

# Phase 1: SLO Alert Variables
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