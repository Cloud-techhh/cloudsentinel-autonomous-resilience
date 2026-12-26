variable "bootstrap_kubernetes" {
  type        = bool
  default     = true
  description = "Set false only during initial AWS-only bootstrap, before Kubernetes objects are managed."
}

provider "kubernetes" {
  config_path    = pathexpand("~/.kube/config")
  config_context = "arn:aws:eks:ap-south-1:000000000000:cluster/cloudsentinel-dev"
}

resource "kubernetes_namespace_v1" "dr" {
  count = var.bootstrap_kubernetes ? 1 : 0
  metadata {
    name   = "cloudsentinel-dr"
    labels = { "pod-security.kubernetes.io/enforce" = "restricted" }
  }
}
resource "aws_iam_role" "private" {
  for_each           = local.safety.identities
  name               = "${local.name}-${each.key}"
  assume_role_policy = jsonencode(each.value.trust)
}
resource "aws_iam_role_policy" "private" {
  for_each = local.safety.identities
  name     = "drill-only"
  role     = aws_iam_role.private[each.key].name
  policy   = jsonencode(each.value.inline)
}
resource "kubernetes_service_account_v1" "private" {
  for_each = { for k, v in local.safety.identities : k => v if var.bootstrap_kubernetes }
  metadata {
    name        = each.value.serviceAccount
    namespace   = kubernetes_namespace_v1.dr[0].metadata[0].name
    annotations = { "eks.amazonaws.com/role-arn" = aws_iam_role.private[each.key].arn }
  }
  automount_service_account_token = false
}
# Workers require no Kubernetes API verbs. Readiness observers can inspect only two named pods.
resource "kubernetes_role_v1" "observer" {
  count = var.bootstrap_kubernetes ? 1 : 0
  metadata {
    name      = "dr-readiness"
    namespace = kubernetes_namespace_v1.dr[0].metadata[0].name
  }
  rule {
    api_groups     = [""]
    resources      = ["pods"]
    resource_names = ["csdr-writer", "csdr-replay"]
    verbs          = ["get"]
  }
}
resource "kubernetes_role_binding_v1" "observer" {
  count = var.bootstrap_kubernetes ? 1 : 0
  metadata {
    name      = "dr-readiness"
    namespace = kubernetes_namespace_v1.dr[0].metadata[0].name
  }
  role_ref {
    api_group = "rbac.authorization.k8s.io"
    kind      = "Role"
    name      = kubernetes_role_v1.observer[0].metadata[0].name
  }
  subject {
    kind      = "Group"
    name      = "cloudsentinel-dr-observers"
    api_group = "rbac.authorization.k8s.io"
  }
}
