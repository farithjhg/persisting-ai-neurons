# Two roles per brain, each scoped to that brain alone. The execution role is what ECS uses to start the task (pull
# the image, read the two token secrets, write the log stream); the task role is what the server process holds, and
# it can only mount the file system through this brain's access point.

data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

locals {
  ecs_tasks_trust = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "ecs-tasks.amazonaws.com" }
        Action    = "sts:AssumeRole"
        Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
      },
    ]
  })
}

resource "aws_iam_role" "execution" {
  name               = "${var.name_prefix}-${var.name}-exec"
  description        = "ECS starts the ${var.name} brain's task with it"
  assume_role_policy = local.ecs_tasks_trust

  tags = { brain = var.name }
}

resource "aws_iam_role_policy" "execution" {
  name = "start-task"
  role = aws_iam_role.execution.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "EcrAuth"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid    = "EcrPull"
        Effect = "Allow"
        Action = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        # A console brain runs two images: the console's and its episode server's.
        Resource = compact([var.ecr_repository_arn, local.console ? var.brain_repository_arn : null])
      },
      {
        Sid      = "Logs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.this.arn}:*"
      },
      {
        Sid      = "Tokens"
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = concat([aws_secretsmanager_secret.brain.arn], aws_secretsmanager_secret.admin[*].arn, [for secret in aws_secretsmanager_secret.trust : secret.arn])
      },
    ]
  })
}

resource "aws_iam_role" "task" {
  name               = "${var.name_prefix}-${var.name}-task"
  description        = "The ${var.name} brain's server process: mounts its own EFS access point, nothing else"
  assume_role_policy = local.ecs_tasks_trust

  tags = { brain = var.name }
}

resource "aws_iam_role_policy" "task" {
  name = "mount-own-brain"
  role = aws_iam_role.task.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      {
        Sid       = "MountOwnAccessPoint"
        Effect    = "Allow"
        Action    = ["elasticfilesystem:ClientMount", "elasticfilesystem:ClientWrite"]
        Resource  = var.file_system_arn
        Condition = { StringEquals = { "elasticfilesystem:AccessPointArn" = var.access_point_arn } }
      },
      ], local.consult ? [
      {
        Sid      = "ReadOwnMenu"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "arn:${data.aws_partition.current.partition}:s3:::${var.menu_bucket}/${var.menu_key}"
      },
      ] : [], local.console ? [
      # ECS Exec: the SSM channels the port-forwarding tunnel to the console runs over.
      {
        Sid      = "EcsExec"
        Effect   = "Allow"
        Action   = ["ssmmessages:CreateControlChannel", "ssmmessages:CreateDataChannel", "ssmmessages:OpenControlChannel", "ssmmessages:OpenDataChannel"]
        Resource = "*"
      },
    ] : [])
  })
}
