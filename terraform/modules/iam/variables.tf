variable "name" {
  type = string
}

variable "github_organization" {
  type    = string
  default = ""
}

variable "github_repository" {
  type    = string
  default = ""
}

variable "ecr_repository_arn" {
  type    = string
  default = ""
}
