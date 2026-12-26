variable "name" {
  type = string
}

variable "kubernetes_version" {
  type = string
  validation {
    condition     = can(regex("^1\\.[0-9]+$", var.kubernetes_version)) && try(tonumber(split(".", var.kubernetes_version)[1]) >= 28, false)
    error_message = "EKS 1.28 or later is required for default envelope encryption."
  }
}

variable "vpc_id" {
  type = string
}

variable "private_subnet_ids" {
  type = list(string)
}

variable "cluster_role_arn" {
  type = string
}

variable "node_role_arn" {
  type = string
}

variable "node_instance_type" {
  type = string
}

variable "retain_operator_endpoint" {
  type    = bool
  default = false
}

variable "private_path_verified" {
  type    = bool
  default = false
}

variable "public_access_cidrs" {
  description = "Approved IPv4 operator egress addresses (individual /32s)"
  type        = list(string)

  validation {
    condition = length(var.public_access_cidrs) == 1 && alltrue([
      for cidr in var.public_access_cidrs :
      can(cidrnetmask(cidr)) && endswith(cidr, "/32")
    ])
    error_message = "Specify individual approved IPv4 operator addresses as /32 CIDRs."
  }
}

variable "admin_principal_arn" {
  description = "IAM principal ARN granted namespace-scoped Kubernetes edit access"
  type        = string
  default     = ""
}

variable "admin_namespace" {
  description = "Kubernetes namespace for the namespace-scoped edit policy"
  type        = string
  default     = "default"
}
