variable "aws_region" {
  description = "AWS region of the state bucket (use the same region as the main stack)."
  type        = string

  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]$", var.aws_region))
    error_message = "aws_region must be an AWS region name such as us-east-1."
  }
}

variable "aws_profile" {
  description = "AWS CLI profile to use, typically an IAM Identity Center (SSO) profile from `aws configure sso`. Null uses the standard credential chain (AWS_PROFILE, then the default profile). Also written into the backend_hcl output."
  type        = string
  default     = null
}

variable "allowed_account_ids" {
  description = "Account ids Terraform may act on. An SSO session for the wrong account then fails before any change. Null allows any account."
  type        = list(string)
  default     = null

  validation {
    condition     = var.allowed_account_ids == null || alltrue([for id in coalesce(var.allowed_account_ids, []) : can(regex("^[0-9]{12}$", id))])
    error_message = "allowed_account_ids must be 12-digit AWS account ids."
  }
}

variable "project" {
  description = "Project name, used in resource names and tags."
  type        = string
  default     = "neurons"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,20}$", var.project))
    error_message = "project must be 2-21 lowercase letters, digits or '-', starting with a letter."
  }
}

variable "state_bucket_name" {
  description = "Name of the S3 state bucket. Null builds <project>-tfstate-<account id>-<region>, unique per account and region."
  type        = string
  default     = null

  validation {
    condition     = var.state_bucket_name == null || can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.state_bucket_name))
    error_message = "state_bucket_name must be a valid S3 bucket name (3-63 lowercase letters, digits, '.' or '-')."
  }
}

variable "noncurrent_version_retention_days" {
  description = "Days an overwritten state version is kept. Old versions hold old tokens: keep this short but long enough to roll back."
  type        = number
  default     = 90

  validation {
    condition     = var.noncurrent_version_retention_days >= 1
    error_message = "noncurrent_version_retention_days must be at least 1."
  }
}

variable "environment" {
  description = "Environment of the main stack (its `environment` variable); names the state key <project>/<environment>/terraform.tfstate."
  type        = string
  default     = "prod"
}

variable "force_destroy" {
  description = "Let `terraform destroy` delete the state bucket with every state version in it, and schedule the KMS key's deletion after 7 days. Set it only for the final teardown of a POC, after the main stack is destroyed."
  type        = bool
  default     = false
}
