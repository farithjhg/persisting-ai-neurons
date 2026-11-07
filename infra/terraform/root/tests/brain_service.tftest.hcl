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
  target = aws_secretsmanager_secret.admin[0]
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
  listener_arn                = "arn:aws:elasticloadbalancing:us-east-1:123456789012:listener/app/neurons-prod/1/2"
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
    condition     = aws_lb_target_group.this[0].health_check[0].path == "/v1/brains/tutor" && aws_lb_target_group.this[0].health_check[0].matcher == "401"
    error_message = "The health check reads the brain's status without a token and expects 401 (up, with its brain token): /v1/health answers 200 without one."
  }

  assert {
    condition     = aws_lb_target_group.this[0].target_type == "ip" && aws_lb_target_group.this[0].port == 8000 && aws_lb_target_group.this[0].deregistration_delay == "30"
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
    condition     = sort([for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets : s.name]) == tolist(["NEURONS_ADMIN_TOKEN", "NEURONS_BRAIN_TOKEN", "NEURONS_CONNECTOR_TOKEN", "NEURONS_REPORT_KEY", "NEURONS_VERIFIER_TOKEN"])
    error_message = "The container gets the two tokens and the three trust credentials as secrets."
  }

  assert {
    condition     = toset([for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets : s.valueFrom]) == toset(concat([aws_secretsmanager_secret.brain.arn, aws_secretsmanager_secret.admin[0].arn], [for s in aws_secretsmanager_secret.trust : s.arn]))
    error_message = "The secrets come from this brain's own Secrets Manager secrets."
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
    condition     = one(aws_lb_listener_rule.this[0].condition).host_header[0].values == toset(["tutor.brains.example.com"]) && aws_lb_listener_rule.this[0].priority == 10
    error_message = "The listener rule routes tutor.brains.example.com at its priority."
  }

  assert {
    condition     = aws_route53_record.this[0].name == "tutor.brains.example.com" && output.url == "https://tutor.brains.example.com"
    error_message = "The brain is served at https://tutor.brains.example.com."
  }

  assert {
    condition     = aws_secretsmanager_secret.brain.name == "neurons-prod/tutor/brain-token" && aws_secretsmanager_secret.admin[0].name == "neurons-prod/tutor/admin-token"
    error_message = "Each brain has its own two secrets, named after it."
  }

  assert {
    condition     = random_password.brain.length == 48 && random_password.brain.special == false && random_password.admin[0].length == 48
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
    condition     = toset(one([for s in jsondecode(aws_iam_role_policy.execution.policy).Statement : s.Resource if s.Sid == "Tokens"])) == toset(concat([aws_secretsmanager_secret.brain.arn, aws_secretsmanager_secret.admin[0].arn], [for s in aws_secretsmanager_secret.trust : s.arn]))
    error_message = "The execution role reads only this brain's own secrets."
  }

  assert {
    condition = (
      aws_secretsmanager_secret.trust["connector"].name == "neurons-prod/tutor/connector-token" &&
      aws_secretsmanager_secret.trust["verifier"].name == "neurons-prod/tutor/verifier-token" &&
      aws_secretsmanager_secret.trust["report"].name == "neurons-prod/tutor/report-key" &&
      random_password.trust["report"].length == 64 && random_password.trust["connector"].length == 48
    )
    error_message = "Each brain has its own connector token, verifier token and 64-character report key."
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

run "consult_brain_serves_only_the_consult_edge" {
  command = apply

  module {
    source = "../modules/brain_service"
  }

  variables {
    name               = "nano"
    kind               = "consult"
    menu_bucket        = "neurons-prod-menus-abc"
    menu_key           = "menus/nano.json"
    menu_version       = "d41d8cd98f00b204e9800998ecf8427e"
    image              = "123456789012.dkr.ecr.us-east-1.amazonaws.com/neurons-prod-consult:0.3.0-r1"
    ecr_repository_arn = "arn:aws:ecr:us-east-1:123456789012:repository/neurons-prod-consult"
  }

  assert {
    condition     = [for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets : s.name] == ["WAITER_CONSULT_TOKEN"]
    error_message = "A consult brain gets exactly one secret, the consult token."
  }

  assert {
    condition     = length(aws_secretsmanager_secret.admin) == 0 && length(random_password.admin) == 0 && output.admin_token_secret_arn == null && length(aws_secretsmanager_secret.trust) == 0
    error_message = "A consult brain has no admin token and no trust credentials."
  }

  assert {
    condition     = aws_secretsmanager_secret.brain.name == "neurons-prod/nano/consult-token" && output.brain_token_secret_arn == aws_secretsmanager_secret.brain.arn
    error_message = "The consult token is its own secret, named after the brain, and is the one consumers get."
  }

  assert {
    condition     = jsondecode(aws_ecs_task_definition.this.container_definitions)[0].image == "123456789012.dkr.ecr.us-east-1.amazonaws.com/neurons-prod-consult:0.3.0-r1"
    error_message = "The consult brain runs the consult image."
  }

  assert {
    condition = (
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].command == ["--menu", "/data/brain/menu.json"] &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].dependsOn == [{ containerName = "menu", condition = "SUCCESS" }]
    )
    error_message = "The server reads the menu from the brain volume, and starts only after the menu container succeeded."
  }

  assert {
    condition = (
      jsondecode(aws_ecs_task_definition.this.container_definitions)[1].name == "menu" &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[1].essential == false &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[1].image == "public.ecr.aws/aws-cli/aws-cli:2.27.50" &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[1].command == ["s3", "cp", "--only-show-errors", "s3://neurons-prod-menus-abc/menus/nano.json", "/data/brain/menu.json"] &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[1].user == "10001:10001"
    )
    error_message = "A short-lived menu container copies the brain's menu from S3 onto the volume, as the server's uid."
  }

  assert {
    condition = (
      one([for s in jsondecode(aws_iam_role_policy.task.policy).Statement : s.Resource if s.Sid == "ReadOwnMenu"]) == "arn:aws:s3:::neurons-prod-menus-abc/menus/nano.json" &&
      one([for s in jsondecode(aws_iam_role_policy.task.policy).Statement : s.Action if s.Sid == "ReadOwnMenu"]) == "s3:GetObject"
    )
    error_message = "The task role may read only this brain's menu object."
  }

  assert {
    condition     = aws_ecs_service.this.triggers["menu"] == "d41d8cd98f00b204e9800998ecf8427e"
    error_message = "A new menu redeploys the task."
  }

  assert {
    condition     = aws_lb_target_group.this[0].health_check[0].path == "/consult/metrics" && aws_lb_target_group.this[0].health_check[0].matcher == "401"
    error_message = "The health check hits /consult/metrics and expects 401 (up, with its consult token)."
  }

  assert {
    condition = (
      one([for c in aws_lb_listener_rule.this[0].condition : c.path_pattern[0].values if length(c.path_pattern) > 0]) == toset(["/consult", "/consult/*"]) &&
      one([for c in aws_lb_listener_rule.this[0].condition : c.host_header[0].values if length(c.host_header) > 0]) == toset(["nano.brains.example.com"])
    )
    error_message = "Only nano.brains.example.com/consult and /consult/* reach the consult server (no floor waiter, /admin or /staff)."
  }

  assert {
    condition     = one([for s in jsondecode(aws_iam_role_policy.execution.policy).Statement : s.Resource if s.Sid == "Tokens"]) == [aws_secretsmanager_secret.brain.arn]
    error_message = "The execution role reads only the consult token."
  }

  assert {
    condition     = aws_ecs_service.this.desired_count == 1 && aws_ecs_service.this.deployment_maximum_percent == 100
    error_message = "A consult brain is one writer too (the answers file and the floor waiter's brain)."
  }
}

run "without_a_domain_the_brain_gets_its_own_cloudfront_distribution" {
  command = apply

  module {
    source = "../modules/brain_service"
  }

  variables {
    domain_name     = null
    hosted_zone_id  = null
    vpc_origin_id   = "vo_0123456789abcdef"
    cache_policy_id = "00000000-0000-0000-0000-000000000001"
  }

  assert {
    condition     = length(aws_route53_record.this) == 0 && output.url == "https://d111111abcdef8.cloudfront.net"
    error_message = "Without a domain there is no DNS record; the brain is served at its distribution's address."
  }

  assert {
    condition = (
      one(aws_cloudfront_distribution.this[0].origin).vpc_origin_config[0].vpc_origin_id == "vo_0123456789abcdef" &&
      one(one(aws_cloudfront_distribution.this[0].origin).custom_header).name == "X-Neurons-Brain" &&
      one(one(aws_cloudfront_distribution.this[0].origin).custom_header).value == "tutor"
    )
    error_message = "The distribution reaches the ALB through the VPC origin and names its brain in X-Neurons-Brain."
  }

  assert {
    condition = (
      aws_cloudfront_distribution.this[0].default_cache_behavior[0].viewer_protocol_policy == "https-only" &&
      aws_cloudfront_distribution.this[0].default_cache_behavior[0].cache_policy_id == "00000000-0000-0000-0000-000000000001" &&
      aws_cloudfront_distribution.this[0].viewer_certificate[0].cloudfront_default_certificate
    )
    error_message = "Viewers use HTTPS only, on CloudFront's certificate, with the cache policy that forwards Authorization."
  }

  assert {
    condition = (
      one([for c in aws_lb_listener_rule.this[0].condition : c.http_header[0].values if length(c.http_header) > 0]) == toset(["tutor"]) &&
      length([for c in aws_lb_listener_rule.this[0].condition : c if length(c.host_header) > 0]) == 0
    )
    error_message = "Behind CloudFront the listener rule matches X-Neurons-Brain, not a host."
  }
}

run "console_brain_is_private_and_reached_through_ecs_exec" {
  command = apply

  module {
    source = "../modules/brain_service"
  }

  variables {
    name                 = "lab"
    kind                 = "console"
    image                = "123456789012.dkr.ecr.us-east-1.amazonaws.com/neurons-prod-console:0.1.0"
    brain_image          = "123456789012.dkr.ecr.us-east-1.amazonaws.com/neurons-prod-server:0.3.0"
    brain_repository_arn = "arn:aws:ecr:us-east-1:123456789012:repository/neurons-prod-server"
    ecr_repository_arn   = "arn:aws:ecr:us-east-1:123456789012:repository/neurons-prod-console"
  }

  assert {
    condition = one([for s in jsondecode(aws_iam_role_policy.execution.policy).Statement : s.Resource if s.Sid == "EcrPull"]) == [
      "arn:aws:ecr:us-east-1:123456789012:repository/neurons-prod-console",
      "arn:aws:ecr:us-east-1:123456789012:repository/neurons-prod-server",
    ]
    error_message = "A console brain's execution role pulls both of its images: the console's and its episode server's."
  }

  assert {
    condition = (
      length(aws_lb_target_group.this) == 0 && length(aws_lb_listener_rule.this) == 0 &&
      length(aws_route53_record.this) == 0 && length(aws_cloudfront_distribution.this) == 0 &&
      length(aws_ecs_service.this.load_balancer) == 0 && output.url == null
    )
    error_message = "A console brain has no target group, listener rule, DNS name, distribution or URL."
  }

  assert {
    condition     = aws_ecs_service.this.enable_execute_command && aws_ecs_service.this.desired_count == 1
    error_message = "A console brain runs one task with ECS Exec on (the SSM tunnel)."
  }

  assert {
    condition = (
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].name == "server" &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].image == "123456789012.dkr.ecr.us-east-1.amazonaws.com/neurons-prod-server:0.3.0" &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].command == ["--name", "lab"] &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[0].readonlyRootFilesystem
    )
    error_message = "The task runs the episode server for the brain named lab, on a read-only root."
  }

  assert {
    condition = (
      jsondecode(aws_ecs_task_definition.this.container_definitions)[1].name == "console" &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[1].image == "123456789012.dkr.ecr.us-east-1.amazonaws.com/neurons-prod-console:0.1.0" &&
      jsondecode(aws_ecs_task_definition.this.container_definitions)[1].environment == [
        { name = "CONSOLE_BRAIN_NAME", value = "lab" },
        { name = "CONSOLE_BRAIN_URL", value = "http://127.0.0.1:8000" },
      ] &&
      sort([for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[1].secrets : s.name]) == tolist(["NEURONS_ADMIN_TOKEN", "NEURONS_BRAIN_TOKEN", "NEURONS_CONNECTOR_TOKEN", "NEURONS_VERIFIER_TOKEN"])
    )
    error_message = "The console runs next to it, pointed at the brain on localhost, with every credential but the report key."
  }

  assert {
    condition     = one([for s in jsondecode(aws_iam_role_policy.task.policy).Statement : s.Action if s.Sid == "EcsExec"]) == ["ssmmessages:CreateControlChannel", "ssmmessages:CreateDataChannel", "ssmmessages:OpenControlChannel", "ssmmessages:OpenDataChannel"]
    error_message = "The task role holds only the SSM channels ECS Exec needs, on top of its own mount."
  }
}

run "trust_credentials_can_be_turned_off" {
  command = plan

  module {
    source = "../modules/brain_service"
  }

  variables {
    trust_credentials = false
  }

  assert {
    condition     = length(aws_secretsmanager_secret.trust) == 0 && sort([for s in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets : s.name]) == tolist(["NEURONS_ADMIN_TOKEN", "NEURONS_BRAIN_TOKEN"])
    error_message = "Without trust credentials the server gets only its two tokens."
  }
}
