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
  name          = "cloudsentinel-dev-recovery"
  account       = "000000000000"
  region        = "ap-south-1"
  operator      = "arn:aws:iam::${local.account}:user/cloudsentinel-admin"
  src           = "${path.module}/../../control-plane/orchestrator"
  route         = jsondecode(file("${local.src}/eventbridge-rule.json")).Properties
  base_workflow = templatefile("${local.src}/workflow.asl.json", { RecoveryWorkerArn = aws_lambda_function.fn["worker"].arn })
  functions     = { worker = "handler", control = "control" }
}
resource "aws_dynamodb_table" "storage" {
  for_each     = toset(["history", "controls", "claims"])
  name         = "${local.name}-${each.key}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "incidentId"
  range_key    = "eventTimestamp"
  attribute {
    name = "incidentId"
    type = "S"
  }
  attribute {
    name = "eventTimestamp"
    type = "S"
  }
  dynamic "attribute" {
    for_each = each.key == "claims" ? { correlationKey = "S", failureAt = "N" } : {}
    content {
      name = attribute.key
      type = attribute.value
    }
  }
  dynamic "global_secondary_index" {
    for_each = each.key == "claims" ? [1] : []
    content {
      name = "prior-results"
      key_schema {
        attribute_name = "correlationKey"
        key_type       = "HASH"
      }
      key_schema {
        attribute_name = "failureAt"
        key_type       = "RANGE"
      }
      projection_type    = "INCLUDE"
      non_key_attributes = ["result", "expiresAt"]
    }
  }
  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }
}
resource "aws_cloudwatch_log_group" "logs" {
  for_each          = local.functions
  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = 7
}
resource "aws_lambda_function" "fn" {
  for_each         = local.functions
  function_name    = "${local.name}-${each.key}"
  role             = aws_iam_role.exec[each.key].arn
  handler          = "control_plane.orchestrator.recovery.${each.value}"
  runtime          = "python3.12"
  memory_size      = 256
  timeout          = 9
  filename         = "${path.module}/worker.zip"
  source_code_hash = filebase64sha256("${path.module}/worker.zip")
  environment {
    variables = merge({ for id, t in aws_dynamodb_table.storage : upper(id) => t.name }, { OPERATOR = local.operator })
  }
  depends_on = [aws_iam_role_policy.lambda]
}
resource "aws_sfn_state_machine" "workflow" {
  name       = local.name
  type       = "STANDARD"
  role_arn   = aws_iam_role.exec["workflow"].arn
  definition = local.workflow
  depends_on = [aws_iam_role_policy.workflow, aws_iam_role_policy.invoke_advisor]
}
resource "aws_cloudwatch_event_bus" "incidents" {
  name = local.name
}
resource "aws_cloudwatch_event_rule" "incident" {
  name           = local.name
  event_bus_name = aws_cloudwatch_event_bus.incidents.name
  event_pattern = jsonencode(merge(local.route.EventPattern, {
    detail = merge(local.route.EventPattern.detail, { provider = ["kubernetes-simulation"] })
  }))
}
resource "aws_cloudwatch_event_target" "workflow" {
  event_bus_name = aws_cloudwatch_event_bus.incidents.name
  rule           = aws_cloudwatch_event_rule.incident.name
  target_id      = local.route.Targets[0].Id
  arn            = aws_sfn_state_machine.workflow.arn
  role_arn       = aws_iam_role.exec["events"].arn
  retry_policy {
    maximum_event_age_in_seconds = local.route.Targets[0].RetryPolicy.MaximumEventAgeInSeconds
    maximum_retry_attempts       = local.route.Targets[0].RetryPolicy.MaximumRetryAttempts
  }
  depends_on = [aws_iam_role_policy.events]
}
resource "aws_apigatewayv2_api" "operator" {
  name          = local.name
  protocol_type = "HTTP"
}
resource "aws_apigatewayv2_stage" "operator" {
  api_id      = aws_apigatewayv2_api.operator.id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_burst_limit = 5
    throttling_rate_limit  = 2
  }
}
resource "aws_apigatewayv2_integration" "operator" {
  api_id                 = aws_apigatewayv2_api.operator.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn["control"].invoke_arn
  payload_format_version = "2.0"
}
resource "aws_apigatewayv2_route" "operator" {
  api_id             = aws_apigatewayv2_api.operator.id
  route_key          = "POST /control"
  authorization_type = "AWS_IAM"
  target             = "integrations/${aws_apigatewayv2_integration.operator.id}"
}
resource "aws_lambda_permission" "operator" {
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.fn["control"].function_name
  principal      = "apigateway.amazonaws.com"
  source_arn     = "${aws_apigatewayv2_api.operator.execution_arn}/$default/POST/control"
  source_account = local.account
}
output "control_url" {
  value = "${aws_apigatewayv2_api.operator.api_endpoint}/control"
}
output "bus_name" {
  value = aws_cloudwatch_event_bus.incidents.name
}
