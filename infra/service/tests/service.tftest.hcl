# `terraform test` with a mock AWS provider: no credentials and no network, so even `apply` creates nothing. Apply
# is used where an assertion needs a value AWS only assigns on creation, like the user pool id in the issuer.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{}"
    }
  }

  # The provider checks that ARNs look like ARNs, and the mock's random strings don't.
  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/notes-api-app"
    }
  }

  mock_resource "aws_cloudwatch_log_group" {
    defaults = {
      arn = "arn:aws:logs:eu-west-2:123456789012:log-group:/aws/notes-api"
    }
  }

  mock_resource "aws_lambda_function" {
    defaults = {
      arn        = "arn:aws:lambda:eu-west-2:123456789012:function:notes-api"
      invoke_arn = "arn:aws:apigateway:eu-west-2:lambda:path/2015-03-31/functions/arn:aws:lambda:eu-west-2:123456789012:function:notes-api/invocations"
    }
  }

  mock_resource "aws_apigatewayv2_api" {
    defaults = {
      execution_arn = "arn:aws:execute-api:eu-west-2:123456789012:abcdef1234"
    }
  }

  mock_resource "aws_dynamodb_table" {
    defaults = {
      arn = "arn:aws:dynamodb:eu-west-2:123456789012:table/notes-api-notes"
    }
  }
}

variables {
  image_uri                = "123456789012.dkr.ecr.eu-west-2.amazonaws.com/notes-api@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  permissions_boundary_arn = "arn:aws:iam::123456789012:policy/notes-api-app-boundary"
}

run "the_app_runs_in_production_against_cognito" {
  command = apply

  assert {
    condition     = aws_lambda_function.app.environment[0].variables["APP_ENVIRONMENT"] == "production"
    error_message = "The Lambda must run with APP_ENVIRONMENT=production, which refuses a plain-http issuer."
  }

  assert {
    condition     = aws_lambda_function.app.environment[0].variables["APP_OIDC_AUDIENCE_CLAIM"] == "client_id"
    error_message = "Cognito access tokens have no aud; the app must check client_id."
  }

  assert {
    condition     = startswith(aws_lambda_function.app.environment[0].variables["APP_OIDC_JWKS_URL"], "https://cognito-idp.eu-west-2.amazonaws.com/")
    error_message = "Keys must come from Cognito over https."
  }
}

run "limits_that_cap_the_bill_are_set" {
  command = apply

  assert {
    condition     = aws_apigatewayv2_stage.default.default_route_settings[0].throttling_rate_limit == 10
    error_message = "The API must be throttled."
  }

  assert {
    condition     = aws_dynamodb_table.notes.billing_mode == "PROVISIONED" && aws_dynamodb_table.notes.read_capacity == 5
    error_message = "The table must stay on free-tier provisioned capacity."
  }

  assert {
    condition     = aws_lambda_function.app.reserved_concurrent_executions == -1
    error_message = "Unreserved by default, so a new account with a quota of 10 can still deploy."
  }

  assert {
    condition     = aws_lambda_function.app.tracing_config[0].mode == "Active"
    error_message = "X-Ray tracing must be on."
  }

  assert {
    condition     = aws_cloudwatch_log_group.app.retention_in_days == 30 && aws_cloudwatch_log_group.access.retention_in_days == 30
    error_message = "Logs are kept 30 days (THREAT_MODEL R1)."
  }
}

run "the_app_role_carries_the_boundary" {
  command = apply

  assert {
    condition     = aws_iam_role.app.permissions_boundary == "arn:aws:iam::123456789012:policy/notes-api-app-boundary"
    error_message = "Without the boundary the deploy role can't create the app role, and nothing caps it."
  }
}

run "the_cognito_client_has_no_secret_and_no_open_sign_up" {
  command = apply

  assert {
    condition     = aws_cognito_user_pool_client.app.generate_secret == false
    error_message = "A public client with PKCE; a secret would end up in the state."
  }

  assert {
    condition     = aws_cognito_user_pool.users.admin_create_user_config[0].allow_admin_create_user_only
    error_message = "Only an admin may create users."
  }
}

run "a_reserved_concurrency_is_passed_through" {
  command = apply

  variables {
    lambda_reserved_concurrency = 5
  }

  assert {
    condition     = aws_lambda_function.app.reserved_concurrent_executions == 5
    error_message = "A set reservation must reach the function."
  }
}

run "an_image_by_tag_is_refused" {
  command = plan

  variables {
    image_uri = "123456789012.dkr.ecr.eu-west-2.amazonaws.com/notes-api:latest"
  }

  expect_failures = [var.image_uri]
}

run "an_image_from_outside_ecr_is_refused" {
  command = plan

  variables {
    image_uri = "docker.io/library/notes-api@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  }

  expect_failures = [var.image_uri]
}
