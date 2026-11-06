# The whole stack without a domain (CloudFront in front of an internal ALB), with mocked providers.

mock_provider "aws" {
  source = "./tests/mocks"
}

mock_provider "random" {}

variables {
  brains = {
    nano = { priority = 20, kind = "consult", menu = "tests/fixtures/menu.json" }
  }
  consult_image_tag = "0.3.0-r1"
  force_destroy     = true
}

run "no_domain_poc_stack" {
  command = apply

  assert {
    condition     = output.brain_urls == { nano = "https://d111111abcdef8.cloudfront.net" }
    error_message = "Without a domain each brain is served at its CloudFront address."
  }

  assert {
    condition = (
      aws_ecr_repository.server.force_delete && aws_ecr_repository.consult.force_delete &&
      aws_s3_bucket.menus[0].force_destroy &&
      output.backup_vault_name != null
    )
    error_message = "force_destroy lets terraform destroy remove the repositories and the menus bucket with their contents."
  }
}
