locals {
  alarms = {
    failed  = { namespace = "AWS/States", metric = "ExecutionsFailed", dimensions = { StateMachineArn = local.machine_arn } }
    timeout = { namespace = "AWS/States", metric = "ExecutionsTimedOut", dimensions = { StateMachineArn = local.machine_arn } }
    routing = { namespace = "AWS/Events", metric = "FailedInvocations", dimensions = { EventBusName = local.name, RuleName = local.name } }
    control = { namespace = "AWS/Lambda", metric = "Errors", dimensions = { FunctionName = "${local.name}-control" } }
  }
}
resource "aws_cloudwatch_metric_alarm" "failure" {
  for_each            = local.alarms
  alarm_name          = "${local.name}-${each.key}"
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  comparison_operator = "GreaterThanOrEqualToThreshold"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  treat_missing_data  = "notBreaching"
}
