terraform {
  # 1.10 brings S3 native lock files, so the service stack's state needs no DynamoDB lock table.
  required_version = ">= 1.10, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # Local state: this stack creates the bucket the other stack keeps its state in. After the first apply it can be
  # moved into that bucket with `terraform init -migrate-state` (docs/DEPLOY.md, day 8).
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = var.name
      ManagedBy = "terraform"
      Stack     = "bootstrap"
    }
  }
}
