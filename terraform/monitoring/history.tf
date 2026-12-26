# Operational history only. The existing recovery tables and signed audit journal stay separate.
resource "aws_dynamodb_table" "telemetry" {
  name         = "${local.name}-incidents"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "sk"
  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
  }
  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }
  deletion_protection_enabled = true
  lifecycle {
    prevent_destroy = true
  }
}
