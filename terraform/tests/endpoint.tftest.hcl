mock_provider "aws" {}
mock_provider "tls" {
  mock_data "tls_certificate" {
    defaults = { certificates = [{ sha1_fingerprint = "0123456789012345678901234567890123456789" }] }
  }
}

variables {
  name                = "fixture"
  kubernetes_version  = "1.37"
  vpc_id              = "vpc-00000000000000000"
  private_subnet_ids  = ["subnet-00000000000000001", "subnet-00000000000000002"]
  cluster_role_arn    = "arn:aws:iam::000000000000:role/fixture-cluster"
  node_role_arn       = "arn:aws:iam::000000000000:role/fixture-worker"
  node_instance_type  = "t3.small"
  public_access_cidrs = ["192.0.2.9/32"]
}

run "prevent_lockout" {
  module {
    source = "./modules/eks"
  }
  command         = plan
  expect_failures = [aws_eks_cluster.this]
}

run "reject_pre_envelope_versions" {
  module {
    source = "./modules/eks"
  }
  command = plan
  variables {
    kubernetes_version    = "1.27"
    private_path_verified = true
  }
  expect_failures = [var.kubernetes_version]
}

run "verified_private" {
  module {
    source = "./modules/eks"
  }
  command = plan
  variables {
    private_path_verified = true
  }
  assert {
    condition     = !aws_eks_cluster.this.vpc_config[0].endpoint_public_access && aws_eks_cluster.this.vpc_config[0].endpoint_private_access
    error_message = "Verified private access must close the public endpoint."
  }
}

run "retain_restricted_access" {
  module {
    source = "./modules/eks"
  }
  command = plan
  variables {
    retain_operator_endpoint = true
  }
  assert {
    condition     = aws_eks_cluster.this.vpc_config[0].endpoint_public_access && aws_eks_cluster.this.vpc_config[0].endpoint_private_access
    error_message = "Preserve both paths during the approved transition."
  }
}
