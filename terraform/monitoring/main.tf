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
  name    = "cloudsentinel-dev-monitor"
  region  = "ap-south-1"
  account = "000000000000"
  scope   = "${local.region}:${local.account}"
  bus     = "cloudsentinel-dev-recovery"
  jobs    = { collect = "snapshots", receive = "inbox" }
}
data "aws_cloudwatch_event_bus" "existing" {
  name = local.bus
}
resource "aws_dynamodb_table" "records" {
  for_each     = toset(values(local.jobs))
  name         = "${local.name}-${each.key}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "id"
  attribute {
    name = "id"
    type = "S"
  }
  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }
}
resource "aws_cloudwatch_log_group" "log" {
  for_each          = local.jobs
  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = 7
}
resource "aws_iam_role" "job" {
  for_each           = local.jobs
  name               = "${local.name}-${each.key}"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" } }] })
}
resource "aws_iam_role_policy" "job" {
  for_each = local.jobs
  role     = aws_iam_role.job[each.key].name
  name     = "monitor-only"
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.log[each.key].arn}:*" },
    { Effect = "Allow", Action = each.key == "collect" ? ["dynamodb:PutItem"] : ["dynamodb:GetItem", "dynamodb:PutItem"], Resource = aws_dynamodb_table.records[each.value].arn }
    ], [for stmt in [
      { Effect = "Allow", Action = "eks:DescribeNodegroup", Resource = "arn:aws:eks:${local.scope}:nodegroup/cloudsentinel-dev/cloudsentinel-dev-workers/*" },
      { Effect = "Allow", Action = ["cloudwatch:GetMetricStatistics", "autoscaling:DescribeAutoScalingGroups"], Resource = "*", Condition = { StringEquals = { "aws:RequestedRegion" = local.region } } },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem"], Resource = aws_dynamodb_table.telemetry.arn,
      Condition = { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = ["telemetry/v1/${local.account}/${local.region}/cloudsentinel-dev/live"] }, Null = { "dynamodb:LeadingKeys" = "false" } } },
      { Effect = "Allow", Action = "events:PutEvents", Resource = data.aws_cloudwatch_event_bus.existing.arn, Condition = { StringEquals = { "events:source" = "cloudsentinel.dev", "events:detail-type" = "CloudSentinel Early Warning v1" } } }
  ] : stmt if each.key == "collect"]) })
}
resource "aws_lambda_function" "job" {
  for_each         = local.jobs
  function_name    = "${local.name}-${each.key}"
  role             = aws_iam_role.job[each.key].arn
  runtime          = "python3.12"
  handler          = "control_plane.telemetry.monitor.${each.key}"
  timeout          = each.key == "collect" ? 60 : 10
  memory_size      = 256
  filename         = each.key == "collect" ? "${path.module}/collector.zip" : "${path.module}/monitor.zip"
  source_code_hash = filebase64sha256(each.key == "collect" ? "${path.module}/collector.zip" : "${path.module}/monitor.zip")
  environment {
    variables = merge({ (upper(each.value)) = aws_dynamodb_table.records[each.value].name }, each.key == "collect" ? { TELEMETRY_HISTORY = aws_dynamodb_table.telemetry.name } : {})
  }
  depends_on = [aws_iam_role_policy.job]
}
resource "aws_scheduler_schedule_group" "monitor" {
  name = local.name
}
resource "aws_iam_role" "scheduler" {
  name = "${local.name}-scheduler"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Allow", Action = "sts:AssumeRole", Principal = { Service = "scheduler.amazonaws.com" },
    Condition = { StringEquals = { "aws:SourceAccount" = local.account }, ArnEquals = { "aws:SourceArn" = aws_scheduler_schedule_group.monitor.arn } }
  }] })
}
resource "aws_iam_role_policy" "scheduler" {
  role   = aws_iam_role.scheduler.name
  name   = "invoke-collector"
  policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.job["collect"].arn }] })
}
resource "aws_scheduler_schedule" "monitor" {
  name                = local.name
  group_name          = aws_scheduler_schedule_group.monitor.name
  schedule_expression = "rate(5 minutes)"
  state               = "ENABLED"
  flexible_time_window {
    mode = "OFF"
  }
  target {
    arn      = aws_lambda_function.job["collect"].arn
    role_arn = aws_iam_role.scheduler.arn
    retry_policy {
      maximum_event_age_in_seconds = 240
      maximum_retry_attempts       = 1
    }
  }
  depends_on = [aws_iam_role_policy.scheduler]
}
resource "aws_cloudwatch_event_rule" "warning" {
  name           = "${local.name}-warning"
  event_bus_name = data.aws_cloudwatch_event_bus.existing.name
  event_pattern  = jsonencode({ source = ["cloudsentinel.dev"], "detail-type" = ["CloudSentinel Early Warning v1"], detail = { status = ["warning", "clear"] } })
}
resource "aws_lambda_permission" "warning" {
  action        = "lambda:InvokeFunction"
  principal     = "events.amazonaws.com"
  function_name = aws_lambda_function.job["receive"].function_name
  source_arn    = aws_cloudwatch_event_rule.warning.arn
}
resource "aws_cloudwatch_event_target" "warning" {
  event_bus_name = data.aws_cloudwatch_event_bus.existing.name
  rule           = aws_cloudwatch_event_rule.warning.name
  arn            = aws_lambda_function.job["receive"].arn
  target_id      = "advisory-inbox"
  retry_policy {
    maximum_event_age_in_seconds = 900
    maximum_retry_attempts       = 3
  }
}
