variable "subscription_id" {
  type        = string
  description = "Azure subscription dedicated or explicitly assigned to this lab."
  sensitive   = true
}

variable "prefix" {
  type        = string
  description = "Globally unique lower-case name stem between five and fifteen characters."
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{4,14}$", var.prefix))
    error_message = "Use five to fifteen lowercase alphanumeric characters starting with a letter."
  }
}

variable "location" {
  type    = string
  default = "westeurope"
}

variable "budget_email" {
  type      = string
  sensitive = true
}

variable "budget_amount" {
  type        = number
  description = "Approved monthly lab budget in the subscription billing currency."
  validation {
    condition     = var.budget_amount > 0
    error_message = "A positive lab budget is required."
  }
}

variable "budget_start_utc" {
  type        = string
  description = "First day of the budget's initial month in UTC (ISO 8601)."
  validation {
    condition     = can(regex("^[0-9]{4}-[0-9]{2}-01T00:00:00Z$", var.budget_start_utc))
    error_message = "Provide an ISO budget month start at 00:00:00 UTC."
  }
}

variable "cost_approved" {
  type        = bool
  default     = false
  description = "True only after explicit approval of the deployment's potential costs."
}

variable "deploy_app_service" {
  type    = bool
  default = false
}

variable "deploy_aks" {
  type    = bool
  default = false
}

variable "serving_image" {
  type        = string
  default     = null
  nullable    = true
  description = "Immutable repository@sha256:digest reference already stored in the dedicated ACR."
  validation {
    condition     = var.serving_image == null || can(regex("^[a-z0-9/_-]+@sha256:[a-f0-9]{64}$", var.serving_image))
    error_message = "Use an image reference pinned to a SHA-256 digest."
  }
}

variable "operator_subnet_id" {
  type        = string
  default     = null
  nullable    = true
  description = "Optional trusted subnet for Workspace access when public access is disabled."
}
