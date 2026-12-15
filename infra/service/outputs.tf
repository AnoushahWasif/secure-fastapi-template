output "api_url" {
  description = "Base URL of the API."
  value       = aws_apigatewayv2_stage.default.invoke_url
}

output "issuer" {
  description = "Token issuer the app trusts."
  value       = local.issuer
}

output "client_id" {
  description = "Cognito app client id; also the app's audience."
  value       = aws_cognito_user_pool_client.app.id
}

output "login_domain" {
  description = "Cognito sign-in domain for the code flow."
  value       = "https://${aws_cognito_user_pool_domain.login.domain}.auth.${var.region}.amazoncognito.com"
}
