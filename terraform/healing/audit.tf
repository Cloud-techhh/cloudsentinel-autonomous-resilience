# Enroll version 1 only. Retain old entries during explicit rotations.
resource "aws_kms_key" "audit" {
  for_each                           = toset(["1"])
  description                        = "CloudSentinel healing audit signing version ${each.key}"
  customer_master_key_spec           = "ECC_NIST_P256"
  key_usage                          = "SIGN_VERIFY"
  is_enabled                         = false
  deletion_window_in_days            = 30
  multi_region                       = false
  tags                               = { Purpose = "HealingAuditV1" }
  bypass_policy_lockout_safety_check = false
  policy                             = file("${path.module}/../healing-admin/key-policy.json")
  lifecycle {
    prevent_destroy = true
    precondition {
      condition     = can(regex("^arn:aws:sts::000000000000:assumed-role/cloudsentinel-dev-audit-custodian/[^/]+$", data.aws_caller_identity.audit_creator.arn))
      error_message = "Blocked pending independent custodian isolation and a separately reviewed KMS provider session."
    }
  }
}

# This guard deliberately blocks the current IAM user. Bind both resources to the
# same dedicated provider when the custodian session is separately approved.
data "aws_caller_identity" "audit_creator" {}
