# ARNs and names only: the token values never appear in an output. Read a token with
# aws secretsmanager get-secret-value --secret-id <arn> --query SecretString --output text

output "brain_urls" {
  description = "Base URL per brain (https://<brain>.<domain_name>, or its CloudFront address without a domain); an episode brain's API is under <url>/v1/brains/<brain>, a consult brain's under <url>/consult."
  value       = { for name, b in module.brain : name => b.url }
}

output "brain_token_secret_arns" {
  description = "Secrets Manager ARN of the token each brain's consumers get: NEURONS_BRAIN_TOKEN, or WAITER_CONSULT_TOKEN for a consult brain."
  value       = { for name, b in module.brain : name => b.brain_token_secret_arn }
}

output "admin_token_secret_arns" {
  description = "Secrets Manager ARN of each brain's admin token (NEURONS_ADMIN_TOKEN), for whoever owns the brain's facts and rules (null for a consult brain)."
  value       = { for name, b in module.brain : name => b.admin_token_secret_arn }
}

output "trust_secret_arns" {
  description = "Secrets Manager ARNs of each brain's trust credentials: connector (NEURONS_CONNECTOR_TOKEN, E2), verifier (NEURONS_VERIFIER_TOKEN, E1/E3) and report (NEURONS_REPORT_KEY, signed reports)."
  value       = { for name, b in module.brain : name => b.trust_secret_arns }
}

output "ecr_repository_url" {
  description = "URL of the server image repository (podman push <url>:<tag>)."
  value       = aws_ecr_repository.server.repository_url
}

output "consult_ecr_repository_url" {
  description = "URL of the consult image repository (podman push <url>:<tag>)."
  value       = aws_ecr_repository.consult.repository_url
}

output "console_ecr_repository_url" {
  description = "URL of the console image repository (podman push <url>:<tag>)."
  value       = aws_ecr_repository.console.repository_url
}

output "console_brains" {
  description = "Console brains (no public URL): open one with deploy/open-console.ps1 -Brain <name>."
  value       = [for name, b in var.brains : name if b.kind == "console"]
}

output "ecs_cluster_name" {
  description = "Name of the ECS cluster."
  value       = aws_ecs_cluster.this.name
}

output "service_names" {
  description = "ECS service name per brain."
  value       = { for name, b in module.brain : name => b.service_name }
}

output "log_group_names" {
  description = "CloudWatch log group per brain."
  value       = { for name, b in module.brain : name => b.log_group_name }
}

output "menus_bucket" {
  description = "S3 bucket of the consult brains' menus (null without a consult brain)."
  value       = one(aws_s3_bucket.menus[*].id)
}

output "alb_dns_name" {
  description = "DNS name of the load balancer (the brain host names are aliases of it; internal without a domain)."
  value       = module.edge.alb_dns_name
}

output "efs_file_system_id" {
  description = "ID of the EFS file system that holds every brain under /brains/<brain>."
  value       = module.storage.file_system_id
}

output "backup_vault_name" {
  description = "AWS Backup vault of the brains (null when enable_backup is false)."
  value       = module.storage.backup_vault_name
}

output "web_acl_arn" {
  description = "ARN of the WAF web ACL (null when enable_waf is false)."
  value       = module.edge.web_acl_arn
}

output "task_subnet_ids" {
  description = "Subnets of the tasks (for a temporary restore instance)."
  value       = module.network.task_subnet_ids
}

output "tasks_security_group_id" {
  description = "Security group of the tasks (for a temporary restore instance)."
  value       = module.network.tasks_security_group_id
}
