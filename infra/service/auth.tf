# Cognito issues the tokens the app checks. Users are created by an admin only: an open sign-up page on a demo is
# an invitation to bots, and every user counts towards the free tier.
resource "aws_cognito_user_pool" "users" {
  name                = "${var.name}-users"
  deletion_protection = var.deletion_protection ? "ACTIVE" : "INACTIVE"
  username_attributes = ["email"]

  auto_verified_attributes = ["email"]

  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 3
  }

  mfa_configuration = "OPTIONAL"

  software_token_mfa_configuration {
    enabled = true
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

# Scopes come out as "<identifier>/<scope>": notes/read and notes/write, the names the routes check.
resource "aws_cognito_resource_server" "notes" {
  user_pool_id = aws_cognito_user_pool.users.id
  identifier   = "notes"
  name         = "Notes API"

  scope {
    scope_name        = "read"
    scope_description = "List and read your notes"
  }

  scope {
    scope_name        = "write"
    scope_description = "Create and delete your notes"
  }
}

# A public client: no secret to leak, the code flow with PKCE instead. Its id is the app's audience
# (APP_OIDC_AUDIENCE_CLAIM=client_id, since Cognito access tokens have no `aud`).
resource "aws_cognito_user_pool_client" "app" {
  name            = "${var.name}-client"
  user_pool_id    = aws_cognito_user_pool.users.id
  generate_secret = false

  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = concat(["openid", "email"], aws_cognito_resource_server.notes.scope_identifiers)
  callback_urls                        = var.callback_urls
  supported_identity_providers         = ["COGNITO"]
  explicit_auth_flows                  = ["ALLOW_USER_SRP_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]

  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true

  # Short access tokens: a revoked or stolen one stays valid until it expires (THREAT_MODEL limitations).
  access_token_validity  = 60
  id_token_validity      = 60
  refresh_token_validity = 7

  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }
}

resource "aws_cognito_user_pool_domain" "login" {
  # Must be unique across all of Cognito, hence the account id.
  domain       = "${var.name}-${data.aws_caller_identity.current.account_id}"
  user_pool_id = aws_cognito_user_pool.users.id
}

locals {
  issuer = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.users.id}"
}
