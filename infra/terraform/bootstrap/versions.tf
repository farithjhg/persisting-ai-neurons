terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

# Credentials: an IAM Identity Center (SSO) profile, from var.aws_profile or AWS_PROFILE. Run `aws sso login` first;
# no access keys are configured here.
provider "aws" {
  region              = var.aws_region
  profile             = var.aws_profile
  allowed_account_ids = var.allowed_account_ids

  default_tags {
    tags = {
      project    = var.project
      managed-by = "terraform"
      stack      = "bootstrap"
    }
  }
}
