resource "aws_cognito_user_pool" "main" {
  name                     = local.name
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  deletion_protection      = "ACTIVE"

  password_policy {
    minimum_length                   = 10
    require_lowercase                = false
    require_uppercase                = false
    require_numbers                  = false
    require_symbols                  = false
    temporary_password_validity_days = 7
  }

  # Only the owner adds people (users.py). Cognito then emails them an invite link (emails.py).
  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  lambda_config {
    pre_sign_up    = aws_lambda_function.presignup.arn
    custom_message = aws_lambda_function.emails.arn
  }
}

resource "aws_cognito_user_pool_client" "web" {
  name                          = "${local.name}-web"
  user_pool_id                  = aws_cognito_user_pool.main.id
  generate_secret               = false
  explicit_auth_flows           = ["ALLOW_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH", "ALLOW_USER_SRP_AUTH"]
  prevent_user_existence_errors = "ENABLED"
  # Minutes to choose a password after opening the invite link (Cognito's default is 3).
  auth_session_validity  = 15
  id_token_validity      = 60
  access_token_validity  = 60
  refresh_token_validity = 90
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "days"
  }
}

resource "aws_lambda_permission" "cognito_presignup" {
  statement_id  = "cognito"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.presignup.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.main.arn
}

resource "aws_lambda_permission" "cognito_emails" {
  statement_id  = "cognito"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.emails.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.main.arn
}

# The emails link to the site. The pool cannot reference CloudFront directly (CloudFront depends on the
# API, whose authorizer depends on the pool), so the address goes through SSM and is read at run time.
resource "aws_ssm_parameter" "app_origin" {
  name  = "/cutline/app-origin"
  type  = "String"
  value = local.app_origin
}

resource "aws_lambda_function" "emails" {
  function_name = "${local.name}-emails"
  role          = aws_iam_role.presignup.arn
  runtime       = "python3.12"
  handler       = "cutline.emails.handler"
  memory_size   = 256
  timeout       = 5
  s3_bucket     = aws_s3_object.api_zip.bucket
  s3_key        = aws_s3_object.api_zip.key
  environment {
    variables = {
      ORIGIN_PARAM = aws_ssm_parameter.app_origin.name
    }
  }
}
