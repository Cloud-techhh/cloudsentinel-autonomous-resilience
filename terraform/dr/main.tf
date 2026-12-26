terraform {
  required_version = ">=1.6"
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 2.38" }
    aws        = { source = "hashicorp/aws", version = "6.75.0" }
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
variable "restore_enabled" {
  type        = bool
  default     = false
  description = "Requires separate operator authorization. No restore grant by default."
}
locals {
  name     = "cloudsentinel-dev-dr"
  db       = "${local.name}-postgres"
  scope    = "ap-south-1:000000000000"
  recovery = "cloudsentinel-dev-recovery"
  history  = "arn:aws:dynamodb:${local.scope}:table/${local.recovery}"
  database = "arn:aws:rds:${local.scope}:db:${local.db}"
  worker   = "arn:aws:lambda:${local.scope}:function:${local.name}"
}
data "aws_vpc" "dev" {
  filter {
    name   = "tag:Name"
    values = ["cloudsentinel-dev"]
  }
}
data "aws_subnets" "private" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.dev.id]
  }
  filter {
    name   = "tag:Name"
    values = ["cloudsentinel-dev-private-1", "cloudsentinel-dev-private-2"]
  }
}
resource "aws_db_subnet_group" "dr" {
  name       = local.name
  subnet_ids = data.aws_subnets.private.ids
  lifecycle {
    precondition {
      condition     = length(data.aws_subnets.private.ids) == 2
      error_message = "Two dedicated dev private subnets required"
    }
  }
}
resource "aws_security_group" "isolated" {
  name        = local.name
  vpc_id      = data.aws_vpc.dev.id
  description = "Quarantined DR database - no ingress"
}
resource "aws_db_instance" "source" {
  identifier                  = local.db
  db_name                     = "cloudsentineldr"
  engine                      = "postgres"
  engine_version              = "16"
  instance_class              = "db.t4g.micro"
  username                    = "csdr_admin"
  manage_master_user_password = true
  allocated_storage           = 20
  storage_type                = "gp3"
  storage_encrypted           = true
  multi_az                    = false
  publicly_accessible         = false
  db_subnet_group_name        = aws_db_subnet_group.dr.name
  vpc_security_group_ids      = [aws_security_group.isolated.id]
  backup_retention_period     = 1
  backup_window               = "17:00-17:30"
  maintenance_window          = "sun:18:00-sun:19:00"
  auto_minor_version_upgrade  = true
  copy_tags_to_snapshot       = true
  delete_automated_backups    = false
  deletion_protection         = true
  skip_final_snapshot         = false
  final_snapshot_identifier   = "${local.db}-final"
  lifecycle {
    prevent_destroy = true
  }
}
resource "aws_cloudwatch_log_group" "gate" {
  name              = "/aws/lambda/${local.name}"
  retention_in_days = 7
}
resource "aws_iam_role" "gate" {
  name               = "${local.name}-gate"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }] })
}
resource "aws_iam_role_policy" "gate" {
  name = "dr-gate"
  role = aws_iam_role.gate.name
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.gate.arn}:*" },
    { Effect = "Allow", Action = "dynamodb:GetItem", Resource = [for suffix in ["claims", "controls", "history"] : "${local.history}-${suffix}"], Condition = { "ForAllValues:StringLike" = { "dynamodb:LeadingKeys" = ["csdr-*"] } } },
    { Effect = "Allow", Action = "dynamodb:PutItem", Resource = [for suffix in ["claims", "history"] : "${local.history}-${suffix}"], Condition = { "ForAllValues:StringLike" = { "dynamodb:LeadingKeys" = ["csdr-*"] } } },
    { Effect = "Allow", Action = "dynamodb:GetItem", Resource = local.ledger_arn, Condition = { "ForAllValues:StringLike" = { "dynamodb:LeadingKeys" = ["csdr-*"] }, Null = { "dynamodb:LeadingKeys" = "false" } } },
    { Effect = "Allow", Action = "rds:DescribeDBInstances", Resource = [local.database, "${local.database}-candidate"] }
  ], var.restore_enabled ? [{ Effect = "Allow", Action = "rds:RestoreDBInstanceToPointInTime", Resource = [local.database, "${local.database}-candidate", aws_db_subnet_group.dr.arn, "arn:aws:rds:${local.scope}:pg:default.postgres16", "arn:aws:rds:${local.scope}:og:default:postgres-16"] }] : []) })
}
resource "aws_lambda_function" "gate" {
  function_name    = local.name
  role             = aws_iam_role.gate.arn
  runtime          = "python3.12"
  handler          = "control_plane.orchestrator.dr.handler"
  filename         = "${path.module}/dr.zip"
  source_code_hash = filebase64sha256("${path.module}/dr.zip")
  timeout          = 30
  memory_size      = 256
  environment {
    variables = merge({ for key in ["history", "claims", "controls"] : upper(key) => "${local.recovery}-${key}" }, {
    LEDGER = aws_dynamodb_table.ledger.name, RESTORE_ENABLED = tostring(var.restore_enabled), SUBNET_GROUP = aws_db_subnet_group.dr.name, DRILL_ID = local.safety.run, DRILL_STARTED = tostring(local.safety.started), SECURITY_GROUP = aws_security_group.candidate.id })
  }
  depends_on = [aws_iam_role_policy.gate]
}
resource "aws_iam_role" "workflow" {
  name               = "${local.name}-workflow"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Principal = { Service = "states.amazonaws.com" }, Action = "sts:AssumeRole", Condition = { ArnEquals = { "aws:SourceArn" = "arn:aws:states:${local.scope}:stateMachine:${local.name}" }, StringEquals = { "aws:SourceAccount" = "000000000000" } } }] })
}
resource "aws_iam_role_policy" "workflow" {
  name   = "invoke-dr-gate"
  role   = aws_iam_role.workflow.name
  policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = local.worker }] })
}
resource "aws_sfn_state_machine" "dr" {
  name       = local.name
  type       = "STANDARD"
  role_arn   = aws_iam_role.workflow.arn
  definition = templatefile("${path.module}/../../control-plane/orchestrator/dr.asl.json", { WorkerArn = local.worker })
  depends_on = [aws_iam_role_policy.workflow, aws_lambda_function.gate]
}
