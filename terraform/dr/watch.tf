variable "watchdog_window" {
  description = "Optional independent watchdog window. UTC epoch seconds. Requires separate activation approval."
  type        = object({ run = string, started = number })
  default     = null
  validation {
    condition     = var.watchdog_window == null ? true : (can(regex("^csdr-[A-Za-z0-9_-]{1,75}$", var.watchdog_window.run)) && var.watchdog_window.run != "csdr-unarmed" && var.watchdog_window.started > 0 && floor(var.watchdog_window.started) == var.watchdog_window.started)
    error_message = "Supply the exact non-placeholder incident ID and integer UTC start."
  }
}
locals {
  safety = jsondecode(file("${path.module}/safety.json"))
  window = var.watchdog_window == null ? { run = local.safety.run, started = local.safety.started } : var.watchdog_window
  armed  = local.window.started > 0
  # Cleanup is available only from the approved start, with no end-time cutoff.
  watch_start = local.armed ? { DateGreaterThanEquals = { "aws:CurrentTime" = timeadd("1970-01-01T00:00:00Z", "${local.window.started}s") } } : {}
  watch       = "${local.name}-watch"
  candidate   = "${local.database}-candidate"
  tags        = { Project = "CloudSentinel", Temporary = "true", DrillId = local.window.run, ExpiresAt = tostring(local.window.started + 7200) }
}
resource "aws_security_group" "candidate" {
  name        = "${local.name}-candidate"
  description = "Dedicated private drill quarantine"
  vpc_id      = data.aws_vpc.dev.id
}
resource "aws_cloudwatch_log_group" "watch" {
  name              = "/aws/lambda/${local.watch}"
  retention_in_days = 7
}
resource "aws_iam_role" "watch" {
  name               = local.watch
  assume_role_policy = aws_iam_role.gate.assume_role_policy
}
resource "aws_iam_role_policy" "watch" {
  name = "independent-cleanup"
  role = aws_iam_role.watch.name
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.watch.arn}:*" },
    { Effect = "Allow", Action = "sns:Publish", Resource = local.topic },
    { Effect = "Allow", Action = ["kms:GenerateDataKey*", "kms:Decrypt"], Resource = aws_kms_key.alerts.arn, Condition = { StringEquals = { "kms:ViaService" = "sns.ap-south-1.amazonaws.com" } } },
    { Effect = "Allow", Action = "dynamodb:GetItem", Resource = [for suffix in ["controls", "history"] : "${local.history}-${suffix}"], Condition = merge(local.watch_start, { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = [local.window.run] }, Null = { "dynamodb:LeadingKeys" = "false" } }) },
    { Effect = "Allow", Action = "rds:DescribeDBInstances", Resource = local.candidate }
    ], [for statement in [
      { Effect = "Allow", Action = "dynamodb:PutItem", Resource = "${local.history}-history", Condition = merge(local.watch_start, { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = ["cleanup-${local.window.run}"] }, Null = { "dynamodb:LeadingKeys" = "false" } }) },
      { Effect = "Allow", Action = "rds:DeleteDBInstance", Resource = local.candidate, Condition = merge(local.watch_start, { StringEquals = { for k, v in local.tags : "aws:ResourceTag/${k}" => v } }) },
      { Effect = "Allow", Action = "ec2:DescribeSecurityGroupRules", Resource = "*", Condition = merge(local.watch_start, { StringEquals = { "aws:RequestedRegion" = "ap-south-1" } }) },
      { Effect = "Allow", Action = "ec2:RevokeSecurityGroupIngress", Resource = [aws_security_group.isolated.arn, aws_security_group.candidate.arn], Condition = local.watch_start }
  ] : statement if local.armed]) })
}
resource "aws_lambda_function" "watch" {
  function_name    = local.watch
  role             = aws_iam_role.watch.arn
  runtime          = "python3.12"
  handler          = "watch.handler"
  filename         = "${path.module}/watch.zip"
  source_code_hash = filebase64sha256("${path.module}/watch.zip")
  timeout          = 50
  memory_size      = 128
  environment {
    variables = { DRILL_ID = local.window.run, DRILL_STARTED = tostring(local.window.started), WRITER_GROUP = aws_security_group.isolated.id, REPLAY_GROUP = aws_security_group.candidate.id }
  }
  depends_on = [aws_iam_role_policy.watch]
  lifecycle {
    precondition {
      condition     = local.safety.started == 0 || (local.safety.started == local.window.started && local.safety.run == local.window.run)
      error_message = "The active gate and watchdog must share the same execution and clock."
    }
    precondition {
      condition     = jsondecode(file("${path.module}/../drill-prep/window.json")).run == local.safety.run && jsondecode(file("${path.module}/../drill-prep/window.json")).started == local.safety.started && !var.restore_enabled
      error_message = "Repackage the exact reviewed window with restore disabled."
    }
  }
}
resource "aws_cloudwatch_event_rule" "watch" {
  name                = local.watch
  schedule_expression = "rate(1 minute)"
  depends_on          = [aws_lambda_function.watch, aws_cloudwatch_metric_alarm.safety]
  state               = local.armed ? "ENABLED" : "DISABLED"
}
resource "aws_lambda_permission" "watch" {
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.watch.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.watch.arn
}
resource "aws_cloudwatch_event_target" "watch" {
  rule = aws_cloudwatch_event_rule.watch.name
  arn  = aws_lambda_function.watch.arn
  retry_policy {
    maximum_event_age_in_seconds = 120
    maximum_retry_attempts       = 2
  }
  depends_on = [aws_lambda_permission.watch]
}
