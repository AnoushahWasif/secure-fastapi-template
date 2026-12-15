# How the deploy workflow reaches AWS: GitHub signs a short-lived OIDC token for the job, and AWS swaps it for this
# role's credentials. No access keys are stored anywhere (THREAT_MODEL S5).

# An account can have only one provider for this URL. If another project already made it, set
# create_github_oidc_provider = false and this one is looked up instead.
resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_github_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_github_oidc_provider ? 0 : 1
  url   = "https://token.actions.githubusercontent.com"
}

locals {
  account_id   = data.aws_caller_identity.current.account_id
  github_oidc  = var.create_github_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn
  app_role_arn = "arn:aws:iam::${local.account_id}:role/${var.name}-app"

  # Only jobs in this repository's protected environment, which needs a reviewer, can assume the role. A branch,
  # a pull request or a fork gets a different `sub` and is refused.
  deploy_trust = {
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.github_oidc }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${var.github_repository}:environment:${var.github_environment}"
        }
      }
    }]
  }

  # The most the app role can ever do, whatever the deploy role writes into it: its own table's items, its own
  # logs and X-Ray. The deploy role can't create or change the app role without this attached.
  app_boundary = {
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "OwnTableItems"
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:DeleteItem", "dynamodb:Query"]
        Resource = "arn:aws:dynamodb:${var.region}:${local.account_id}:table/${var.name}-notes"
      },
      {
        Sid      = "OwnLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/lambda/${var.name}:*"
      },
      {
        # X-Ray writes have no resource-level permissions.
        Sid      = "Tracing"
        Effect   = "Allow"
        Action   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets", "xray:GetSamplingStatisticSummaries"]
        Resource = "*"
      },
    ]
  }

  with_boundary = { StringEquals = { "iam:PermissionsBoundary" = aws_iam_policy.app_boundary.arn } }

  # What `terraform apply` in infra/service needs, and no more. Named resources wherever AWS allows it.
  deploy_permissions = {
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "StateBucket"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.state.arn
      },
      {
        Sid      = "ServiceState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.state.arn}/service/*"
      },
      {
        # Logging in to ECR has no resource-level permission; the push itself is limited to our repository.
        Sid      = "EcrLogin"
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Sid    = "EcrPush"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:DescribeImages",
          "ecr:GetDownloadUrlForLayer", "ecr:GetRepositoryPolicy", "ecr:SetRepositoryPolicy",
        ]
        Resource = aws_ecr_repository.app.arn
      },
      {
        Sid    = "Table"
        Effect = "Allow"
        Action = [
          "dynamodb:CreateTable", "dynamodb:DeleteTable", "dynamodb:DescribeTable", "dynamodb:UpdateTable",
          "dynamodb:DescribeContinuousBackups", "dynamodb:DescribeTimeToLive", "dynamodb:ListTagsOfResource",
          "dynamodb:TagResource", "dynamodb:UntagResource",
        ]
        Resource = "arn:aws:dynamodb:${var.region}:${local.account_id}:table/${var.name}-notes"
      },
      {
        Sid    = "LogGroups"
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy", "logs:DeleteRetentionPolicy",
          "logs:ListTagsForResource", "logs:TagResource", "logs:UntagResource", "logs:CreateLogDelivery",
        ]
        Resource = [
          "arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/lambda/${var.name}",
          "arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/lambda/${var.name}:*",
          "arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/apigateway/${var.name}",
          "arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/apigateway/${var.name}:*",
        ]
      },
      {
        # Listing log groups and setting up API Gateway's log delivery have no resource-level permissions.
        Sid      = "LogDescribe"
        Effect   = "Allow"
        Action   = ["logs:DescribeLogGroups", "logs:DescribeResourcePolicies", "logs:PutResourcePolicy", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery", "logs:ListLogDeliveries"]
        Resource = "*"
      },
      {
        Sid    = "AppRoleRead"
        Effect = "Allow"
        Action = [
          "iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies",
          "iam:ListInstanceProfilesForRole", "iam:DeleteRole", "iam:TagRole", "iam:UntagRole",
          "iam:DeleteRolePolicy", "iam:UpdateAssumeRolePolicy",
        ]
        Resource = local.app_role_arn
      },
      {
        # Creating the role, or giving it any permission, only works with the boundary on it.
        Sid       = "AppRoleWriteWithBoundary"
        Effect    = "Allow"
        Action    = ["iam:CreateRole", "iam:PutRolePolicy", "iam:AttachRolePolicy", "iam:DetachRolePolicy"]
        Resource  = local.app_role_arn
        Condition = local.with_boundary
      },
      {
        Sid      = "PassAppRoleToLambda"
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = local.app_role_arn
        Condition = {
          StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" }
        }
      },
      {
        Sid    = "Function"
        Effect = "Allow"
        Action = [
          "lambda:CreateFunction", "lambda:DeleteFunction", "lambda:GetFunction", "lambda:GetFunctionConfiguration",
          "lambda:UpdateFunctionCode", "lambda:UpdateFunctionConfiguration", "lambda:PutFunctionConcurrency",
          "lambda:DeleteFunctionConcurrency", "lambda:GetFunctionCodeSigningConfig", "lambda:ListVersionsByFunction",
          "lambda:AddPermission", "lambda:RemovePermission", "lambda:GetPolicy", "lambda:TagResource",
          "lambda:UntagResource", "lambda:ListTags",
        ]
        Resource = "arn:aws:lambda:${var.region}:${local.account_id}:function:${var.name}"
      },
      {
        # HTTP API ids are random, so API Gateway can't be scoped by name: limited to this region's APIs.
        Sid      = "HttpApi"
        Effect   = "Allow"
        Action   = ["apigateway:GET", "apigateway:POST", "apigateway:PUT", "apigateway:PATCH", "apigateway:DELETE"]
        Resource = ["arn:aws:apigateway:${var.region}::/apis", "arn:aws:apigateway:${var.region}::/apis/*", "arn:aws:apigateway:${var.region}::/tags/*"]
      },
      {
        # User pool ids are random too. Creating one must carry this project's tag, and every other action only
        # works on a pool that has it, so other pools in the account are out of reach.
        Sid       = "UserPoolCreate"
        Effect    = "Allow"
        Action    = ["cognito-idp:CreateUserPool", "cognito-idp:TagResource"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestTag/Project" = var.name } }
      },
      {
        Sid    = "UserPool"
        Effect = "Allow"
        Action = [
          "cognito-idp:DeleteUserPool", "cognito-idp:DescribeUserPool", "cognito-idp:UpdateUserPool",
          "cognito-idp:GetUserPoolMfaConfig", "cognito-idp:SetUserPoolMfaConfig",
          "cognito-idp:CreateUserPoolClient", "cognito-idp:DeleteUserPoolClient",
          "cognito-idp:DescribeUserPoolClient", "cognito-idp:UpdateUserPoolClient",
          "cognito-idp:CreateResourceServer", "cognito-idp:DeleteResourceServer",
          "cognito-idp:DescribeResourceServer", "cognito-idp:UpdateResourceServer",
          "cognito-idp:CreateUserPoolDomain", "cognito-idp:DeleteUserPoolDomain",
          "cognito-idp:ListTagsForResource", "cognito-idp:UntagResource",
        ]
        Resource  = "arn:aws:cognito-idp:${var.region}:${local.account_id}:userpool/*"
        Condition = { StringEquals = { "aws:ResourceTag/Project" = var.name } }
      },
      {
        # Looking a domain up by name has no resource-level permission.
        Sid      = "UserPoolDomainLookup"
        Effect   = "Allow"
        Action   = ["cognito-idp:DescribeUserPoolDomain"]
        Resource = "*"
      },
    ]
  }
}

resource "aws_iam_policy" "app_boundary" {
  name        = "${var.name}-app-boundary"
  description = "Ceiling for the app's Lambda role. The deploy role can't create or change that role without it."
  policy      = jsonencode(local.app_boundary)
}

resource "aws_iam_role" "deploy" {
  name                 = "${var.name}-deploy"
  description          = "Assumed by the ${var.github_environment} environment of ${var.github_repository} to apply infra/service."
  assume_role_policy   = jsonencode(local.deploy_trust)
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "deploy" {
  name   = "${var.name}-deploy"
  role   = aws_iam_role.deploy.id
  policy = jsonencode(local.deploy_permissions)
}
