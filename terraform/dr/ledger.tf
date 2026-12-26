locals {
  ledger_arn = "arn:aws:dynamodb:${local.scope}:table/${aws_dynamodb_table.ledger.name}"
}

resource "aws_dynamodb_table" "ledger" {
  name                        = "${local.name}-ledger"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "stream"
  range_key                   = "slot"
  deletion_protection_enabled = true
  attribute {
    name = "stream"
    type = "S"
  }
  attribute {
    name = "slot"
    type = "S"
  }
  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }
  server_side_encryption {
    enabled = true
  }
  point_in_time_recovery {
    enabled                 = true
    recovery_period_in_days = 4
  }
  lifecycle {
    prevent_destroy = true
  }
}

# Deliberately unattached until private execution identities are approved.
resource "aws_iam_policy" "ledger" {
  for_each = {
    writer = ["dynamodb:GetItem", "dynamodb:PutItem"]
    replay = ["dynamodb:GetItem", "dynamodb:Query"]
  }
  name = "${local.name}-ledger-${each.key}"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = each.value
      Resource = local.ledger_arn
      Condition = {
        "ForAllValues:StringLike" = { "dynamodb:LeadingKeys" = ["csdr-*"] }
        Null                      = { "dynamodb:LeadingKeys" = "false" }
      }
    }]
  })
}
