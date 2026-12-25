variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region"
  type        = string
  default     = "us-central1"
}

variable "env" {
  description = "Environment name (dev or prod)"
  type        = string
  default     = "dev"
}

variable "initial_image" {
  description = "Initial container image for the Cloud Run service. CI/CD will deploy subsequent revisions."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello:latest"
}

variable "max_instances" {
  description = "Maximum number of Cloud Run instances. Keep low for cost safety."
  type        = number
  default     = 3
}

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

variable "ci_deployer_sa" {
  description = "Service account email for CI/CD deployer (sa-ci-deployer)."
  type        = string
}

variable "allow_unauthenticated" {
  description = "Allow unauthenticated invocations. True for demo; false for production."
  type        = bool
  default     = true
}