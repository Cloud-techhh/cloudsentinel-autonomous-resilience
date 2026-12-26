variable "enable_inference" {
  type        = bool
  default     = false
  description = "Enable metered Bedrock access only after separate account and spend approval."
}
locals {
  advisor     = "${local.name}-advisor"
  advisor_arn = "arn:aws:lambda:${local.region}:${local.account}:function:${local.advisor}"
  base        = jsondecode(local.base_workflow)
  workflow = jsonencode(merge(local.base, { States = merge(local.base.States, {
    TriggerAIAnalysis = {
      Type           = "Task"
      Resource       = "arn:aws:states:::lambda:invoke"
      TimeoutSeconds = 24
      Parameters     = { FunctionName = local.advisor_arn, Payload = { "incidentId.$" = "$.detail.incidentId", "execution.$" = "$$.Execution.Id" } }
      ResultPath     = null
      Catch          = [{ ErrorEquals = ["States.ALL"], ResultPath = null, Next = "Outcome" }]
      Next           = "Outcome"
    }
  }) }))
}
resource "aws_dynamodb_table" "reports" {
  name         = local.advisor
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "incidentId"
  attribute {
    name = "incidentId"
    type = "S"
  }
  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }
}
resource "aws_cloudwatch_log_group" "advisor" {
  name              = "/aws/lambda/${local.advisor}"
  retention_in_days = 7
}
resource "aws_iam_role" "advisor" {
  name               = local.advisor
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" } }] })
}
resource "aws_iam_role_policy" "advisor" {
  role = aws_iam_role.advisor.name
  name = "advisory-evidence"
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["dynamodb:GetItem"], Resource = aws_dynamodb_table.storage["claims"].arn },
    { Effect = "Allow", Action = ["dynamodb:Query"], Resource = "${aws_dynamodb_table.storage["claims"].arn}/index/prior-results" },
    { Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = aws_dynamodb_table.reports.arn },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.advisor.arn}:*" }
  ], var.enable_inference ? [{ Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = "arn:aws:bedrock:ap-south-1::foundation-model/google.gemma-3-4b-it" }] : []) })
}
resource "aws_lambda_function" "advisor" {
  function_name    = local.advisor
  role             = aws_iam_role.advisor.arn
  handler          = "control_plane.ai.handler.handler"
  runtime          = "python3.12"
  memory_size      = 256
  timeout          = 20
  filename         = "${path.module}/advisor.zip"
  source_code_hash = filebase64sha256("${path.module}/advisor.zip")
  environment {
    variables = { ENABLE_INFERENCE = tostring(var.enable_inference), CLAIMS = aws_dynamodb_table.storage["claims"].name, REPORTS = aws_dynamodb_table.reports.name }
  }
  depends_on = [aws_iam_role_policy.advisor]
}
resource "aws_iam_role_policy" "invoke_advisor" {
  role   = aws_iam_role.exec["workflow"].name
  name   = "invoke-advisor"
  policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.advisor.arn }] })
}
