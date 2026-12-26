locals {
  machine_arn = "arn:aws:states:${local.region}:${local.account}:stateMachine:${local.name}"
  rule_arn    = "arn:aws:events:${local.region}:${local.account}:rule/${local.name}/${local.name}"
}
resource "aws_iam_role" "exec" {
  for_each = { events = "events", workflow = "states", worker = "lambda", control = "lambda" }
  name     = "${local.name}-${each.key}"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [merge({
    Effect = "Allow", Principal = { Service = "${each.value}.amazonaws.com" }, Action = "sts:AssumeRole"
  }, each.value == "lambda" ? {} : { Condition = { StringEquals = { "aws:SourceAccount" = local.account }, ArnEquals = { "aws:SourceArn" = each.key == "events" ? local.rule_arn : local.machine_arn } } })] })
}
resource "aws_iam_role_policy" "lambda" {
  for_each = local.functions
  role     = aws_iam_role.exec[each.key].name
  name     = "storage-and-logs"
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.logs[each.key].arn}:*" },
    { Effect = "Allow", Action = "dynamodb:GetItem", Resource = [for key, t in aws_dynamodb_table.storage : t.arn if key != "history" || each.key == "worker"] },
    { Effect = "Allow", Action = "dynamodb:PutItem", Resource = [for key, t in aws_dynamodb_table.storage : t.arn if(each.key == "worker" ? key != "controls" : key == "controls")] }
  ] })
}
resource "aws_iam_role_policy" "workflow" {
  name   = "invoke-worker"
  role   = aws_iam_role.exec["workflow"].name
  policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.fn["worker"].arn }] })
}
resource "aws_iam_role_policy" "events" {
  name   = "start-recovery"
  role   = aws_iam_role.exec["events"].name
  policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "states:StartExecution", Resource = aws_sfn_state_machine.workflow.arn }] })
}
