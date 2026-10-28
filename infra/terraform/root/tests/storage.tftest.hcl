# The storage module on its own, with a mocked AWS provider (no credentials, no AWS calls).

mock_provider "aws" {
  source = "./tests/mocks"
}

variables {
  name_prefix           = "neurons-prod"
  brain_names           = ["tutor", "cafe"]
  subnet_ids            = ["subnet-aaaa", "subnet-bbbb"]
  efs_security_group_id = "sg-efs"
  posix_uid             = 10001
  posix_gid             = 10001
  enable_backup         = true
  backup_retention_days = 35
}

run "encrypted_file_system_with_one_access_point_per_brain" {
  command = apply

  module {
    source = "../modules/storage"
  }

  assert {
    condition     = aws_efs_file_system.this.encrypted == true && aws_efs_file_system.this.kms_key_id == aws_kms_key.efs.arn
    error_message = "The file system is encrypted with its own KMS key."
  }

  assert {
    condition     = aws_efs_file_system.this.throughput_mode == "elastic"
    error_message = "The file system uses elastic throughput."
  }

  assert {
    condition     = length(aws_efs_mount_target.this) == 2
    error_message = "One mount target per task subnet."
  }

  assert {
    condition     = toset(keys(aws_efs_access_point.brain)) == toset(["tutor", "cafe"])
    error_message = "One access point per brain."
  }

  assert {
    condition = alltrue([for name, ap in aws_efs_access_point.brain : (
      ap.root_directory[0].path == "/brains/${name}" &&
      ap.root_directory[0].creation_info[0].owner_uid == 10001 &&
      ap.root_directory[0].creation_info[0].permissions == "0750" &&
      ap.posix_user[0].uid == 10001 && ap.posix_user[0].gid == 10001
    )])
    error_message = "Each access point is rooted at /brains/<name>, owned by and acting as 10001:10001."
  }

  assert {
    condition     = aws_efs_backup_policy.this.backup_policy[0].status == "DISABLED"
    error_message = "EFS automatic backups are off: AWS Backup is the one backup path."
  }

  assert {
    condition     = length(aws_backup_plan.this) == 1 && one([for r in aws_backup_plan.this[0].rule : r.lifecycle[0].delete_after]) == 35
    error_message = "The daily backup is kept backup_retention_days (35) days."
  }

  assert {
    condition     = aws_backup_selection.this[0].resources == toset([aws_efs_file_system.this.arn])
    error_message = "The backup selection covers the brains' file system."
  }

  assert {
    condition     = jsondecode(aws_efs_file_system_policy.this.policy).Statement[0].Condition.Bool["aws:SecureTransport"] == "false"
    error_message = "The file system policy denies connections without TLS."
  }
}

run "no_backup_resources_when_backup_is_off" {
  command = apply

  module {
    source = "../modules/storage"
  }

  variables {
    enable_backup = false
  }

  assert {
    condition     = length(aws_backup_vault.this) == 0 && length(aws_backup_plan.this) == 0 && length(aws_backup_selection.this) == 0 && length(aws_iam_role.backup) == 0
    error_message = "enable_backup = false creates no AWS Backup resources."
  }

  assert {
    condition     = output.backup_vault_name == null
    error_message = "backup_vault_name is null without backups."
  }
}
