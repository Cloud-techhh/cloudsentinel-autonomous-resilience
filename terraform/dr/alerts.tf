variable "responder_email" {
  type      = string
  default   = null
  sensitive = true
}
locals {
  topic         = "arn:aws:sns:${local.scope}:cloudsentinel-dr-cleanup"
  alarm_pattern = "arn:aws:cloudwatch:${local.scope}:alarm:${local.name}-safety-*"
}
resource "aws_kms_key" "alerts" {
  description         = "DR safety alarms only"
  enable_key_rotation = true
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Principal = { AWS = "arn:aws:iam::000000000000:root" }, Action = "kms:*", Resource = "*" },
    { Effect = "Allow", Principal = { Service = "cloudwatch.amazonaws.com" }, Action = ["kms:GenerateDataKey*", "kms:Decrypt"], Resource = "*", Condition = { StringEquals = { "aws:SourceAccount" = "000000000000" }, ArnLike = { "aws:SourceArn" = local.alarm_pattern } } }
  ] })
}
resource "aws_sns_topic" "cleanup" {
  name              = "cloudsentinel-dr-cleanup"
  kms_master_key_id = aws_kms_key.alerts.arn
  signature_version = 2
}
resource "aws_sns_topic_policy" "cleanup" {
  arn = aws_sns_topic.cleanup.arn
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Sid = "AllowSafetyAlarms", Effect = "Allow", Principal = { Service = "cloudwatch.amazonaws.com" }, Action = "sns:Publish", Resource = local.topic, Condition = { ArnLike = { "aws:SourceArn" = local.alarm_pattern }, StringEquals = { "aws:SourceAccount" = "000000000000" } } },
    { Sid = "DenyInsecurePublish", Effect = "Deny", Principal = "*", Action = "sns:Publish", Resource = local.topic, Condition = { Bool = { "aws:SecureTransport" = "false", "aws:PrincipalIsAWSService" = "false" } } }
  ] })
}
resource "aws_sqs_queue" "dead" {
  name                      = "${local.name}-alert-dead"
  sqs_managed_sse_enabled   = true
  message_retention_seconds = 1209600
}
resource "aws_sqs_queue" "alerts" {
  name                      = "${local.name}-alerts"
  sqs_managed_sse_enabled   = true
  message_retention_seconds = 604800
  redrive_policy            = jsonencode({ deadLetterTargetArn = aws_sqs_queue.dead.arn, maxReceiveCount = 5 })
}
resource "aws_sqs_queue_redrive_allow_policy" "dead" {
  queue_url            = aws_sqs_queue.dead.url
  redrive_allow_policy = jsonencode({ redrivePermission = "byQueue", sourceQueueArns = [aws_sqs_queue.alerts.arn] })
}
resource "aws_sqs_queue_policy" "alerts" {
  for_each  = { alerts = aws_sqs_queue.alerts, dead = aws_sqs_queue.dead }
  queue_url = each.value.url
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Principal = { Service = "sns.amazonaws.com" }, Action = "sqs:SendMessage", Resource = each.value.arn, Condition = { ArnEquals = { "aws:SourceArn" = local.topic }, StringEquals = { "aws:SourceAccount" = "000000000000" } } },
    { Effect = "Deny", Principal = "*", Action = "sqs:*", Resource = each.value.arn, Condition = { Bool = { "aws:SecureTransport" = "false", "aws:PrincipalIsAWSService" = "false" } } },
    { Effect = "Deny", Principal = "*", Action = "sqs:SendMessage", Resource = each.value.arn, Condition = { Bool = { "aws:PrincipalIsAWSService" = "false" } } }
  ] })
}
resource "aws_sns_topic_subscription" "alerts" {
  topic_arn      = aws_sns_topic.cleanup.arn
  protocol       = "sqs"
  endpoint       = aws_sqs_queue.alerts.arn
  redrive_policy = jsonencode({ deadLetterTargetArn = aws_sqs_queue.dead.arn })
  depends_on     = [aws_sqs_queue_policy.alerts]
}
resource "aws_sns_topic_subscription" "email" {
  count     = nonsensitive(var.responder_email == null) ? 0 : 1
  topic_arn = aws_sns_topic.cleanup.arn
  protocol  = "email"
  endpoint  = var.responder_email
}
resource "aws_cloudwatch_metric_alarm" "safety" {
  for_each = {
    errors    = ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.watch.function_name, "Sum"]
    heartbeat = ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.watch.function_name, "Sum"]
    delivery  = ["AWS/SNS", "NumberOfNotificationsFailed", "TopicName", aws_sns_topic.cleanup.name, "Sum"]
    dead      = ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.dead.name, "Maximum"]
  }
  alarm_name          = "${local.name}-safety-${each.key}"
  namespace           = each.value[0]
  metric_name         = each.value[1]
  dimensions          = { (each.value[2]) = each.value[3] }
  statistic           = each.value[4]
  period              = 60
  evaluation_periods  = each.key == "heartbeat" ? 3 : 1
  comparison_operator = each.key == "heartbeat" ? "LessThanThreshold" : "GreaterThanOrEqualToThreshold"
  threshold           = 1
  treat_missing_data  = each.key == "heartbeat" && local.armed ? "breaching" : "notBreaching"
  alarm_actions       = [aws_sns_topic.cleanup.arn]
  depends_on          = [aws_sns_topic_policy.cleanup, aws_sns_topic_subscription.alerts]
}
