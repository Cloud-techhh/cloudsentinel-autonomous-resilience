variable "temporary_clients" {
  type    = bool
  default = false
}
variable "access_minutes" {
  type    = object({ writer = number, replay = number })
  default = { writer = 15, replay = 90 }
  validation {
    condition     = var.access_minutes.writer >= 12 && var.access_minutes.writer <= 15 && var.access_minutes.replay >= 2 && var.access_minutes.replay <= 90 && alltrue([for m in values(var.access_minutes) : floor(m) == m])
    error_message = "Writer access must expire between minutes 12 and 15 and replay between minutes 2 and 90."
  }
}
locals {
  clients = { for role, mins in var.access_minutes : role => {
    name    = "${local.name}-client-${role}"
    expires = local.window.started + mins * 60
    db      = role == "writer" ? local.database : local.candidate
    group   = role == "writer" ? aws_security_group.isolated.id : aws_security_group.candidate.id
  } if var.temporary_clients }
  eni_actions = ["ec2:CreateNetworkInterface", "ec2:DescribeNetworkInterfaces", "ec2:DescribeSubnets", "ec2:DeleteNetworkInterface", "ec2:AssignPrivateIpAddresses", "ec2:UnassignPrivateIpAddresses"]
}
resource "aws_security_group" "client" {
  for_each    = local.clients
  name        = each.value.name
  vpc_id      = data.aws_vpc.dev.id
  description = "Outbound only. Temporary CloudSentinel drill client"
  tags        = local.tags
  egress {
    protocol        = "tcp"
    from_port       = 5432
    to_port         = 5432
    security_groups = [each.value.group]
  }
  # Regional public AWS APIs through existing NAT. No public inbound rules.
  egress {
    protocol    = "tcp"
    from_port   = 443
    to_port     = 443
    cidr_blocks = ["0.0.0.0/0"]
  }
}
resource "aws_secretsmanager_secret" "client" {
  for_each                = local.clients
  name                    = "cloudsentinel-dev-dr/${local.window.run}/${each.key}"
  recovery_window_in_days = 0
  tags                    = local.tags
}
resource "aws_cloudwatch_log_group" "client" {
  # Keep audit logs independently of the temporary clients and their leases.
  for_each          = toset(["writer", "replay"])
  name              = "/aws/lambda/${local.name}-client-${each.key}"
  retention_in_days = 7
  tags              = { Project = "CloudSentinel", Temporary = "true", DrillId = "csdr-drill-20261226-1000", ExpiresAt = "1798286400" }
}
resource "aws_iam_role" "client" {
  for_each           = local.clients
  name               = each.value.name
  assume_role_policy = aws_iam_role.gate.assume_role_policy
  tags               = local.tags
}
locals {
  access_time = { for role, c in local.clients : role => {
    DateGreaterThanEquals = { "aws:CurrentTime" = timeadd("1970-01-01T00:00:00Z", "${local.window.started}s") }
    DateLessThan          = { "aws:CurrentTime" = timeadd("1970-01-01T00:00:00Z", "${c.expires}s") }
  } }
}
# The exact ARN includes a random suffix. Keep the rest of the reviewed policy visible at plan time.
locals {
  client_policy = { for role, client in local.clients : role => jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = local.eni_actions, Resource = "*", Condition = { StringEquals = { "aws:RequestedRegion" = "ap-south-1" } } },
    { Effect = "Deny", Action = local.eni_actions, Resource = "*", Condition = { ArnEquals = { "lambda:SourceFunctionArn" = "arn:aws:lambda:${local.scope}:function:${client.name}" } } },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "arn:aws:logs:${local.scope}:log-group:/aws/lambda/${client.name}:*" },
    { Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = "CLIENT_SECRET_ARN", Condition = local.access_time[role] },
    { Effect = "Allow", Action = "rds:DescribeDBInstances", Resource = client.db, Condition = local.access_time[role] },
    { Effect = "Allow", Action = ["dynamodb:GetItem", role == "writer" ? "dynamodb:PutItem" : "dynamodb:Query"], Resource = local.ledger_arn, Condition = merge(local.access_time[role], { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = [local.window.run] }, Null = { "dynamodb:LeadingKeys" = "false" } }) },
    { Effect = "Allow", Action = "dynamodb:GetItem", Resource = [for k in ["history", "controls"] : "${local.history}-${k}"], Condition = merge(local.access_time[role], { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = [local.window.run] }, Null = { "dynamodb:LeadingKeys" = "false" } }) }
  ] }) }
}
output "drill_client_review" {
  value = var.temporary_clients ? { for role, policy in local.client_policy : role => {
    policy      = jsondecode(policy)
    secret_name = aws_secretsmanager_secret.client[role].name
  } } : null
  description = "CLIENT_SECRET_ARN resolves only to this role's exact generated Secrets Manager ARN."
}
resource "aws_iam_role_policy" "client" {
  for_each = local.clients
  role     = aws_iam_role.client[each.key].name
  name     = "bounded-client"
  policy   = replace(local.client_policy[each.key], "CLIENT_SECRET_ARN", aws_secretsmanager_secret.client[each.key].arn)
}
resource "aws_lambda_function" "client" {
  for_each         = local.clients
  function_name    = each.value.name
  role             = aws_iam_role.client[each.key].arn
  filename         = "${path.module}/clients.zip"
  source_code_hash = filebase64sha256("${path.module}/clients.zip")
  handler          = "control_plane.recovery.dr_client.handler"
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  memory_size      = 512
  timeout          = 840
  tags             = local.tags
  vpc_config {
    subnet_ids         = data.aws_subnets.private.ids
    security_group_ids = [aws_security_group.client[each.key].id]
  }
  environment {
    variables = {
      DRILL_ID       = local.window.run
      DRILL_STARTED  = tostring(local.window.started)
      CLIENT_EXPIRES = tostring(each.value.expires)
      CLIENT_ROLE    = each.key
      DB_GROUP       = each.value.group
      CLIENT_SECRET  = aws_secretsmanager_secret.client[each.key].arn
      LEDGER         = aws_dynamodb_table.ledger.name
      PSYCOPG_IMPL   = "binary"
    }
  }
  depends_on = [aws_cloudwatch_log_group.client, aws_iam_role_policy.client]
  lifecycle {
    precondition {
      condition     = local.armed && can(regex("^csdr-drill-[a-z0-9-]{1,48}$", local.window.run)) && !var.restore_enabled && !var.bootstrap_kubernetes && var.responder_email == null
      error_message = "Use a dedicated csdr-drill- window with restoration, EKS bootstrap and email disabled."
    }
  }
}
