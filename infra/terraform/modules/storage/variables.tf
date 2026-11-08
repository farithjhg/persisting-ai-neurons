variable "name_prefix" {
  description = "Prefix of every resource name (<project>-<environment>)."
  type        = string
}

variable "brain_names" {
  description = "Names of the brains; each gets an access point rooted at /brains/<name>."
  type        = set(string)
}

variable "subnet_ids" {
  description = "Subnets that get an EFS mount target (the task subnets)."
  type        = list(string)
}

variable "efs_security_group_id" {
  description = "Security group of the mount targets."
  type        = string
}

variable "posix_uid" {
  description = "uid the server runs as; owner of each brain directory."
  type        = number
}

variable "posix_gid" {
  description = "gid the server runs as; group of each brain directory."
  type        = number
}

variable "enable_backup" {
  description = "Back up the file system daily with AWS Backup."
  type        = bool
}

variable "backup_retention_days" {
  description = "Days a daily backup is kept."
  type        = number
}

variable "force_destroy" {
  description = "Let terraform destroy delete the backup vault with its recovery points, and schedule the KMS key's deletion after 7 days instead of 30."
  type        = bool
  default     = false
}
