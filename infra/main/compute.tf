data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_s3_object" "api_zip" {
  bucket      = aws_s3_bucket.artifacts.id
  key         = "lambda/api-${filemd5(var.api_zip)}.zip"
  source      = var.api_zip
  source_hash = filemd5(var.api_zip)
}

resource "aws_s3_object" "worker_zip" {
  bucket      = aws_s3_bucket.artifacts.id
  key         = "lambda/worker-${filemd5(var.worker_zip)}.zip"
  source      = var.worker_zip
  source_hash = filemd5(var.worker_zip)
}

locals {
  common_env = {
    TABLE_NAME     = aws_dynamodb_table.main.name
    MEDIA_BUCKET   = aws_s3_bucket.media.bucket
    BEDROCK_REGION = var.bedrock_region
    MODEL_ID       = var.model_id
  }
}

# ---- API -------------------------------------------------------------------------------------------

resource "aws_iam_role" "api" {
  name               = "${local.name}-api"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

data "aws_iam_policy_document" "api" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.api.arn}:*"]
  }
  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Query"]
    resources = [aws_dynamodb_table.main.arn]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.media.arn}/users/*", "${aws_s3_bucket.media.arn}/uploads/*"]
  }
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.media.arn]
  }
  statement {
    actions   = ["states:StartExecution"]
    resources = [aws_sfn_state_machine.pipeline.arn]
  }
  statement {
    actions = ["cognito-idp:ListUsers", "cognito-idp:AdminEnableUser", "cognito-idp:AdminDisableUser",
      "cognito-idp:AdminDeleteUser", "cognito-idp:AdminUserGlobalSignOut", "cognito-idp:AdminCreateUser",
    "cognito-idp:AdminUpdateUserAttributes"]
    resources = [aws_cognito_user_pool.main.arn]
  }
  statement {
    # A tiny request per model shows in Settings which models this account can reach.
    actions = ["bedrock:InvokeModel"]
    resources = [
      "arn:aws:bedrock:*::foundation-model/anthropic.*",
      "arn:aws:bedrock:*::foundation-model/openai.*",
      "arn:aws:bedrock:*:${local.account_id}:inference-profile/*",
      "arn:aws:bedrock:::inference-profile/*",
    ]
  }
  statement {
    actions   = ["aws-marketplace:ViewSubscriptions", "aws-marketplace:Subscribe"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "api" {
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${local.name}-api"
  retention_in_days = 30
}

resource "aws_lambda_function" "api" {
  function_name = "${local.name}-api"
  role          = aws_iam_role.api.arn
  runtime       = "python3.12"
  handler       = "cutline.api.handler"
  architectures = ["x86_64"]
  memory_size   = 1024
  timeout       = 15
  s3_bucket     = aws_s3_object.api_zip.bucket
  s3_key        = aws_s3_object.api_zip.key
  environment {
    variables = merge(local.common_env, {
      STATE_MACHINE_ARN = aws_sfn_state_machine.pipeline.arn
      APP_ORIGIN        = local.app_origin
      WORKER_FUNCTION   = aws_lambda_function.worker.function_name
      USER_POOL_ID      = aws_cognito_user_pool.main.id
      OWNER_EMAIL       = var.owner_email
      ALLOWED_EMAILS    = var.allowed_emails
    })
  }
  depends_on = [aws_cloudwatch_log_group.api]
}

# ---- Worker (ffmpeg + Bedrock) ---------------------------------------------------------------------

resource "aws_iam_role" "worker" {
  name               = "${local.name}-worker"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

data "aws_iam_policy_document" "worker" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.worker.arn}:*"]
  }
  statement {
    # PutItem: it queues jobs for the person's computer.
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.main.arn]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.media.arn}/users/*", "${aws_s3_bucket.media.arn}/uploads/*"]
  }
  statement {
    # The raw video from DaVinci Resolve is removed once the final one is stored, and a final one that
    # nobody waits for any more is removed too.
    actions   = ["s3:DeleteObject"]
    resources = ["${aws_s3_bucket.media.arn}/uploads/*", "${aws_s3_bucket.media.arn}/users/*/projects/*/renders/*"]
  }
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.media.arn]
  }
  statement {
    actions   = ["transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob"]
    resources = ["*"]
  }
  statement {
    actions = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = [
      "arn:aws:bedrock:*::foundation-model/anthropic.*",
      "arn:aws:bedrock:*::foundation-model/openai.*",
      "arn:aws:bedrock:*:${local.account_id}:inference-profile/*",
      "arn:aws:bedrock:::inference-profile/*",
    ]
  }
  statement {
    # Lets Bedrock enable a model (Anthropic or OpenAI) on first use.
    actions   = ["aws-marketplace:ViewSubscriptions", "aws-marketplace:Subscribe"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "worker" {
  role   = aws_iam_role.worker.id
  policy = data.aws_iam_policy_document.worker.json
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/aws/lambda/${local.name}-worker"
  retention_in_days = 30
}

resource "aws_lambda_function" "worker" {
  function_name = "${local.name}-worker"
  role          = aws_iam_role.worker.arn
  runtime       = "python3.12"
  handler       = "cutline.pipeline.handler"
  architectures = ["x86_64"]
  memory_size   = 6144 # frames and timeline images of long 4K clips still need several CPUs
  timeout       = 900
  s3_bucket     = aws_s3_object.worker_zip.bucket
  s3_key        = aws_s3_object.worker_zip.key
  ephemeral_storage { size = 10240 }
  environment {
    variables = local.common_env
  }
  depends_on = [aws_cloudwatch_log_group.worker]
}

# ---- Pre sign-up trigger ---------------------------------------------------------------------------

resource "aws_iam_role" "presignup" {
  name               = "${local.name}-presignup"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "presignup_logs" {
  role       = aws_iam_role.presignup.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "presignup" {
  role = aws_iam_role.presignup.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["dynamodb:GetItem"]
      Resource = aws_dynamodb_table.main.arn
      }, {
      Effect   = "Allow"
      Action   = ["ssm:GetParameter"]
      Resource = "arn:aws:ssm:${var.region}:${local.account_id}:parameter/cutline/app-origin"
    }]
  })
}

resource "aws_lambda_function" "presignup" {
  function_name = "${local.name}-presignup"
  role          = aws_iam_role.presignup.arn
  runtime       = "python3.12"
  handler       = "cutline.auth.handler"
  memory_size   = 256
  timeout       = 5
  s3_bucket     = aws_s3_object.api_zip.bucket
  s3_key        = aws_s3_object.api_zip.key
  environment {
    variables = {
      ALLOWED_EMAILS = var.allowed_emails
      OWNER_EMAIL    = var.owner_email
      TABLE_NAME     = aws_dynamodb_table.main.name
    }
  }
}

# ---- Pipeline --------------------------------------------------------------------------------------

data "aws_iam_policy_document" "sfn_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sfn" {
  name               = "${local.name}-pipeline"
  assume_role_policy = data.aws_iam_policy_document.sfn_trust.json
}

resource "aws_iam_role_policy" "sfn" {
  role = aws_iam_role.sfn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = [aws_lambda_function.worker.arn, "${aws_lambda_function.worker.arn}:*"]
    }]
  })
}

locals {
  retry = [{
    ErrorEquals     = ["Lambda.ServiceException", "Lambda.AWSLambdaException", "Lambda.SdkClientException", "Lambda.TooManyRequestsException"]
    IntervalSeconds = 2
    MaxAttempts     = 4
    BackoffRate     = 2
  }]
  catch = [{ ErrorEquals = ["States.ALL"], ResultPath = "$.error", Next = "Fail" }]
  task = { for t in ["prepare", "check", "plan", "revise", "dispatch", "finish"] : t => {
    Type       = "Task"
    Resource   = "arn:aws:states:::lambda:invoke"
    Parameters = { FunctionName = aws_lambda_function.worker.arn, "Payload.$" = "States.JsonMerge($, States.StringToJson('{\"task\":\"${t}\"}'), false)" }
    OutputPath = "$.Payload"
    Retry      = local.retry
    Catch      = local.catch
  } }
}

resource "aws_sfn_state_machine" "pipeline" {
  name     = "${local.name}-pipeline"
  role_arn = aws_iam_role.sfn.arn
  definition = jsonencode({
    Comment        = "Plans or changes an edit and queues it for DaVinci Resolve. Its report starts mode finish. See docs/RESOLVE.md."
    TimeoutSeconds = 3600
    StartAt        = "Mode"
    States = {
      Mode = {
        Type = "Choice"
        Choices = [
          { Variable = "$.mode", StringEquals = "generate", Next = "Prepare" },
          { Variable = "$.mode", StringEquals = "prompt", Next = "Revise" },
          { Variable = "$.mode", StringEquals = "finish", Next = "Finish" },
        ]
        Default = "Dispatch"
      }
      Prepare = merge(local.task.prepare, { Next = "TranscriptsDone" })
      TranscriptsDone = {
        Type    = "Choice"
        Choices = [{ Variable = "$.done", BooleanEquals = true, Next = "Plan" }]
        Default = "Wait"
      }
      Wait   = { Type = "Wait", Seconds = 8, Next = "Check" }
      Check  = merge(local.task.check, { Next = "TranscriptsDone" })
      Plan   = merge(local.task.plan, { Next = "Dispatch" })
      Revise = merge(local.task.revise, { Next = "EditChanged" })
      EditChanged = {
        Type    = "Choice"
        Choices = [{ Variable = "$.changed", BooleanEquals = true, Next = "Dispatch" }]
        Default = "Done"
      }
      Dispatch = merge(local.task.dispatch, { End = true })
      Finish   = merge(local.task.finish, { Next = "Corrected" })
      Corrected = {
        Type    = "Choice"
        Choices = [{ Variable = "$.again", BooleanEquals = true, Next = "Dispatch" }]
        Default = "Done"
      }
      Done = { Type = "Succeed" }
      Fail = {
        Type     = "Task"
        Resource = "arn:aws:states:::lambda:invoke"
        Parameters = {
          FunctionName = aws_lambda_function.worker.arn
          "Payload.$"  = "States.JsonMerge($, States.StringToJson('{\"task\":\"fail\"}'), false)"
        }
        Next = "Failed"
      }
      Failed = { Type = "Fail", Error = "PipelineFailed" }
    }
  })
}
