output "state_bucket" {
  description = "Pass to the service stack: terraform init -backend-config=\"bucket=<this>\"."
  value       = aws_s3_bucket.state.bucket
}

output "ecr_repository_url" {
  description = "Where the deploy workflow pushes the app image."
  value       = aws_ecr_repository.app.repository_url
}
