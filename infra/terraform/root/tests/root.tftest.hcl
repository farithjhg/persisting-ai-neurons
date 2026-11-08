# The whole stack with two brains, with mocked providers (no credentials, no AWS calls).

mock_provider "aws" {
  source = "./tests/mocks"
}

mock_provider "random" {}

# Distinct ARNs per secret, so the test can tell each brain's secrets apart (the shared mock gives them all one).
override_resource {
  target = module.brain["tutor"].aws_secretsmanager_secret.brain
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/tutor/brain-token-AAAAAA" }
}

override_resource {
  target = module.brain["tutor"].aws_secretsmanager_secret.admin[0]
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/tutor/admin-token-BBBBBB" }
}

override_resource {
  target = module.brain["cafe"].aws_secretsmanager_secret.brain
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/cafe/brain-token-CCCCCC" }
}

override_resource {
  target = module.brain["cafe"].aws_secretsmanager_secret.admin[0]
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/cafe/admin-token-DDDDDD" }
}

variables {
  domain_name    = "brains.example.com"
  hosted_zone_id = "Z0123456789ABCDEFGHIJ"
  brains = {
    tutor = { priority = 10 }
    cafe  = { priority = 20, cpu = 512, memory = 1024 }
  }
}

run "first_apply_without_image" {
  command = apply

  assert {
    condition     = output.brain_urls == { tutor = "https://tutor.brains.example.com", cafe = "https://cafe.brains.example.com" }
    error_message = "Each brain gets https://<brain>.<domain_name>."
  }

  assert {
    condition     = output.service_names == { tutor = "tutor", cafe = "cafe" }
    error_message = "One ECS service per brain."
  }

  assert {
    condition     = output.log_group_names == { tutor = "/neurons-prod/tutor", cafe = "/neurons-prod/cafe" }
    error_message = "One log group per brain."
  }

  assert {
    condition = length(distinct(concat(
      values(output.brain_token_secret_arns), values(output.admin_token_secret_arns)
    ))) == 4
    error_message = "Each brain gets its own brain and admin secrets."
  }

  assert {
    condition     = output.backup_vault_name == "neurons-prod-brains" && output.web_acl_arn != null
    error_message = "Backups and WAF are on by default."
  }
}

run "second_apply_with_image" {
  command = apply

  variables {
    image_tag = "0.3.0"
  }

  assert {
    condition     = output.brain_urls["tutor"] == "https://tutor.brains.example.com"
    error_message = "Setting image_tag keeps the brains where they are."
  }
}
