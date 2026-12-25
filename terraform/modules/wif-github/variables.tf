variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "repository" {
  description = "GitHub repository name (owner/repo) for WIF attribute condition"
  type        = string
}

variable "repository_owner" {
  description = "GitHub repository owner/organization"
  type        = string
  default     = "himanshu2399"
}

variable "branch" {
  description = "GitHub branch that can deploy (typically 'main')"
  type        = string
  default     = "main"
}

variable "attribute_condition" {
  description = "WIF attribute condition"
  type        = string
  default     = "assert.repository == \"himanshu2399/deploy-guardian\" && assert.ref == \"refs/heads/main\""
}