module "vpc" {
  source = "./modules/vpc"

  name               = "cloudsentinel-${var.environment}"
  vpc_cidr           = var.vpc_cidr
  availability_zones = var.availability_zones
}

module "ecr" {
  source = "./modules/ecr"

  name = "cloudsentinel-test-workload"
}

module "iam" {
  source = "./modules/iam"

  name                = "cloudsentinel-${var.environment}"
  github_organization = var.github_organization
  github_repository   = var.github_repository
  ecr_repository_arn  = module.ecr.repository_arn
}

module "eks" {
  source = "./modules/eks"

  name                     = "cloudsentinel-${var.environment}"
  kubernetes_version       = var.eks_version
  vpc_id                   = module.vpc.vpc_id
  private_subnet_ids       = module.vpc.private_subnet_ids
  cluster_role_arn         = module.iam.eks_cluster_role_arn
  node_role_arn            = module.iam.eks_node_role_arn
  node_instance_type       = var.node_instance_type
  public_access_cidrs      = var.eks_public_access_cidrs
  retain_operator_endpoint = var.retain_operator_endpoint
  private_path_verified    = var.private_path_verified
  admin_principal_arn      = "arn:aws:iam::000000000000:user/cloudsentinel-admin"
  admin_namespace          = "default"
}
