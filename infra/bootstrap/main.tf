# One-time setup, applied by a human with admin credentials (see infra/README.md).
# Creates the Terraform state bucket and the GitHub Actions OIDC deploy role used by CI.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "region" {
  type    = string
  default = "eu-north-1"
}

variable "github_sub_prefixes" {
  description = "OIDC subject prefixes GitHub may send: the immutable form (owner@id/repo@id) and the classic one."
  type        = list(string)
  default     = ["repo:Lamo2real@143636021/ai-video-editor@1496658430", "repo:Lamo2real/ai-video-editor"]
}

variable "create_oidc_provider" {
  description = "Set false if the account already has the token.actions.githubusercontent.com provider."
  type        = bool
  default     = true
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "cutline", managed-by = "cutline-terraform" }
  }
}

data "aws_caller_identity" "me" {}

locals {
  account_id   = data.aws_caller_identity.me.account_id
  state_bucket = "cutline-tfstate-${local.account_id}"
  oidc_url     = "token.actions.githubusercontent.com"
}

resource "aws_s3_bucket" "state" {
  bucket = local.state_bucket
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_oidc_provider ? 1 : 0
  url            = "https://${local.oidc_url}"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_oidc_provider ? 0 : 1
  url   = "https://${local.oidc_url}"
}

locals {
  oidc_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn
}

data "aws_iam_policy_document" "trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.oidc_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_url}:aud"
      values   = ["sts.amazonaws.com"]
    }
    # Only main, the production environment (deploys) and pull requests (plans) of this repository.
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_url}:sub"
      values = flatten([for p in var.github_sub_prefixes : [
        "${p}:ref:refs/heads/main", "${p}:environment:production", "${p}:pull_request",
      ]])
    }
  }
}

resource "aws_iam_role" "deploy" {
  name                 = "cutline-github-deploy"
  assume_role_policy   = data.aws_iam_policy_document.trust.json
  max_session_duration = 3600
}

# Scoped to the services the app uses and, where AWS supports it, to cutline-* resource names.
data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "State"
    actions   = ["s3:ListBucket", "s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
  }
  statement {
    sid       = "AppBuckets"
    actions   = ["s3:*"]
    resources = ["arn:aws:s3:::cutline-*-${local.account_id}", "arn:aws:s3:::cutline-*-${local.account_id}/*"]
  }
  statement {
    sid = "AppServices"
    actions = [
      "lambda:*", "states:*", "dynamodb:*", "apigateway:*", "cognito-idp:*",
      "cloudfront:*", "logs:*", "cloudwatch:*", "budgets:*", "ssm:*", "scheduler:*", "events:*",
      "sqs:*", "sns:*", "kms:Describe*", "kms:List*", "acm:*", "xray:*",
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestedRegion"
      values   = [var.region, "us-east-1"]
    }
  }
  statement {
    sid       = "Roles"
    actions   = ["iam:*Role*", "iam:*RolePolicy*", "iam:PassRole", "iam:TagRole", "iam:UntagRole"]
    resources = ["arn:aws:iam::${local.account_id}:role/cutline-*"]
  }
  statement {
    sid       = "ReadOnlyLookups"
    actions   = ["iam:GetPolicy", "iam:GetPolicyVersion", "sts:GetCallerIdentity", "iam:ListOpenIDConnectProviders"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "deploy" {
  role   = aws_iam_role.deploy.id
  name   = "cutline-deploy"
  policy = data.aws_iam_policy_document.deploy.json
}

output "deploy_role_arn" {
  value = aws_iam_role.deploy.arn
}

output "state_bucket" {
  value = aws_s3_bucket.state.bucket
}
