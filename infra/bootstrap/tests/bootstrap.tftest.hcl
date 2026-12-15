# `terraform test` with a mock AWS provider: no credentials, no network, nothing created. The deploy role's policies
# are written with jsonencode, so these tests read the real statements, not a mock.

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

  mock_data "aws_iam_openid_connect_provider" {
    defaults = {
      arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    }
  }

  mock_resource "aws_iam_openid_connect_provider" {
    defaults = {
      arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    }
  }

  mock_resource "aws_s3_bucket" {
    defaults = {
      arn = "arn:aws:s3:::notes-api-tfstate-123456789012"
    }
  }

  mock_resource "aws_ecr_repository" {
    defaults = {
      arn = "arn:aws:ecr:eu-west-2:123456789012:repository/notes-api"
    }
  }

  mock_resource "aws_iam_policy" {
    defaults = {
      arn = "arn:aws:iam::123456789012:policy/notes-api-app-boundary"
    }
  }

  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/notes-api-deploy"
    }
  }
}

variables {
  budget_email      = "alerts@example.com"
  github_repository = "example-owner/example-repo"
}

run "only_the_repos_protected_environment_can_assume_the_deploy_role" {
  command = apply

  assert {
    condition     = jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:example-owner/example-repo:environment:aws"
    error_message = "The trust must name one repository and one environment."
  }

  assert {
    condition     = jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    error_message = "The token's audience must be STS."
  }

  assert {
    condition     = length(jsondecode(aws_iam_role.deploy.assume_role_policy).Statement) == 1
    error_message = "One trust statement, nothing else."
  }
}

run "no_action_in_the_deploy_policy_is_a_wildcard" {
  command = apply

  assert {
    condition = alltrue(flatten([
      for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement : [for a in flatten([s.Action]) : !strcontains(a, "*")]
    ]))
    error_message = "Every action must be named."
  }
}

run "every_iam_write_needs_the_boundary_and_only_touches_the_app_role" {
  command = apply

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement :
      try(s.Condition.StringEquals["iam:PermissionsBoundary"], "") == aws_iam_policy.app_boundary.arn
      if length(setintersection(toset(flatten([s.Action])), toset(["iam:CreateRole", "iam:PutRolePolicy", "iam:AttachRolePolicy"]))) > 0
    ])
    error_message = "Creating the app role or adding to it must require the boundary."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement :
      s.Resource == "arn:aws:iam::123456789012:role/notes-api-app"
      if anytrue([for a in flatten([s.Action]) : startswith(a, "iam:")])
    ])
    error_message = "IAM actions may only touch the app role: never the deploy role itself."
  }
}

run "the_boundary_itself_cant_be_changed_or_removed" {
  command = apply

  assert {
    condition = length(setintersection(
      toset(flatten([for s in jsondecode(aws_iam_role_policy.deploy.policy).Statement : flatten([s.Action])])),
      toset([
        "iam:PutRolePermissionsBoundary", "iam:DeleteRolePermissionsBoundary", "iam:CreatePolicyVersion",
        "iam:SetDefaultPolicyVersion", "iam:DeletePolicy", "iam:CreatePolicy",
      ])
    )) == 0
    error_message = "The deploy role must not be able to rewrite or drop the boundary."
  }
}

run "the_boundary_caps_the_app_at_its_table_logs_and_tracing" {
  command = apply

  assert {
    condition     = [for s in jsondecode(aws_iam_policy.app_boundary.policy).Statement : s.Sid] == ["OwnTableItems", "OwnLogs", "Tracing"]
    error_message = "The boundary must hold exactly these three statements."
  }

  assert {
    condition     = jsondecode(aws_iam_policy.app_boundary.policy).Statement[0].Resource == "arn:aws:dynamodb:eu-west-2:123456789012:table/notes-api-notes"
    error_message = "Table access must be limited to the notes table."
  }
}

run "budget_alarms_on_actual_and_forecast_spend" {
  command = apply

  assert {
    condition     = toset([for n in aws_budgets_budget.monthly.notification : n.notification_type]) == toset(["ACTUAL", "FORECASTED"])
    error_message = "Alarm on actual and on forecast spend."
  }
}

run "an_existing_github_provider_is_reused" {
  command = apply

  variables {
    create_github_oidc_provider = false
  }

  assert {
    condition     = length(aws_iam_openid_connect_provider.github) == 0
    error_message = "No second provider when one exists."
  }

  assert {
    condition     = jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Principal.Federated == "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    error_message = "The trust must point at the existing provider."
  }
}

run "a_repository_pattern_is_refused" {
  command = plan

  variables {
    github_repository = "example-owner/*"
  }

  expect_failures = [var.github_repository]
}

run "an_environment_pattern_is_refused" {
  command = plan

  variables {
    github_environment = "*"
  }

  expect_failures = [var.github_environment]
}

run "a_bad_budget_email_is_refused" {
  command = plan

  variables {
    budget_email = "not-an-email"
  }

  expect_failures = [var.budget_email]
}
