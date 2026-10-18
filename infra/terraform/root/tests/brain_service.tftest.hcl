# The per-brain service module on its own, with mocked providers (no credentials, no AWS calls).

mock_provider "aws" {
  source = "./tests/mocks"
}

mock_provider "random" {}

override_resource {
  target = aws_secretsmanager_secret.brain
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/tutor/brain-token-AAAAAA" }
}

override_resource {
  target = aws_secretsmanager_secret.admin
  values = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:neurons-prod/tutor/admin-token-BBBBBB" }
}

variables {
  name                        = "tutor"
  name_prefix                 = "neurons-prod"
  cpu                         = 256
  memory                      = 512
  image                       = "123456789012.dkr.ecr.us-east-1.amazonaws.com/neurons-prod-server:0.3.0"
  run                         = true
  cluster_arn                 = "arn:aws:ecs:us-east-1:123456789012:cluster/neurons-prod"
  vpc_id                      = "vpc-1234"
  subnet_ids                  = ["subnet-aaaa", "subnet-bbbb"]
  assign_public_ip            = true
  security_group_id           = "sg-tasks"
  container_port              = 8000
  posix_uid                   = 10001
  file_system_id              = "fs-1234"
  file_system_arn             = "arn:aws:elasticfilesystem:us-east-1:123456789012:file-system/fs-1234"
  access_point_id             = "fsap-1234"
  access_point_arn            = "arn:aws:elasticfilesystem:us-east-1:123456789012:access-point/fsap-1234"
  https_listener_arn          = "arn:aws:elasticloadbalancing:us-east-1:123456789012:listener/app/neurons-prod/1/2"
  listener_priority           = 10
  domain_name                 = "brains.example.com"
  hosted_zone_id              = "Z0123456789ABCDEFGHIJ"
  alb_dns_name                = "neurons-prod-1.us-east-1.elb.amazonaws.com"
  alb_zone_id                 = "Z35SXDOTRQ7X7K"
  ecr_repository_arn          = "arn:aws:ecr:us-east-1:123456789012:repository/neurons-prod-server"
  log_retention_days          = 30
  secret_recovery_window_days = 7
}

run "one_writer_service_behind_its_host_rule" {
  command = apply

  module {
    source = "../modules/brain_service"
  }

  assert {
    condition     = aws_lb_target_group.this.health_check[0].path == "/v1/health" && aws_lb_target_group.this.health_check[0].matcher == "401"
    error_message = "The health check hits /v1/health and expects 401 (up, with its brain token)."
  }

  assert {
    condition     = aws_lb_target_group.this.target_type == "ip" && aws_lb_target_group.this.port == 8000 && aws_lb_target_group.this.deregistration_delay == "30"
    error_message = "The target group sends to the task IP on 8000 and drains in 30 s."
  }

  assert {
    condition     = aws_ecs_service.this.desired_count == 1
    error_message = "A brain with an image runs exactly one task."
  }

  assert {
    condition     = aws_ecs_service.this.deployment_minimum_healthy_percent == 0 && aws_ecs_service.this.deployment_maximum_percent == 100
    error_message = "Deploys stop the old task before starting the new one (one writer)."
  }

  assert {
    condition     = aws_ecs_service.this.availability_zone_rebalancing == "DISABLED"
    error_message = "AZ rebalancing never starts a second task."
  }

  assert {
    condition     = aws_ecs_service.this.deployment_circuit_breaker[0].enable && aws_ecs_service.this.deployment_circuit_breaker[0].rollback
    error_message = "A failed deploy rolls back."
  }

  assert {
    condition     = sort([for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets : s.name]) == tolist(["NEURONS_ADMIN_TOKEN", "NEURONS_BRAIN_TOKEN"])
    error_message = "The container gets exactly the two tokens as secrets."
  }

  assert {
    condition     = toset([for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets : s.valueFrom]) == toset([aws_secretsmanager_secret.brain.arn, aws_secretsmanager_secret.admin.arn])
    error_message = "The secrets come from this brain's two Secrets Manager secrets."
  }

  assert {
    condition     = length(try(jsondecode(aws_ecs_task_definition.this.container_definitions)[0].environment, [])) == 0
    error_message = "No token (nor anything else) is passed as a plain environment value."
  }

  assert {
    condition = (
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].readonlyRootFilesystem == true &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].user == "10001:10001" &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].command == ["--name", "tutor"]
    )
    error_message = "The server runs as 10001:10001 on a read-only root, serving the brain named tutor."
  }

  assert {
    condition     = jsondecode(aws_ecs_task_definition.this.container_definitions)[0].mountPoints[0].containerPath == "/data/brain"
    error_message = "The brain volume is mounted where the image's ENTRYPOINT looks for it."
  }

  assert {
    condition = (
      one(aws_ecs_task_definition.this.volume).efs_volume_configuration[0].transit_encryption == "ENABLED" &&
      one(aws_ecs_task_definition.this.volume).efs_volume_configuration[0].authorization_config[0].iam == "ENABLED" &&
      one(aws_ecs_task_definition.this.volume).efs_volume_configuration[0].authorization_config[0].access_point_id == "fsap-1234"
    )
    error_message = "EFS is mounted over TLS, with IAM, through the brain's access point."
  }

  assert {
    condition     = one(aws_lb_listener_rule.this.condition).host_header[0].values == toset(["tutor.brains.example.com"]) && aws_lb_listener_rule.this.priority == 10
    error_message = "The listener rule routes tutor.brains.example.com at its priority."
  }

  assert {
    condition     = aws_route53_record.this.name == "tutor.brains.example.com" && output.url == "https://tutor.brains.example.com"
    error_message = "The brain is served at https://tutor.brains.example.com."
  }

  assert {
    condition     = aws_secretsmanager_secret.brain.name == "neurons-prod/tutor/brain-token" && aws_secretsmanager_secret.admin.name == "neurons-prod/tutor/admin-token"
    error_message = "Each brain has its own two secrets, named after it."
  }

  assert {
    condition     = random_password.brain.length == 48 && random_password.brain.special == false && random_password.admin.length == 48
    error_message = "Tokens are 48 alphanumerics."
  }

  assert {
    condition = (
      jsondecode(aws_iam_role_policy.task.policy).Statement[0].Condition.StringEquals["elasticfilesystem:AccessPointArn"] == "arn:aws:elasticfilesystem:us-east-1:123456789012:access-point/fsap-1234" &&
      length(jsondecode(aws_iam_role_policy.task.policy).Statement) == 1
    )
    error_message = "The task role may mount only through its own access point."
  }

  assert {
    condition     = toset(one([for s in jsondecode(aws_iam_role_policy.execution.policy).Statement : s.Resource if s.Sid == "Tokens"])) == toset([aws_secretsmanager_secret.brain.arn, aws_secretsmanager_secret.admin.arn])
    error_message = "The execution role reads only this brain's two secrets."
  }
}

run "no_image_yet_means_no_task" {
  command = apply

  module {
    source = "../modules/brain_service"
  }

  variables {
    run = false
  }

  assert {
    condition     = aws_ecs_service.this.desired_count == 0
    error_message = "Before an image is pushed the service runs no task."
  }
}
