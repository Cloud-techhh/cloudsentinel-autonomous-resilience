terraform {
  required_version = ">=1.6"
  required_providers {
    aws = { source = "hashicorp/aws", version = "6.75.0" }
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

# No trust enrollment or create permission until the administration boundary is protected.
resource "aws_iam_role" "custodian" {
  name                 = "cloudsentinel-dev-audit-custodian"
  description          = "Reserved for independent CloudSentinel audit key administration"
  max_session_duration = 3600
  assume_role_policy   = file("${path.module}/closed-trust.json")
  lifecycle {
    prevent_destroy = true
  }
}
