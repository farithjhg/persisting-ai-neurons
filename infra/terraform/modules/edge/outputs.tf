output "alb_arn" {
  description = "ARN of the load balancer."
  value       = aws_lb.this.arn
}

output "alb_dns_name" {
  description = "DNS name of the load balancer."
  value       = aws_lb.this.dns_name
}

output "alb_zone_id" {
  description = "Route 53 zone ID of the load balancer (for alias records)."
  value       = aws_lb.this.zone_id
}

output "https_listener_arn" {
  description = "ARN of the HTTPS listener the brains attach their host rules to."
  value       = aws_lb_listener.https.arn
}

output "certificate_arn" {
  description = "ARN of the validated wildcard certificate."
  value       = aws_acm_certificate_validation.this.certificate_arn
}

output "web_acl_arn" {
  description = "ARN of the WAF web ACL (null when enable_waf is false)."
  value       = one(aws_wafv2_web_acl.this[*].arn)
}

output "access_logs_bucket" {
  description = "Name of the ALB access-log bucket (null when enable_access_logs is false)."
  value       = one(aws_s3_bucket.access_logs[*].id)
}
