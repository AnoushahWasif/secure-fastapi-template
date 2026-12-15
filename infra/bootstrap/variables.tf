variable "region" {
  description = "AWS region for everything except the budget, which is global."
  type        = string
  default     = "eu-west-2"
}

variable "name" {
  description = "Prefix for every resource. The deploy role can only touch resources with this prefix."
  type        = string
  default     = "notes-api"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,30}$", var.name))
    error_message = "Use 3 to 31 lower-case letters, digits or hyphens, starting with a letter."
  }
}

variable "budget_limit_usd" {
  description = "Monthly spend that triggers the alarm. Everything here is meant to stay inside the free tier."
  type        = number
  default     = 5

  validation {
    condition     = var.budget_limit_usd > 0 && var.budget_limit_usd <= 100
    error_message = "Pick a limit between 0 and 100 USD."
  }
}

variable "budget_email" {
  description = "Where the budget alarm goes. Required: an alarm nobody reads protects nothing."
  type        = string

  validation {
    condition     = can(regex("^[^@ ]+@[^@ ]+[.][^@ ]+$", var.budget_email))
    error_message = "Give an email address."
  }
}

variable "images_to_keep" {
  description = "ECR keeps this many images and expires older ones (ARCHITECTURE decision 1)."
  type        = number
  default     = 3
}

variable "github_repository" {
  description = "owner/repo whose deploy workflow may assume the deploy role."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "Use owner/repo, with no wildcards: a pattern would let other repositories deploy."
  }
}

variable "github_environment" {
  description = "The GitHub environment the deploy job runs in. Give it a required reviewer in the repo settings."
  type        = string
  default     = "aws"

  validation {
    condition     = can(regex("^[A-Za-z0-9._-]+$", var.github_environment))
    error_message = "Use a plain environment name, with no wildcards."
  }
}

variable "create_github_oidc_provider" {
  description = "False if the account already has GitHub's OIDC provider (there can be only one per account)."
  type        = bool
  default     = true
}
