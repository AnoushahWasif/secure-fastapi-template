terraform {
  required_version = ">= 1.10, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # The bucket comes from the bootstrap stack's output, at init:
  #   terraform init -backend-config="bucket=<state_bucket>"
  # use_lockfile keeps a lock object next to the state (Terraform 1.10+), so no DynamoDB lock table.
  backend "s3" {
    key          = "service/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = var.name
      ManagedBy = "terraform"
      Stack     = "service"
    }
  }
}

data "aws_caller_identity" "current" {}
