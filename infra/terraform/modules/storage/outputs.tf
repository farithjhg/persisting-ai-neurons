output "file_system_id" {
  description = "ID of the brains' EFS file system, known only once its mount targets exist (tasks can't mount before)."
  value       = aws_efs_file_system.this.id

  depends_on = [aws_efs_mount_target.this, aws_efs_file_system_policy.this]
}

output "file_system_arn" {
  description = "ARN of the brains' EFS file system."
  value       = aws_efs_file_system.this.arn
}

output "access_point_ids" {
  description = "EFS access point ID per brain."
  value       = { for name, ap in aws_efs_access_point.brain : name => ap.id }
}

output "access_point_arns" {
  description = "EFS access point ARN per brain."
  value       = { for name, ap in aws_efs_access_point.brain : name => ap.arn }
}

output "backup_vault_name" {
  description = "Name of the AWS Backup vault (null when enable_backup is false)."
  value       = one(aws_backup_vault.this[*].name)
}

output "kms_key_arn" {
  description = "ARN of the KMS key that encrypts the file system and its backups."
  value       = aws_kms_key.efs.arn
}
