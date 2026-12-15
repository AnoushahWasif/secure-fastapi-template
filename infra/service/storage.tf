# Same keys and capacity as app/notes/storage.py creates in DynamoDB Local.
# Encrypted at rest with an AWS-managed key. A customer managed KMS key costs about 1 USD a month, which this
# free-tier template doesn't spend by default; the same call as the state bucket (.trivyignore.yaml).
# nosemgrep: terraform.aws.security.aws-dynamodb-table-unencrypted.aws-dynamodb-table-unencrypted
resource "aws_dynamodb_table" "notes" {
  name      = "${var.name}-notes"
  hash_key  = "owner"
  range_key = "note_id"

  # Inside the always-free 25 read and 25 write units; on-demand isn't in the free tier (ARCHITECTURE decision 2).
  billing_mode   = "PROVISIONED"
  read_capacity  = 5
  write_capacity = 5

  deletion_protection_enabled = var.deletion_protection

  attribute {
    name = "owner"
    type = "S"
  }

  attribute {
    name = "note_id"
    type = "S"
  }

  server_side_encryption {
    enabled = true
  }
}
