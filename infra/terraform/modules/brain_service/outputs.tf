output "url" {
  description = "Base URL of the brain (its API is under /v1/brains/<name>)."
  value       = !local.public ? null : local.tls ? "https://${local.host}" : "https://${aws_cloudfront_distribution.this[0].domain_name}"
}

output "brain_token_secret_arn" {
  description = "ARN of the Secrets Manager secret holding the token consumers get: the brain token, or a consult brain's consult token."
  value       = aws_secretsmanager_secret.brain.arn
}

output "admin_token_secret_arn" {
  description = "ARN of the Secrets Manager secret holding the admin token (null for a consult brain)."
  value       = one(aws_secretsmanager_secret.admin[*].arn)
}

output "service_name" {
  description = "Name of the brain's ECS service."
  value       = aws_ecs_service.this.name
}

output "log_group_name" {
  description = "Name of the brain's CloudWatch log group."
  value       = aws_cloudwatch_log_group.this.name
}

output "target_group_arn" {
  description = "ARN of the brain's target group."
  value       = one(aws_lb_target_group.this[*].arn)
}

output "trust_secret_arns" {
  description = "Secrets Manager ARNs of the trust credentials (connector, verifier, report), empty without them."
  value       = { for name, secret in aws_secretsmanager_secret.trust : name => secret.arn }
}
