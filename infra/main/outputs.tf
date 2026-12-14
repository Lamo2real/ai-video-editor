output "app_url" {
  value = local.app_origin
}

output "web_bucket" {
  value = aws_s3_bucket.web.bucket
}

output "distribution_id" {
  value = aws_cloudfront_distribution.web.id
}

output "frontend_config" {
  value = jsonencode({
    region           = var.region
    userPoolId       = aws_cognito_user_pool.main.id
    userPoolClientId = aws_cognito_user_pool_client.web.id
    apiBase          = "/api"
  })
}
