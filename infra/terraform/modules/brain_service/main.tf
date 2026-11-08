# One brain: an ECS service that runs at most one task (the store holds brain.lock, so a second task could not open the
# brain and would fail), its log group, its target group and host rule on the shared HTTPS listener, and its DNS name.
# kind = "consult" runs the waiter consult server instead of the episode server: same shape, its own token, command
# and health path, and only /consult and /consult/* are routed to it. Its menu is the host's data, so it is never in
# the image: a short-lived "menu" container copies it from S3 onto the brain's volume before the server starts.
#
# Without a domain the brain is served by its own CloudFront distribution instead of <name>.<domain_name>.
#
# kind = "console" is private: the episode server (var.brain_image) and the Brain Console (var.image) share one task,
# the console reaching the brain on localhost. There is no target group, listener rule, DNS name or distribution;
# ECS Exec is on and the console is reached through an SSM port-forwarding tunnel (deploy/open-console.ps1).

data "aws_region" "current" {}

locals {
  tls     = var.domain_name != null
  host    = local.tls ? "${var.name}.${var.domain_name}" : null
  consult = var.kind == "consult"
  console = var.kind == "console"
  public  = !local.console
  # The trust layer's independent credentials (connector and verifier tokens, report key): episode and console brains.
  trust = !local.consult && var.trust_credentials
  menu  = "/data/brain/menu.json"

  secrets = local.consult ? [
    { name = "WAITER_CONSULT_TOKEN", valueFrom = aws_secretsmanager_secret.brain.arn },
    ] : [
    { name = "NEURONS_BRAIN_TOKEN", valueFrom = aws_secretsmanager_secret.brain.arn },
    { name = "NEURONS_ADMIN_TOKEN", valueFrom = aws_secretsmanager_secret.admin[0].arn },
  ]
  trust_secrets = [for name, secret in aws_secretsmanager_secret.trust : { name = local.trust_env[name], valueFrom = secret.arn }]
  # The console calls the connector and verifier routes; only the server verifies signed reports.
  console_secrets = concat(local.secrets, [for item in local.trust_secrets : item if item.name != "NEURONS_REPORT_KEY"])

  # Each image's ENTRYPOINT sets host, port and the brain directory. Episode: the name is the brain's URL segment.
  # Consult: the menu the menu container copied onto the volume.
  command = local.consult ? ["--menu", local.menu] : ["--name", var.name]

  # No health check can send the token, and both servers check it before anything else: 401 proves the process is
  # up, parses HTTP and has its token (403 would mean the secret is missing, so it is not healthy). The episode server
  # answers /v1/health without a token (200 either way), so its check reads the brain's status route instead.
  health_path = local.consult ? "/consult/metrics" : "/v1/brains/${var.name}"
}

# As private as the brain directory: neurons.errors tracebacks can hold request data (never tokens).
resource "aws_cloudwatch_log_group" "this" {
  name              = "/${var.name_prefix}/${var.name}"
  retention_in_days = var.log_retention_days

  tags = { brain = var.name }
}

resource "aws_ecs_task_definition" "this" {
  family                   = "${var.name_prefix}-${var.name}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.cpu
  memory                   = var.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  volume {
    name = "brain"

    efs_volume_configuration {
      file_system_id     = var.file_system_id
      transit_encryption = "ENABLED"

      authorization_config {
        access_point_id = var.access_point_id
        iam             = "ENABLED"
      }
    }
  }

  container_definitions = jsonencode(concat([
    {
      name                   = "server"
      image                  = local.console ? var.brain_image : var.image
      essential              = true
      command                = local.command
      user                   = "${var.posix_uid}:${var.posix_uid}"
      readonlyRootFilesystem = true
      portMappings           = [{ containerPort = var.container_port, protocol = "tcp" }]
      mountPoints            = [{ sourceVolume = "brain", containerPath = "/data/brain", readOnly = false }]
      # The tokens come from Secrets Manager only; there is no environment entry.
      secrets   = concat(local.secrets, local.trust_secrets)
      dependsOn = local.consult ? [{ containerName = "menu", condition = "SUCCESS" }] : []
      # The server finishes the requests in flight and flushes the brain on SIGTERM.
      stopTimeout = 30
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.this.name
          awslogs-region        = data.aws_region.current.region
          awslogs-stream-prefix = "server"
          mode                  = "non-blocking"
          max-buffer-size       = "4m"
        }
      }
    },
    ], local.consult ? [
    # Copies the menu from S3 (the task role may read that one object) and exits; the server starts only on success.
    {
      name                   = "menu"
      image                  = var.menu_fetch_image
      essential              = false
      user                   = "${var.posix_uid}:${var.posix_uid}"
      readonlyRootFilesystem = false
      command                = ["s3", "cp", "--only-show-errors", "s3://${var.menu_bucket}/${var.menu_key}", local.menu]
      environment = [
        { name = "AWS_REGION", value = data.aws_region.current.region },
        { name = "HOME", value = "/tmp" },
      ]
      mountPoints = [{ sourceVolume = "brain", containerPath = "/data/brain", readOnly = false }]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.this.name
          awslogs-region        = data.aws_region.current.region
          awslogs-stream-prefix = "menu"
        }
      }
    },
    ] : [], local.console ? [
    # The Brain Console, on 127.0.0.1:5173 only. Its root filesystem stays writable: ECS Exec's agent writes there.
    {
      name                   = "console"
      image                  = var.image
      essential              = true
      user                   = "${var.posix_uid}:${var.posix_uid}"
      readonlyRootFilesystem = false
      environment = [
        { name = "CONSOLE_BRAIN_NAME", value = var.name },
        { name = "CONSOLE_BRAIN_URL", value = "http://127.0.0.1:${var.container_port}" },
      ]
      secrets   = local.console_secrets
      dependsOn = [{ containerName = "server", condition = "START" }]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.this.name
          awslogs-region        = data.aws_region.current.region
          awslogs-stream-prefix = "console"
        }
      }
    },
  ] : []))

  tags = { brain = var.name }
}

resource "aws_lb_target_group" "this" {
  count = local.public ? 1 : 0

  name                 = "${var.name_prefix}-${var.name}"
  port                 = var.container_port
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = var.vpc_id
  deregistration_delay = 30

  # See local.health_path: 401 means up and holding its token.
  health_check {
    path                = local.health_path
    matcher             = "401"
    protocol            = "HTTP"
    port                = "traffic-port"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = { brain = var.name }
}

resource "aws_lb_listener_rule" "this" {
  count = local.public ? 1 : 0

  listener_arn = var.listener_arn
  priority     = var.listener_priority

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.this[0].arn
  }

  # With a domain the host picks the brain; behind CloudFront the header its distribution adds does.
  dynamic "condition" {
    for_each = local.tls ? [1] : []
    content {
      host_header {
        values = [local.host]
      }
    }
  }

  dynamic "condition" {
    for_each = local.tls ? [] : [1]
    content {
      http_header {
        http_header_name = "X-Neurons-Brain"
        values           = [var.name]
      }
    }
  }

  # A consult brain exposes the consult edge only; its other routes (the floor waiter, /admin, /staff) answer the
  # listener's 404.
  dynamic "condition" {
    for_each = local.consult ? [1] : []
    content {
      path_pattern {
        values = ["/consult", "/consult/*"]
      }
    }
  }

  tags = { brain = var.name }
}

resource "aws_ecs_service" "this" {
  name             = var.name
  cluster          = var.cluster_arn
  task_definition  = aws_ecs_task_definition.this.arn
  launch_type      = "FARGATE"
  platform_version = "LATEST"
  desired_count    = var.run ? 1 : 0

  # One writer per brain: stop the old task before the new one starts (a deploy costs about 1-3 minutes of 503),
  # never run two, and never let ECS move the task to rebalance zones (that starts a second one first).
  deployment_minimum_healthy_percent = 0
  deployment_maximum_percent         = 100
  availability_zone_rebalancing      = "DISABLED"

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  health_check_grace_period_seconds = local.public ? 60 : null
  enable_execute_command            = local.console
  propagate_tags                    = "SERVICE"

  # A new token version (token_generation bumped) or a new menu restarts the task so it reads the new value.
  force_new_deployment = true
  triggers = {
    tokens = sha256(join(",", concat([aws_secretsmanager_secret_version.brain.version_id], aws_secretsmanager_secret_version.admin[*].version_id,
    [for name in sort(keys(aws_secretsmanager_secret_version.trust)) : aws_secretsmanager_secret_version.trust[name].version_id])))
    menu = coalesce(var.menu_version, "none")
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [var.security_group_id]
    assign_public_ip = var.assign_public_ip
  }

  dynamic "load_balancer" {
    for_each = local.public ? [1] : []
    content {
      target_group_arn = aws_lb_target_group.this[0].arn
      container_name   = "server"
      container_port   = var.container_port
    }
  }

  tags = { brain = var.name }

  depends_on = [aws_lb_listener_rule.this, aws_iam_role_policy.execution, aws_iam_role_policy.task]
}

resource "aws_route53_record" "this" {
  count = local.tls && local.public ? 1 : 0

  zone_id = var.hosted_zone_id
  name    = local.host
  type    = "A"

  alias {
    name                   = var.alb_dns_name
    zone_id                = var.alb_zone_id
    evaluate_target_health = true
  }
}

# Without a domain: https://<id>.cloudfront.net, through the shared VPC origin. Nothing is cached (see the edge
# module's cache policy); the X-Neurons-Brain header, set here and never taken from the viewer, routes to this brain.
resource "aws_cloudfront_distribution" "this" {
  count = !local.tls && local.public ? 1 : 0

  enabled         = true
  comment         = "${var.name_prefix} ${var.name} brain"
  price_class     = "PriceClass_100"
  http_version    = "http2"
  is_ipv6_enabled = true

  origin {
    origin_id   = "alb"
    domain_name = var.alb_dns_name

    vpc_origin_config {
      vpc_origin_id            = var.vpc_origin_id
      origin_read_timeout      = 30
      origin_keepalive_timeout = 5
    }

    custom_header {
      name  = "X-Neurons-Brain"
      value = var.name
    }
  }

  default_cache_behavior {
    target_origin_id       = "alb"
    viewer_protocol_policy = "https-only"
    allowed_methods        = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = var.cache_policy_id
    # Managed AllViewerExceptHostHeader: everything the viewer sent (but Host) reaches the server.
    origin_request_policy_id = "b689b0a8-53d0-40ab-baf2-68738e2966ac"
    compress                 = false
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }

  tags = { brain = var.name }
}

# The target group and listener rule became optional (a console brain has neither): keep an existing brain's.
moved {
  from = aws_lb_target_group.this
  to   = aws_lb_target_group.this[0]
}

moved {
  from = aws_lb_listener_rule.this
  to   = aws_lb_listener_rule.this[0]
}
