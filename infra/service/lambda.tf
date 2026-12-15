data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "app" {
  name               = "${var.name}-app"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
  # Caps the role at its table, its logs and X-Ray, whatever policy is attached (bootstrap/github.tf).
  permissions_boundary = var.permissions_boundary_arn
}

# Only what the repository calls, on this one table, and writing to its own log group (THREAT_MODEL E2).
# No Scan, no BatchGet, nothing on any other table.
data "aws_iam_policy_document" "app" {
  statement {
    sid       = "OwnTableItems"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:DeleteItem", "dynamodb:Query"]
    resources = [aws_dynamodb_table.notes.arn]
  }

  statement {
    sid       = "OwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.app.arn}:*"]
  }
}

# X-Ray's writes can't be scoped to a resource, so they come from AWS's managed write-only policy rather than a
# wildcard in ours.
resource "aws_iam_role_policy_attachment" "xray" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/AWSXRayDaemonWriteAccess"
}

resource "aws_iam_role_policy" "app" {
  name   = "${var.name}-app"
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app.json
}

resource "aws_lambda_function" "app" {
  function_name = var.name
  role          = aws_iam_role.app.arn
  package_type  = "Image"
  image_uri     = var.image_uri
  architectures = ["x86_64"]
  memory_size   = var.lambda_memory_mb
  timeout       = 10

  reserved_concurrent_executions = coalesce(var.lambda_reserved_concurrency, -1)

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.app.name
  }

  # A trace per request through API Gateway, Lambda and DynamoDB. Free up to 100,000 traces a month.
  tracing_config {
    mode = "Active"
  }

  # The same settings as a local run, pointed at Cognito. Production refuses a plain-http issuer at startup.
  environment {
    variables = {
      APP_ENVIRONMENT         = "production"
      APP_TABLE_NAME          = aws_dynamodb_table.notes.name
      APP_OIDC_ISSUER         = local.issuer
      APP_OIDC_JWKS_URL       = "${local.issuer}/.well-known/jwks.json"
      APP_OIDC_AUDIENCE       = aws_cognito_user_pool_client.app.id
      APP_OIDC_AUDIENCE_CLAIM = "client_id"
    }
  }

  depends_on = [aws_iam_role_policy.app, aws_iam_role_policy_attachment.xray]
}
