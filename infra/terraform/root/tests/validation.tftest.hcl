# Variable validation, with mocked providers: no credentials, no AWS calls. terraform -chdir=infra/terraform/root test

mock_provider "aws" {
  source = "./tests/mocks"
}

mock_provider "random" {}

variables {
  domain_name    = "brains.example.com"
  hosted_zone_id = "Z0123456789ABCDEFGHIJ"
  brains         = { tutor = { priority = 10 } }
}

run "valid_configuration_plans" {
  command = plan
}

run "rejects_brain_name_that_is_not_a_dns_label" {
  command = plan

  variables {
    brains = { Tutor_1 = { priority = 10 } }
  }

  expect_failures = [var.brains]
}

run "rejects_brain_name_whose_target_group_name_is_too_long" {
  command = plan

  variables {
    brains = { abcdefghijklmnopqrst = { priority = 10 } }
  }

  expect_failures = [var.brains]
}

run "rejects_duplicate_listener_priority" {
  command = plan

  variables {
    brains = {
      tutor = { priority = 10 }
      cafe  = { priority = 10 }
    }
  }

  expect_failures = [var.brains]
}

run "rejects_fargate_size_that_does_not_exist" {
  command = plan

  variables {
    brains = { tutor = { priority = 10, cpu = 256, memory = 4096 } }
  }

  expect_failures = [var.brains]
}

run "rejects_no_brain" {
  command = plan

  variables {
    brains = {}
  }

  expect_failures = [var.brains]
}

run "rejects_latest_image_tag" {
  command = plan

  variables {
    image_tag = "latest"
  }

  expect_failures = [var.image_tag]
}

run "rejects_domain_without_hosted_zone" {
  command = plan

  variables {
    hosted_zone_id = null
  }

  expect_failures = [var.hosted_zone_id]
}

run "rejects_narrowed_ingress_without_domain" {
  command = plan

  variables {
    domain_name           = null
    hosted_zone_id        = null
    allowed_ingress_cidrs = ["203.0.113.0/24"]
  }

  expect_failures = [var.allowed_ingress_cidrs]
}

run "rejects_tiny_waf_rate_limit" {
  command = plan

  variables {
    waf_rate_limit = 10
  }

  expect_failures = [var.waf_rate_limit]
}

run "rejects_log_retention_cloudwatch_does_not_offer" {
  command = plan

  variables {
    log_retention_days = 2
  }

  expect_failures = [var.log_retention_days]
}

run "rejects_small_vpc" {
  command = plan

  variables {
    vpc_cidr = "10.40.0.0/24"
  }

  expect_failures = [var.vpc_cidr]
}
