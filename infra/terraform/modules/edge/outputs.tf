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

output "listener_arn" {
  description = "ARN of the listener the brains attach their rules to: HTTPS with a domain, HTTP behind CloudFront."
  value       = local.tls ? aws_lb_listener.https[0].arn : aws_lb_listener.http.arn
}

output "certificate_arn" {
  description = "ARN of the validated wildcard certificate (null without a domain)."
  value       = one(aws_acm_certificate_validation.this[*].certificate_arn)
}

output "vpc_origin_id" {
  description = "ID of the CloudFront VPC origin of the ALB (null with a domain)."
  value       = one(aws_cloudfront_vpc_origin.this[*].id)
}

output "cache_policy_id" {
  description = "ID of the CloudFront cache policy the brains' distributions use (null with a domain)."
  value       = one(aws_cloudfront_cache_policy.this[*].id)
}

output "web_acl_arn" {
  description = "ARN of the WAF web ACL (null when enable_waf is false)."
  value       = one(aws_wafv2_web_acl.this[*].arn)
}

output "access_logs_bucket" {
  description = "Name of the ALB access-log bucket (null when enable_access_logs is false)."
  value       = one(aws_s3_bucket.access_logs[*].id)
}
