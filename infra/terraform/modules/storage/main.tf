# One encrypted EFS file system for every brain, one access point per brain. An access point pins the brain's task to
# /brains/<name> as uid/gid 10001, so a task can neither see another brain's files nor act as root on the volume.

resource "aws_kms_key" "efs" {
  description             = "${var.name_prefix} brain file system and backups"
  enable_key_rotation     = true
  deletion_window_in_days = var.force_destroy ? 7 : 30
}

resource "aws_kms_alias" "efs" {
  name          = "alias/${var.name_prefix}-brains"
  target_key_id = aws_kms_key.efs.key_id
}

resource "aws_efs_file_system" "this" {
  encrypted        = true
  kms_key_id       = aws_kms_key.efs.arn
  performance_mode = "generalPurpose"
  # Elastic throughput: the store fsyncs every write, which would drain bursting credits on a small file system.
  throughput_mode = "elastic"

  tags = { Name = "${var.name_prefix}-brains" }
}

# AWS Backup (backup.tf) is the one backup path; EFS automatic backups would keep a second, untracked copy.
resource "aws_efs_backup_policy" "this" {
  file_system_id = aws_efs_file_system.this.id

  backup_policy {
    status = "DISABLED"
  }
}

resource "aws_efs_mount_target" "this" {
  count = length(var.subnet_ids)

  file_system_id  = aws_efs_file_system.this.id
  subnet_id       = var.subnet_ids[count.index]
  security_groups = [var.efs_security_group_id]
}

# TLS only. Access is otherwise granted by IAM (each task role may mount through its own access point only).
resource "aws_efs_file_system_policy" "this" {
  file_system_id = aws_efs_file_system.this.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = { AWS = "*" }
        Action    = "*"
        Resource  = aws_efs_file_system.this.arn
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })
}

resource "aws_efs_access_point" "brain" {
  for_each = var.brain_names

  file_system_id = aws_efs_file_system.this.id

  posix_user {
    uid = var.posix_uid
    gid = var.posix_gid
  }

  root_directory {
    path = "/brains/${each.key}"

    creation_info {
      owner_uid   = var.posix_uid
      owner_gid   = var.posix_gid
      permissions = "0750"
    }
  }

  tags = { Name = "${var.name_prefix}-${each.key}", brain = each.key }
}
