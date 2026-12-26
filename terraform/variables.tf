variable "aws_region" {
  description = "AWS region for the CloudSentinel development environment"
  type        = string
  default     = "ap-south-1"
}

variable "environment" {
  description = "Deployment environment name"
  type        = string
  default     = "dev"
}

variable "vpc_cidr" {
  description = "CIDR block for the development VPC"
  type        = string
  default     = "10.20.0.0/16"
}

variable "availability_zones" {
  description = "Two availability zones used for public and private subnets"
  type        = list(string)
  default     = ["ap-south-1a", "ap-south-1b"]
}

variable "github_organization" {
  description = "GitHub organization allowed to assume the CI role"
  type        = string
  default     = ""
}

variable "github_repository" {
  description = "GitHub repository allowed to assume the CI role"
  type        = string
  default     = ""
}

variable "eks_version" {
  description = "Supported Amazon EKS Kubernetes version"
  type        = string
  default     = "1.37"
}

variable "node_instance_type" {
  description = "Small practical managed node group instance type"
  type        = string
  default     = "t3.small"
}

variable "eks_public_access_cidrs" {
  description = "Approved IPv4 operator egress addresses for the EKS public API endpoint (individual /32s)"
  type        = list(string)
}

variable "retain_operator_endpoint" {
  description = "Explicitly retain the existing single-address operator endpoint during private migration"
  type        = bool
  default     = false
}

variable "private_path_verified" {
  description = "Only set after independent verification of private administrator and emergency connectivity"
  type        = bool
  default     = false
}
