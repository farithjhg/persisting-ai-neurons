# Credentials: an IAM Identity Center (SSO) profile, from var.aws_profile or AWS_PROFILE. Run `aws sso login` first;
# no access keys are configured here. The S3 backend takes its own `profile` from backend.hcl.
provider "aws" {
  region              = var.aws_region
  profile             = var.aws_profile
  allowed_account_ids = var.allowed_account_ids

  default_tags {
    tags = merge(var.tags, {
      project     = var.project
      environment = var.environment
      managed-by  = "terraform"
    })
  }
}
