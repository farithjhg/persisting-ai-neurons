output "state_bucket_name" {
  description = "Name of the S3 bucket that holds the main stack's state."
  value       = aws_s3_bucket.state.bucket
}

output "kms_key_arn" {
  description = "ARN of the KMS key that encrypts the state objects."
  value       = aws_kms_key.state.arn
}

output "region" {
  description = "Region of the state bucket."
  value       = data.aws_region.current.region
}

output "backend_hcl" {
  description = "Contents for infra/terraform/root/backend.hcl (terraform init -backend-config=backend.hcl)."
  value = format("%s\n", join("\n", concat(
    [
      "bucket     = \"${aws_s3_bucket.state.bucket}\"",
      "key        = \"${var.project}/${var.environment}/terraform.tfstate\"",
      "region     = \"${data.aws_region.current.region}\"",
      "kms_key_id = \"${aws_kms_key.state.arn}\"",
    ],
    # The SSO profile, when one is set, so the S3 backend signs in the same way as the provider.
    var.aws_profile == null ? [] : ["profile    = \"${var.aws_profile}\""],
  )))
}
