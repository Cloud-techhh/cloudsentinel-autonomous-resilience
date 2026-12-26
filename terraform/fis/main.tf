terraform {
  required_providers {
    aws        = { source = "hashicorp/aws", version = "6.75.0" }
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 2.38" }
  }
}
provider "aws" {
  region              = "ap-south-1"
  profile             = "cloudsentinel-admin"
  allowed_account_ids = ["000000000000"]
}
data "aws_eks_cluster" "dev" {
  name = "cloudsentinel-dev"
}
variable "bootstrap_role_arn" {
  description = "Existing administrator authorized to bootstrap Kubernetes RBAC"
  type        = string
  default     = ""
  validation {
    condition     = var.bootstrap_role_arn == "" || can(regex("^arn:aws:iam::000000000000:role/.+", var.bootstrap_role_arn))
    error_message = "Only a same-account bootstrap role is allowed"
  }
}
provider "kubernetes" {
  host                   = data.aws_eks_cluster.dev.endpoint
  cluster_ca_certificate = base64decode(data.aws_eks_cluster.dev.certificate_authority[0].data)
  exec {
    api_version = "client.authentication.k8s.io/v1beta1"
    command     = "aws"
    args        = concat(["eks", "get-token", "--region", "ap-south-1", "--profile", "cloudsentinel-admin", "--cluster-name", "cloudsentinel-dev"], var.bootstrap_role_arn == "" ? [] : ["--role-arn", var.bootstrap_role_arn])
  }
}
locals {
  design = jsondecode(file("${path.module}/../../fis/pod-termination-experiment.json"))
  target = local.design.experimentTargets.workload
  ns     = local.target.filters.namespace
  name   = "cloudsentinel-dev-fis"
}
resource "aws_iam_role" "fis" {
  name = local.name
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Allow", Principal = { Service = "fis.amazonaws.com" }, Action = "sts:AssumeRole",
    Condition = { StringEquals = { "aws:SourceAccount" = "000000000000" }, ArnLike = { "aws:SourceArn" = "arn:aws:fis:ap-south-1:000000000000:experiment/*" } }
  }] })
}
resource "aws_iam_role_policy" "fis" {
  role = aws_iam_role.fis.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = "eks:DescribeCluster", Resource = data.aws_eks_cluster.dev.arn },
    { Effect = "Allow", Action = ["ec2:DescribeSubnets", "tag:GetResources", "cloudwatch:DescribeAlarms"], Resource = "*" }
  ] })
}
resource "aws_eks_access_entry" "fis" {
  cluster_name      = data.aws_eks_cluster.dev.name
  principal_arn     = aws_iam_role.fis.arn
  type              = "STANDARD"
  kubernetes_groups = [local.name]
}
resource "kubernetes_service_account_v1" "fis" {
  metadata {
    name      = local.name
    namespace = kubernetes_namespace_v1.test.metadata[0].name
  }
}
resource "kubernetes_role_v1" "fis" {
  metadata {
    name      = local.name
    namespace = kubernetes_namespace_v1.test.metadata[0].name
  }
  rule {
    api_groups = [""]
    resources  = ["pods"]
    verbs      = ["get", "list", "create", "delete"]
  }
  rule {
    api_groups = [""]
    resources  = ["configmaps"]
    verbs      = ["get", "create", "patch", "delete"]
  }
}
resource "kubernetes_role_binding_v1" "fis" {
  metadata {
    name      = local.name
    namespace = kubernetes_namespace_v1.test.metadata[0].name
  }
  role_ref {
    api_group = "rbac.authorization.k8s.io"
    kind      = "Role"
    name      = kubernetes_role_v1.fis.metadata[0].name
  }
  subject {
    kind      = "Group"
    namespace = ""
    name      = one(aws_eks_access_entry.fis.kubernetes_groups)
    api_group = "rbac.authorization.k8s.io"
  }
  subject {
    kind      = "ServiceAccount"
    namespace = kubernetes_namespace_v1.test.metadata[0].name
    name      = kubernetes_service_account_v1.fis.metadata[0].name
  }
}
resource "aws_cloudwatch_metric_alarm" "guard" {
  alarm_name          = local.name
  namespace           = "CloudSentinel/Dev"
  metric_name         = "ServiceUnhealthy"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  statistic           = "Maximum"
  period              = 10
  evaluation_periods  = 1
  treat_missing_data  = "breaching"
}
resource "aws_fis_experiment_template" "pod" {
  description = "CloudSentinel dev single pod deletion"
  role_arn    = aws_iam_role.fis.arn
  depends_on  = [aws_iam_role_policy.fis, kubernetes_role_binding_v1.fis]
  lifecycle {
    precondition {
      condition     = local.ns == "cloudsentinel-test" && local.target.filters.deployment == "cloudsentinel-test-workload" && local.target.selectionMode == "ONE" && local.design.executionPolicy.maximumBlastRadius == 1
      error_message = "Only one dev test pod is permitted."
    }
  }
  target {
    name           = "workload"
    resource_type  = "aws:eks:pod"
    selection_mode = "COUNT(1)"
    parameters = {
      clusterIdentifier = data.aws_eks_cluster.dev.name
      namespace         = local.ns
      selectorType      = "labelSelector"
      selectorValue     = "app.kubernetes.io/name=${local.target.filters.deployment}"
    }
  }
  action {
    name      = "deleteOne"
    action_id = "aws:eks:pod-delete"
    parameter {
      key   = "kubernetesServiceAccount"
      value = local.name
    }
    target {
      key   = "Pods"
      value = "workload"
    }
  }
  stop_condition {
    source = "aws:cloudwatch:alarm"
    value  = aws_cloudwatch_metric_alarm.guard.arn
  }
}
output "template_id" {
  value = aws_fis_experiment_template.pod.id
}

resource "kubernetes_namespace_v1" "test" {
  metadata {
    name = local.ns
  }
  lifecycle {
    prevent_destroy = true
    precondition {
      condition     = local.ns == "cloudsentinel-test"
      error_message = "Dedicated test namespace required"
    }
  }
}

locals {
  operator = "arn:aws:iam::000000000000:user/cloudsentinel-admin"
}
resource "kubernetes_role_v1" "observer" {
  metadata {
    name      = "cloudsentinel-observer"
    namespace = kubernetes_namespace_v1.test.metadata[0].name
  }
  rule {
    api_groups = [""]
    resources  = ["pods"]
    verbs      = ["list"]
  }
  rule {
    api_groups = ["apps"]
    resources  = ["replicasets"]
    verbs      = ["list"]
  }
  rule {
    api_groups     = ["apps"]
    resources      = ["deployments"]
    resource_names = [local.target.filters.deployment]
    verbs          = ["get"]
  }
  rule {
    api_groups     = [""]
    resources      = ["services/proxy"]
    resource_names = ["${local.target.filters.deployment}:80"]
    verbs          = ["get"]
  }
}
resource "kubernetes_role_binding_v1" "observer" {
  metadata {
    name      = "cloudsentinel-observer"
    namespace = kubernetes_namespace_v1.test.metadata[0].name
  }
  role_ref {
    api_group = "rbac.authorization.k8s.io"
    kind      = "Role"
    name      = kubernetes_role_v1.observer.metadata[0].name
  }
  subject {
    kind      = "User"
    namespace = ""
    name      = local.operator
    api_group = "rbac.authorization.k8s.io"
  }
}
resource "kubernetes_cluster_role_v1" "health" {
  metadata {
    name = "cloudsentinel-dev-node-readiness"
  }
  rule {
    api_groups = [""]
    resources  = ["nodes"]
    verbs      = ["list"]
  }
}
resource "kubernetes_cluster_role_binding_v1" "health" {
  metadata {
    name = "cloudsentinel-dev-node-readiness"
  }
  role_ref {
    api_group = "rbac.authorization.k8s.io"
    kind      = "ClusterRole"
    name      = kubernetes_cluster_role_v1.health.metadata[0].name
  }
  subject {
    kind      = "User"
    namespace = ""
    name      = local.operator
    api_group = "rbac.authorization.k8s.io"
  }
}
