variable "name" {
  description = "The brain's name: its URL segment (/v1/brains/<name>), host label (<name>.<domain_name>) and access point."
  type        = string
}

variable "kind" {
  description = "What the task serves: episode (neurons.server, the brain and admin tokens, /v1/...), consult (examples.waiter_brain.server, one consult token, only /consult and /consult/* routed) or console (the Brain Console next to its own episode server, private, reached through an SSM tunnel)."
  type        = string
  default     = "episode"

  validation {
    condition     = contains(["episode", "consult", "console"], var.kind)
    error_message = "kind must be episode, consult or console."
  }
}

variable "menu_bucket" {
  description = "consult only: S3 bucket of the brain's menu."
  type        = string
  default     = null
}

variable "menu_key" {
  description = "consult only: S3 key of the brain's menu."
  type        = string
  default     = null
}

variable "menu_version" {
  description = "consult only: a value that changes with the menu (its hash); a change restarts the task."
  type        = string
  default     = null
}

variable "menu_fetch_image" {
  description = "Image of the container that copies a consult brain's menu from S3 (it runs `aws s3 cp`)."
  type        = string
  default     = "public.ecr.aws/aws-cli/aws-cli:2.27.50"
}

variable "name_prefix" {
  description = "Prefix of every resource name (<project>-<environment>)."
  type        = string
}

variable "cpu" {
  description = "Fargate CPU units of the task."
  type        = number
}

variable "memory" {
  description = "Fargate memory (MiB) of the task."
  type        = number
}

variable "image" {
  description = "Server image reference (<repository url>:<tag>)."
  type        = string
}

variable "brain_image" {
  description = "console only: the episode server image (<repository url>:<tag>) that runs next to the console."
  type        = string
  default     = null
}

variable "brain_repository_arn" {
  description = "console only: ARN of the ECR repository of brain_image (the execution role pulls from it too)."
  type        = string
  default     = null
}

variable "run" {
  description = "Run the brain's task (desired count 1); false keeps the service at 0 tasks (no image pushed yet)."
  type        = bool
}

variable "cluster_arn" {
  description = "ARN of the ECS cluster."
  type        = string
}

variable "vpc_id" {
  description = "VPC of the target group."
  type        = string
}

variable "subnet_ids" {
  description = "Subnets of the task."
  type        = list(string)
}

variable "assign_public_ip" {
  description = "Give the task a public IP (public subnets without a NAT gateway)."
  type        = bool
}

variable "security_group_id" {
  description = "Security group of the task."
  type        = string
}

variable "container_port" {
  description = "Port the server listens on."
  type        = number
}

variable "posix_uid" {
  description = "uid and gid the server runs as (the image's USER and the access point's posix_user)."
  type        = number
}

variable "file_system_id" {
  description = "ID of the brains' EFS file system."
  type        = string
}

variable "file_system_arn" {
  description = "ARN of the brains' EFS file system."
  type        = string
}

variable "access_point_id" {
  description = "ID of this brain's EFS access point."
  type        = string
}

variable "access_point_arn" {
  description = "ARN of this brain's EFS access point."
  type        = string
}

variable "listener_arn" {
  description = "ARN of the shared listener: HTTPS with a domain, HTTP behind CloudFront."
  type        = string
}

variable "listener_priority" {
  description = "Priority of this brain's host rule on the HTTPS listener."
  type        = number
}

variable "domain_name" {
  description = "Parent domain; the brain is served at https://<name>.<domain_name>. Null: served by its own CloudFront distribution."
  type        = string
  default     = null
}

variable "hosted_zone_id" {
  description = "Route 53 hosted zone of domain_name (null without a domain)."
  type        = string
  default     = null
}

variable "vpc_origin_id" {
  description = "CloudFront VPC origin of the ALB (without a domain)."
  type        = string
  default     = null
}

variable "cache_policy_id" {
  description = "CloudFront cache policy of the distribution (without a domain)."
  type        = string
  default     = null
}

variable "alb_dns_name" {
  description = "DNS name of the load balancer."
  type        = string
}

variable "alb_zone_id" {
  description = "Route 53 zone ID of the load balancer."
  type        = string
}

variable "ecr_repository_arn" {
  description = "ARN of the ECR repository the task pulls from."
  type        = string
}

variable "log_retention_days" {
  description = "Days the brain's CloudWatch logs are kept."
  type        = number
}

variable "secret_recovery_window_days" {
  description = "Days a deleted token secret can still be recovered."
  type        = number
}

variable "token_generation" {
  description = "Generation of the brain token; changing it creates a new token and redeploys."
  type        = number
  default     = 1
}

variable "admin_token_generation" {
  description = "Generation of the admin token; changing it creates a new token and redeploys."
  type        = number
  default     = 1
}

variable "trust_credentials" {
  description = "Give an episode or console brain the trust layer's connector token, verifier token and report key (ignored for consult)."
  type        = bool
  default     = true
}

variable "trust_token_generation" {
  description = "Generation of the trust credentials; changing it creates new ones and redeploys."
  type        = number
  default     = 1
}
