variable "region" {
  description = "AWS region. Must match the bootstrap stack's, where the image lives."
  type        = string
  default     = "eu-west-2"
}

variable "name" {
  description = "Prefix for every resource; the same as the bootstrap stack's."
  type        = string
  default     = "notes-api"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,30}$", var.name))
    error_message = "Use 3 to 31 lower-case letters, digits or hyphens, starting with a letter."
  }
}

variable "image_uri" {
  description = "The app image in ECR, by digest: <repository url>@sha256:<64 hex>. Tags aren't accepted."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}[.]dkr[.]ecr[.][a-z0-9-]+[.]amazonaws[.]com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$", var.image_uri))
    error_message = "Give an ECR image by digest (...@sha256:<64 hex>), so the image that was scanned is the one that runs."
  }
}

variable "throttle_rate" {
  description = "Steady requests per second for the whole API (THREAT_MODEL D1)."
  type        = number
  default     = 10
}

variable "throttle_burst" {
  description = "Requests the API accepts in a burst above the steady rate."
  type        = number
  default     = 20
}

variable "lambda_memory_mb" {
  description = "Lambda memory. 512 MB starts the app in about a second and stays well inside the free tier."
  type        = number
  default     = 512
}

variable "lambda_reserved_concurrency" {
  description = "Caps concurrent Lambdas, and with them the bill. Null leaves it unreserved: new accounts often have a concurrency quota of 10, and AWS refuses any reservation that leaves fewer than 10 unreserved."
  type        = number
  default     = null
}

variable "log_retention_days" {
  description = "How long the app and access logs are kept (THREAT_MODEL R1)."
  type        = number
  default     = 30
}

variable "callback_urls" {
  description = "Where Cognito may send users back after sign-in (code flow with PKCE)."
  type        = list(string)
  default     = ["http://localhost:8080/callback"]
}

variable "deletion_protection" {
  description = "Stops the table and user pool from being deleted by terraform destroy. Turn off only to tear the demo down."
  type        = bool
  default     = true
}

variable "permissions_boundary_arn" {
  description = "The bootstrap stack's app_permissions_boundary_arn. The deploy role can't create the app role without it."
  type        = string

  validation {
    condition     = can(regex("^arn:aws:iam::[0-9]{12}:policy/.+$", var.permissions_boundary_arn))
    error_message = "Give the boundary policy's ARN from the bootstrap stack's outputs."
  }
}
