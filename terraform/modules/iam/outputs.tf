output "eks_cluster_role_arn" {
  value = aws_iam_role.eks_cluster.arn
}

output "eks_node_role_arn" {
  value = aws_iam_role.eks_node.arn
}

output "oidc_provider_arn" {
  value = try(aws_iam_openid_connect_provider.github[0].arn, null)
}

output "github_ci_role_arn" {
  value = try(aws_iam_role.github_ci[0].arn, null)
}
