output "state_bucket" {
  description = "Pass to the service stack: terraform init -backend-config=\"bucket=<this>\"."
  value       = aws_s3_bucket.state.bucket
}

output "ecr_repository_url" {
  description = "Where the deploy workflow pushes the app image."
  value       = aws_ecr_repository.app.repository_url
}

output "deploy_role_arn" {
  description = "Set as AWS_DEPLOY_ROLE_ARN in the repo's aws environment."
  value       = aws_iam_role.deploy.arn
}

output "app_permissions_boundary_arn" {
  description = "Pass to the service stack as permissions_boundary_arn."
  value       = aws_iam_policy.app_boundary.arn
}
