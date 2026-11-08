variable "name_prefix" {
  description = "Prefix of every resource name (<project>-<environment>)."
  type        = string
}

variable "domain_name" {
  description = "Parent domain of the brains; the certificate covers *.<domain_name>. Null: no certificate, the brains are served through CloudFront (internal must be true)."
  type        = string
  default     = null
}

variable "hosted_zone_id" {
  description = "Route 53 hosted zone for the certificate validation records (null without a domain)."
  type        = string
  default     = null
}

variable "subnet_ids" {
  description = "Subnets of the load balancer (two availability zones)."
  type        = list(string)
}

variable "security_group_id" {
  description = "Security group of the load balancer."
  type        = string
}

variable "internal" {
  description = "Make the load balancer internal."
  type        = bool
  default     = false
}

variable "enable_waf" {
  description = "Attach a WAF web ACL (rate limit and AWS common rule set)."
  type        = bool
  default     = true
}

variable "waf_rate_limit" {
  description = "Requests per 5 minutes per client IP before WAF blocks it."
  type        = number
  default     = 1000
}

variable "enable_access_logs" {
  description = "Write ALB access logs to a new S3 bucket."
  type        = bool
  default     = false
}

variable "access_logs_retention_days" {
  description = "Days ALB access logs are kept."
  type        = number
  default     = 90
}
