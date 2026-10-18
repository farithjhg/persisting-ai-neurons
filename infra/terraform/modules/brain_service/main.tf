# One brain: an ECS service that runs at most one task (the store has no file lock, so a second writer would corrupt
# the brain), its log group, its target group and host rule on the shared HTTPS listener, and its DNS name.

data "aws_region" "current" {}

locals {
  host = "${var.name}.${var.domain_name}"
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

  container_definitions = jsonencode([
    {
      name      = "server"
      image     = var.image
      essential = true
      # The image's ENTRYPOINT sets host, port and --brain /data/brain; the name is the brain's URL segment.
      command                = ["--name", var.name]
      user                   = "${var.posix_uid}:${var.posix_uid}"
      readonlyRootFilesystem = true
      portMappings           = [{ containerPort = var.container_port, protocol = "tcp" }]
      mountPoints            = [{ sourceVolume = "brain", containerPath = "/data/brain", readOnly = false }]
      # The tokens come from Secrets Manager only; there is no environment entry.
      secrets = [
        { name = "NEURONS_BRAIN_TOKEN", valueFrom = aws_secretsmanager_secret.brain.arn },
        { name = "NEURONS_ADMIN_TOKEN", valueFrom = aws_secretsmanager_secret.admin.arn },
      ]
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
  ])

  tags = { brain = var.name }
}

resource "aws_lb_target_group" "this" {
  name                 = "${var.name_prefix}-${var.name}"
  port                 = var.container_port
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = var.vpc_id
  deregistration_delay = 30

  # No health check can send the token, and the token check comes before routing: 401 proves the process is up,
  # parses HTTP and has its brain token (403 would mean the secret is missing, so it is not healthy).
  health_check {
    path                = "/v1/health"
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
  listener_arn = var.https_listener_arn
  priority     = var.listener_priority

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.this.arn
  }

  condition {
    host_header {
      values = [local.host]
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

  health_check_grace_period_seconds = 60
  enable_execute_command            = false
  propagate_tags                    = "SERVICE"

  # A new token version (token_generation bumped) restarts the task so it reads the new value.
  force_new_deployment = true
  triggers = {
    tokens = sha256(join(",", [aws_secretsmanager_secret_version.brain.version_id, aws_secretsmanager_secret_version.admin.version_id]))
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [var.security_group_id]
    assign_public_ip = var.assign_public_ip
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.this.arn
    container_name   = "server"
    container_port   = var.container_port
  }

  tags = { brain = var.name }

  depends_on = [aws_lb_listener_rule.this, aws_iam_role_policy.execution, aws_iam_role_policy.task]
}

resource "aws_route53_record" "this" {
  zone_id = var.hosted_zone_id
  name    = local.host
  type    = "A"

  alias {
    name                   = var.alb_dns_name
    zone_id                = var.alb_zone_id
    evaluate_target_health = true
  }
}
