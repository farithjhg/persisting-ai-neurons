# Daily AWS Backup of the whole file system (every brain), encrypted with the file system's key.

data "aws_partition" "current" {}

resource "aws_backup_vault" "this" {
  count = var.enable_backup ? 1 : 0

  name        = "${var.name_prefix}-brains"
  kms_key_arn = aws_kms_key.efs.arn
  # A destroy otherwise fails while the vault holds recovery points.
  force_destroy = var.force_destroy
}

resource "aws_backup_plan" "this" {
  count = var.enable_backup ? 1 : 0

  name = "${var.name_prefix}-brains-daily"

  rule {
    rule_name         = "daily"
    target_vault_name = aws_backup_vault.this[0].name
    schedule          = "cron(0 5 ? * * *)"

    lifecycle {
      delete_after = var.backup_retention_days
    }
  }
}

resource "aws_iam_role" "backup" {
  count = var.enable_backup ? 1 : 0

  name = "${var.name_prefix}-backup"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "backup.amazonaws.com" }
        Action    = "sts:AssumeRole"
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "backup" {
  for_each = var.enable_backup ? toset(["AWSBackupServiceRolePolicyForBackup", "AWSBackupServiceRolePolicyForRestores"]) : toset([])

  role       = aws_iam_role.backup[0].name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/${each.key}"
}

resource "aws_backup_selection" "this" {
  count = var.enable_backup ? 1 : 0

  name         = "${var.name_prefix}-brains"
  plan_id      = aws_backup_plan.this[0].id
  iam_role_arn = aws_iam_role.backup[0].arn
  resources    = [aws_efs_file_system.this.arn]
}
