terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
  # bucket is passed by CI: -backend-config="bucket=cutline-tfstate-ACCOUNT"
  backend "s3" {
    key          = "cutline/main.tfstate"
    region       = "eu-north-1"
    use_lockfile = true
    encrypt      = true
  }
}

variable "region" {
  type    = string
  default = "eu-north-1"
}

variable "bedrock_region" {
  description = "Region whose Bedrock endpoint serves the global inference profiles (Claude and GPT)."
  type        = string
  default     = "eu-central-1"
}

variable "model_id" {
  description = "Default editor model for people who have not picked one. See backend/src/cutline/ai.py."
  type        = string
  default     = "global.anthropic.claude-opus-5-6"
}

variable "allowed_emails" {
  description = "Comma-separated emails allowed to sign up. Empty blocks all sign-ups."
  type        = string
  default     = ""
  sensitive   = true
}

variable "owner_email" {
  description = "Email of the owner account, who manages users. Set from a GitHub secret, never committed."
  type        = string
  default     = ""
  sensitive   = true
}

variable "api_zip" {
  type    = string
  default = "../../build/api.zip"
}

variable "worker_zip" {
  type    = string
  default = "../../build/worker.zip"
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "cutline", managed-by = "cutline-terraform" }
  }
}

data "aws_caller_identity" "me" {}

locals {
  name       = "cutline"
  account_id = data.aws_caller_identity.me.account_id
  app_origin = "https://${aws_cloudfront_distribution.web.domain_name}"
}
