terraform {
  required_version = ">=1.6"
  required_providers {
    aws = { source = "hashicorp/aws", version = "6.75.0" }
  }
}
provider "aws" {
  profile             = "cloudsentinel-admin"
  region              = "ap-south-1"
  allowed_account_ids = ["000000000000"]
  default_tags {
    tags = { Project = "CloudSentinel", Environment = "dev", ManagedBy = "Terraform" }
  }
}
locals {
  name  = "cloudsentinel-dev-healing-assess"
  scope = "ap-south-1:000000000000"
}
data "aws_dynamodb_table" "inbox" {
  name = "cloudsentinel-dev-monitor-inbox"
}
resource "aws_cloudwatch_log_group" "assessment" {
  name              = "/aws/lambda/${local.name}"
  retention_in_days = 7
}
resource "aws_iam_role" "assessment" {
  name = local.name
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole"
  }] })
}
resource "aws_iam_role_policy" "assessment" {
  name = "signed-observations-only"
  role = aws_iam_role.assessment.name
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.assessment.arn}:*" },
    { Effect = "Allow", Action = "kms:GetPublicKey", Resource = aws_kms_key.audit["1"].arn },
    { Effect = "Allow", Action = "kms:Sign", Resource = aws_kms_key.audit["1"].arn,
    Condition = { StringEquals = { "kms:SigningAlgorithm" = "ECDSA_SHA_256" } } },
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:ConditionCheckItem"], Resource = data.aws_dynamodb_table.inbox.arn,
    Condition = { "ForAllValues:StringLike" = { "dynamodb:LeadingKeys" = ["heal/v2/revoked/*"] }, Null = { "dynamodb:LeadingKeys" = "false" } } },
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem"], Resource = data.aws_dynamodb_table.inbox.arn,
    Condition = { "ForAllValues:StringLike" = { "dynamodb:LeadingKeys" = ["heal/v2/head", "heal/v2/entry/*", "heal/v2/public/*"] }, Null = { "dynamodb:LeadingKeys" = "false" } } }
  ] })
}
resource "aws_lambda_function" "assessment" {
  function_name    = local.name
  role             = aws_iam_role.assessment.arn
  filename         = "${path.module}/assessment-v2.zip"
  source_code_hash = filebase64sha256("${path.module}/assessment-v2.zip")
  runtime          = "python3.12"
  handler          = "control_plane.audit.journal.handler"
  memory_size      = 128
  timeout          = 15
  environment {
    variables = {
      INBOX                = data.aws_dynamodb_table.inbox.name
      COLLECTOR_PUBLIC_DER = ""
      KEY_VERSION          = "1"
      SIGNING_ARN          = aws_kms_key.audit["1"].arn
    }
  }
  depends_on = [aws_iam_role_policy.assessment]
}
