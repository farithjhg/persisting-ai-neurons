# The whole stack with an episode brain and a consult brain, with mocked providers (no credentials, no AWS calls).

mock_provider "aws" {
  source = "./tests/mocks"
}

mock_provider "random" {}

override_resource {
  target = module.brain["tutor"].aws_secretsmanager_secret.brain
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/tutor/brain-token-AAAAAA" }
}

override_resource {
  target = module.brain["tutor"].aws_secretsmanager_secret.admin[0]
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/tutor/admin-token-BBBBBB" }
}

override_resource {
  target = module.brain["nano"].aws_secretsmanager_secret.brain
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/nano/consult-token-CCCCCC" }
}

variables {
  domain_name    = "brains.example.com"
  hosted_zone_id = "Z0123456789ABCDEFGHIJ"
  brains = {
    tutor = { priority = 10 }
    nano  = { priority = 20, kind = "consult", menu = "tests/fixtures/menu.json" }
  }
}

run "episode_and_consult_brains_side_by_side" {
  command = apply

  variables {
    consult_image_tag = "0.3.0-r1"
  }

  assert {
    condition     = output.brain_urls == { tutor = "https://tutor.brains.example.com", nano = "https://nano.brains.example.com" }
    error_message = "Both kinds are served at https://<brain>.<domain_name>."
  }

  assert {
    condition     = output.admin_token_secret_arns["nano"] == null && output.admin_token_secret_arns["tutor"] != null
    error_message = "Only the episode brain has an admin token."
  }

  assert {
    condition     = output.brain_token_secret_arns["nano"] == "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/nano/consult-token-CCCCCC"
    error_message = "The consult brain's consumer token is its consult token."
  }

  assert {
    condition     = aws_ecr_repository.consult.name == "neurons-prod-consult" && aws_ecr_repository.consult.image_tag_mutability == "IMMUTABLE"
    error_message = "Consult images have their own immutable repository."
  }

  assert {
    condition = (
      aws_s3_object.menu["nano"].key == "menus/nano.json" &&
      aws_s3_object.menu["nano"].source_hash == filemd5("tests/fixtures/menu.json") &&
      length(aws_s3_object.menu) == 1 &&
      output.menus_bucket == aws_s3_bucket.menus[0].id
    )
    error_message = "Only the consult brain's menu is uploaded, to the private menus bucket, by hash."
  }

  assert {
    condition = (
      aws_s3_bucket_public_access_block.menus[0].block_public_acls &&
      aws_s3_bucket_public_access_block.menus[0].restrict_public_buckets &&
      aws_s3_bucket.menus[0].force_destroy == false
    )
    error_message = "The menus bucket is private and kept on destroy unless force_destroy is set."
  }
}

run "no_menus_bucket_without_a_consult_brain" {
  command = plan

  variables {
    brains = { tutor = { priority = 10 } }
  }

  assert {
    condition     = length(aws_s3_bucket.menus) == 0 && output.menus_bucket == null
    error_message = "An episode-only stack has no menus bucket."
  }
}

run "rejects_menu_on_an_episode_brain" {
  command = plan

  variables {
    brains = { tutor = { priority = 10, menu = "tests/fixtures/menu.json" } }
  }

  expect_failures = [var.brains]
}

run "rejects_a_menu_file_that_does_not_exist" {
  command = plan

  variables {
    brains = { nano = { priority = 20, kind = "consult", menu = "tests/fixtures/missing.json" } }
  }

  expect_failures = [var.brains]
}

run "rejects_a_consult_brain_without_a_menu" {
  command = plan

  variables {
    brains = { nano = { priority = 20, kind = "consult" } }
  }

  expect_failures = [var.brains]
}

run "rejects_unknown_kind" {
  command = plan

  variables {
    brains = { nano = { priority = 20, kind = "waiter" } }
  }

  expect_failures = [var.brains]
}

run "rejects_latest_consult_image_tag" {
  command = plan

  variables {
    consult_image_tag = "latest"
  }

  expect_failures = [var.consult_image_tag]
}

run "console_brain_next_to_the_others" {
  command = apply

  variables {
    brains = {
      tutor = { priority = 10 }
      lab   = { priority = 30, kind = "console" }
    }
    image_tag         = "0.3.0"
    console_image_tag = "0.1.0"
  }

  assert {
    condition     = output.brain_urls["lab"] == null && output.console_brains == ["lab"]
    error_message = "A console brain has no URL and is listed for the SSM tunnel."
  }

  assert {
    condition     = aws_ecr_repository.console.name == "neurons-prod-console" && aws_ecr_repository.console.image_tag_mutability == "IMMUTABLE"
    error_message = "Console images have their own immutable repository."
  }

  assert {
    condition     = output.admin_token_secret_arns["lab"] != null
    error_message = "A console brain keeps its admin token (the console declares knowledge with it)."
  }
}
