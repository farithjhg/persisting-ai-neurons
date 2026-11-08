output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.this.id
}

output "public_subnet_ids" {
  description = "IDs of the two public subnets."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "IDs of the two private subnets (empty unless use_nat_gateway or internal_alb)."
  value       = aws_subnet.private[*].id
}

output "task_subnet_ids" {
  description = "Subnets of the tasks and the EFS mount targets: private behind the NAT gateway, else public."
  value       = var.use_nat_gateway ? aws_subnet.private[*].id : aws_subnet.public[*].id
}

output "alb_subnet_ids" {
  description = "Subnets of the load balancer: private when it is internal, else public."
  value       = var.internal_alb ? aws_subnet.private[*].id : aws_subnet.public[*].id
}

output "assign_public_ip" {
  description = "Whether tasks need a public IP to reach AWS APIs (true without a NAT gateway)."
  value       = !var.use_nat_gateway
}

output "nat_gateway_count" {
  description = "Number of NAT gateways (0 or 1)."
  value       = length(aws_nat_gateway.this)
}

output "alb_security_group_id" {
  description = "Security group of the load balancer."
  value       = aws_security_group.alb.id
}

output "tasks_security_group_id" {
  description = "Security group of the brain server tasks."
  value       = aws_security_group.tasks.id
}

output "efs_security_group_id" {
  description = "Security group of the EFS mount targets."
  value       = aws_security_group.efs.id
}
