# Partial configuration: bucket, key, region and kms_key_id come from backend.hcl (see backend.hcl.example and the
# bootstrap stack's backend_hcl output): terraform init -backend-config=backend.hcl
# use_lockfile locks the state with an S3 lock object (Terraform >= 1.10), no DynamoDB table needed.
terraform {
  backend "s3" {
    encrypt      = true
    use_lockfile = true
  }
}
