# ---- Platform app keys (filled in later by the owner; see docs/PLATFORM-SETUP.md) -----------------

locals {
  oauth_params = toset(flatten([for p in ["google", "meta", "tiktok"] : ["${p}/client_id", "${p}/client_secret"]]))
}

resource "aws_ssm_parameter" "oauth" {
  for_each = local.oauth_params
  name     = "/cutline/oauth/${each.value}"
  type     = "SecureString"
  value    = "unset"
  lifecycle {
    ignore_changes = [value]
  }
}

data "aws_iam_policy_document" "oauth_read" {
  statement {
    actions   = ["ssm:GetParameters", "ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${local.account_id}:parameter/cutline/oauth/*"]
  }
  statement {
    actions   = ["kms:Decrypt"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "api_social" {
  role   = aws_iam_role.api.id
  name   = "social"
  policy = data.aws_iam_policy_document.api_social.json
}

data "aws_iam_policy_document" "api_social" {
  source_policy_documents = [data.aws_iam_policy_document.oauth_read.json]
  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.worker.arn]
  }
}

resource "aws_iam_role_policy" "worker_social" {
  role   = aws_iam_role.worker.id
  name   = "social"
  policy = data.aws_iam_policy_document.worker_social.json
}

data "aws_iam_policy_document" "worker_social" {
  source_policy_documents = [data.aws_iam_policy_document.oauth_read.json]
  statement {
    actions   = ["dynamodb:PutItem", "dynamodb:Query", "dynamodb:Scan", "dynamodb:DeleteItem"]
    resources = [aws_dynamodb_table.main.arn]
  }
}

# ---- Public OAuth callback (the platforms redirect the browser here) --------------------------------

resource "aws_apigatewayv2_route" "oauth_callback" {
  api_id    = aws_apigatewayv2_api.http.id
  route_key = "GET /api/oauth/{platform}/callback"
  target    = "integrations/${aws_apigatewayv2_integration.api.id}"
}

# ---- Schedules: stats every 6 hours, learning every Monday ----------------------------------------

data "aws_iam_policy_document" "scheduler_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${local.name}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_trust.json
}

resource "aws_iam_role_policy" "scheduler" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.worker.arn }]
  })
}

resource "aws_scheduler_schedule" "stats" {
  name                = "${local.name}-collect-stats"
  schedule_expression = "rate(6 hours)"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_lambda_function.worker.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ task = "collect_stats" })
  }
}

resource "aws_scheduler_schedule" "learn" {
  name                         = "${local.name}-weekly-learning"
  schedule_expression          = "cron(0 6 ? * MON *)"
  schedule_expression_timezone = "Europe/Stockholm"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_lambda_function.worker.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ task = "learn" })
  }
}
