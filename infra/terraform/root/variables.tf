variable "aws_region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]$", var.aws_region))
    error_message = "aws_region must be an AWS region name such as us-east-1."
  }
}

variable "aws_profile" {
  description = "AWS CLI profile to use, typically an IAM Identity Center (SSO) profile from `aws configure sso`. Null uses the standard credential chain (AWS_PROFILE, then the default profile), which is what CI with OIDC needs."
  type        = string
  default     = null
}

variable "allowed_account_ids" {
  description = "Account ids Terraform may act on. An SSO session for the wrong account then fails before any change. Null allows any account."
  type        = list(string)
  default     = null

  validation {
    condition     = var.allowed_account_ids == null || alltrue([for id in coalesce(var.allowed_account_ids, []) : can(regex("^[0-9]{12}$", id))])
    error_message = "allowed_account_ids must be 12-digit AWS account ids."
  }
}

variable "project" {
  description = "Project name, the first part of every resource name and the project tag."
  type        = string
  default     = "neurons"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,19}$", var.project))
    error_message = "project must be 2-20 lowercase letters, digits or '-', starting with a letter."
  }
}

variable "environment" {
  description = "Environment name (prod, staging, ...), the second part of every resource name and the environment tag."
  type        = string
  default     = "prod"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,9}$", var.environment))
    error_message = "environment must be 2-10 lowercase letters or digits, starting with a letter."
  }
}

variable "domain_name" {
  description = <<-EOT
    Parent domain of the brains: brain <name> is served at https://<name>.<domain_name>. Must be the hosted zone's
    domain or a subdomain of it. Null (no domain): the load balancer is internal and each brain gets its own CloudFront
    distribution, https://<id>.cloudfront.net, which reaches it privately through a CloudFront VPC origin.
  EOT
  type        = string
  default     = null

  validation {
    condition     = var.domain_name == null || can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$", var.domain_name))
    error_message = "domain_name must be a lowercase DNS name such as brains.example.com (no trailing dot)."
  }
}

variable "hosted_zone_id" {
  description = "ID of the Route 53 public hosted zone that holds domain_name (the brain records and the certificate validation records go there). Null without a domain."
  type        = string
  default     = null

  validation {
    condition     = (var.hosted_zone_id == null) == (var.domain_name == null)
    error_message = "Set domain_name and hosted_zone_id together, or neither (CloudFront without a domain)."
  }

  validation {
    condition     = var.hosted_zone_id == null || can(regex("^Z[A-Z0-9]+$", var.hosted_zone_id))
    error_message = "hosted_zone_id must be a Route 53 zone id such as Z0123456789ABCDEFGHIJ."
  }
}

variable "brains" {
  description = <<-EOT
    The brains to serve, one ECS service, one EFS access point, one pair of tokens and one host name each, keyed by the
    brain's name (a DNS label: lowercase letters, digits, '-'). priority is the brain's ALB listener rule priority:
    unique and never changed once set. cpu/memory are a Fargate size. Bump token_generation or admin_token_generation
    to rotate that token. Episode and console brains also get the trust layer's connector token, verifier token and
    report key (trust_credentials, rotated together with trust_token_generation). kind "consult" serves the waiter consult edge (/consult) from the consult image instead of
    the episode API, with one consult token; menu is then the path of its menu JSON on this machine (relative to
    infra/terraform/root), uploaded to a private S3 bucket and copied onto the brain's volume at start, never put in
    an image. kind "console" runs the Brain Console (Dockerfile.console) next to its own episode server, privately:
    no public URL (its priority is unused), reached through an SSM tunnel (deploy/open-console.ps1).
  EOT
  type = map(object({
    priority               = number
    kind                   = optional(string, "episode")
    trust_credentials      = optional(bool, true)
    trust_token_generation = optional(number, 1)
    menu                   = optional(string)
    cpu                    = optional(number, 256)
    memory                 = optional(number, 512)
    token_generation       = optional(number, 1)
    admin_token_generation = optional(number, 1)
  }))

  validation {
    condition     = length(var.brains) >= 1
    error_message = "brains must name at least one brain."
  }

  validation {
    condition     = alltrue([for name in keys(var.brains) : can(regex("^[a-z0-9]([a-z0-9-]{0,18}[a-z0-9])?$", name))])
    error_message = "Each brain name must be 1-20 lowercase letters, digits or '-', not starting or ending with '-'."
  }

  validation {
    condition     = alltrue([for name in keys(var.brains) : length("${var.project}-${var.environment}-${name}") <= 32])
    error_message = "Each <project>-<environment>-<brain> must fit in 32 characters (the ALB target group name limit): shorten the brain name, project or environment."
  }

  validation {
    condition     = length(distinct([for b in values(var.brains) : b.priority])) == length(var.brains)
    error_message = "Each brain needs its own listener rule priority."
  }

  validation {
    condition     = alltrue([for b in values(var.brains) : b.priority >= 1 && b.priority <= 50000 && floor(b.priority) == b.priority])
    error_message = "Listener rule priorities must be whole numbers from 1 to 50000."
  }

  validation {
    condition = alltrue([for b in values(var.brains) : (
      (b.cpu == 256 && contains([512, 1024, 2048], b.memory)) ||
      (b.cpu == 512 && b.memory >= 1024 && b.memory <= 4096 && b.memory % 1024 == 0) ||
      (b.cpu == 1024 && b.memory >= 2048 && b.memory <= 8192 && b.memory % 1024 == 0) ||
      (b.cpu == 2048 && b.memory >= 4096 && b.memory <= 16384 && b.memory % 1024 == 0) ||
      (b.cpu == 4096 && b.memory >= 8192 && b.memory <= 30720 && b.memory % 1024 == 0)
    )])
    error_message = "Each brain's cpu/memory must be a Fargate size: 256 with 512/1024/2048; 512 with 1024-4096; 1024 with 2048-8192; 2048 with 4096-16384; 4096 with 8192-30720 (memory in 1024 steps above 512)."
  }

  validation {
    condition     = alltrue([for b in values(var.brains) : contains(["episode", "consult", "console"], b.kind)])
    error_message = "Each brain's kind must be episode, consult or console."
  }

  validation {
    condition     = alltrue([for b in values(var.brains) : (b.kind == "consult") == (b.menu != null)])
    error_message = "A consult brain needs a menu, and only a consult brain takes one."
  }

  validation {
    condition     = alltrue([for b in values(var.brains) : b.menu == null || try(endswith(b.menu, ".json") && fileexists(b.menu), false)])
    error_message = "Each menu must be an existing .json file (path relative to infra/terraform/root)."
  }

  validation {
    condition     = alltrue([for b in values(var.brains) : b.token_generation >= 1 && b.admin_token_generation >= 1 && b.trust_token_generation >= 1])
    error_message = "token_generation and admin_token_generation must be 1 or more."
  }
}

variable "image_tag" {
  description = "Tag of the server image in the ECR repository. Null (the first apply, before an image is pushed) creates every service with 0 tasks."
  type        = string
  default     = null

  validation {
    condition     = var.image_tag == null || can(regex("^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$", var.image_tag))
    error_message = "image_tag must be a valid image tag (letters, digits, '_', '.', '-'; at most 128 characters)."
  }

  validation {
    condition     = var.image_tag != "latest"
    error_message = "image_tag must not be 'latest': the repository is immutable, use a version such as 0.3.0."
  }
}

variable "consult_image_tag" {
  description = "Tag of the consult image (Dockerfile.consult) in the consult ECR repository. Null creates every consult brain's service with 0 tasks."
  type        = string
  default     = null

  validation {
    condition     = var.consult_image_tag == null || can(regex("^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$", var.consult_image_tag))
    error_message = "consult_image_tag must be a valid image tag (letters, digits, '_', '.', '-'; at most 128 characters)."
  }

  validation {
    condition     = var.consult_image_tag != "latest"
    error_message = "consult_image_tag must not be 'latest': the repository is immutable, use a version such as 0.3.0-r1."
  }
}

variable "console_image_tag" {
  description = "Tag of the console image (Dockerfile.console) in the console ECR repository. A console brain runs once both this and image_tag are set."
  type        = string
  default     = null

  validation {
    condition     = var.console_image_tag == null || can(regex("^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$", var.console_image_tag))
    error_message = "console_image_tag must be a valid image tag (letters, digits, '_', '.', '-'; at most 128 characters)."
  }

  validation {
    condition     = var.console_image_tag != "latest"
    error_message = "console_image_tag must not be 'latest': the repository is immutable, use a version such as 0.1.0."
  }
}

variable "vpc_cidr" {
  description = "CIDR block of the VPC; each subnet takes 8 more bits (a /16 gives /24 subnets)."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0)) && try(tonumber(split("/", var.vpc_cidr)[1]) <= 19, false)
    error_message = "vpc_cidr must be an IPv4 CIDR block of /19 or larger (an ALB subnet needs at least a /27)."
  }
}

variable "use_nat_gateway" {
  description = "Run the tasks in private subnets behind one NAT gateway (about $33/month more) instead of public subnets with a public IP and a security group that admits only the ALB."
  type        = bool
  default     = false
}

variable "internal_alb" {
  description = "Make the load balancer internal (reachable only from the VPC and networks connected to it), in private subnets. Always true without a domain (CloudFront reaches it)."
  type        = bool
  default     = false
}

variable "allowed_ingress_cidrs" {
  description = "IPv4 CIDR blocks allowed to reach the load balancer on 80/443. Narrow it to the consumers' egress addresses to allow-list them."
  type        = list(string)
  default     = ["0.0.0.0/0"]

  validation {
    condition     = length(var.allowed_ingress_cidrs) >= 1 && alltrue([for c in var.allowed_ingress_cidrs : can(cidrhost(c, 0))])
    error_message = "allowed_ingress_cidrs must hold at least one valid IPv4 CIDR block."
  }

  validation {
    condition     = var.domain_name != null || (length(var.allowed_ingress_cidrs) == 1 && var.allowed_ingress_cidrs[0] == "0.0.0.0/0")
    error_message = "allowed_ingress_cidrs can't be narrowed without a domain: only CloudFront reaches the load balancer then."
  }
}

variable "enable_waf" {
  description = "Attach an AWS WAF web ACL to the load balancer (per-IP rate limit and the AWS common rule set)."
  type        = bool
  default     = true
}

variable "waf_rate_limit" {
  description = "Requests per 5 minutes one client IP may send before WAF blocks it (enable_waf = true)."
  type        = number
  default     = 1000

  validation {
    condition     = var.waf_rate_limit >= 100 && var.waf_rate_limit <= 2000000000
    error_message = "waf_rate_limit must be between 100 and 2000000000."
  }
}

variable "enable_alb_access_logs" {
  description = "Write ALB access logs to an S3 bucket. They hold paths and query strings (episode filters), never headers or tokens."
  type        = bool
  default     = false
}

variable "alb_access_logs_retention_days" {
  description = "Days ALB access logs are kept (enable_alb_access_logs = true)."
  type        = number
  default     = 90

  validation {
    condition     = var.alb_access_logs_retention_days >= 1
    error_message = "alb_access_logs_retention_days must be at least 1."
  }
}

variable "log_retention_days" {
  description = "Days the server's CloudWatch logs are kept."
  type        = number
  default     = 30

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653], var.log_retention_days)
    error_message = "log_retention_days must be a CloudWatch Logs retention value (1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, ...)."
  }
}

variable "enable_container_insights" {
  description = "Turn on CloudWatch Container Insights for the ECS cluster (extra CloudWatch cost)."
  type        = bool
  default     = false
}

variable "enable_backup" {
  description = "Back up the brains' EFS file system daily with AWS Backup."
  type        = bool
  default     = true
}

variable "backup_retention_days" {
  description = "Days a daily backup is kept. A brain's 'forget' reaches its backups only after this many days."
  type        = number
  default     = 35

  validation {
    condition     = var.backup_retention_days >= 1
    error_message = "backup_retention_days must be at least 1."
  }
}

variable "secret_recovery_window_days" {
  description = "Days a deleted token secret can still be recovered (0 deletes it at once)."
  type        = number
  default     = 7

  validation {
    condition     = var.secret_recovery_window_days == 0 || (var.secret_recovery_window_days >= 7 && var.secret_recovery_window_days <= 30)
    error_message = "secret_recovery_window_days must be 0 or from 7 to 30."
  }
}

variable "ecr_keep_images" {
  description = "Number of tagged server images the ECR repository keeps (older ones expire)."
  type        = number
  default     = 20

  validation {
    condition     = var.ecr_keep_images >= 1
    error_message = "ecr_keep_images must be at least 1."
  }
}

variable "force_destroy" {
  description = <<-EOT
    Let `terraform destroy` remove everything at the end of a POC: the ECR repositories with their images, the backup
    vault with its recovery points and the menus bucket with its objects; token secrets are deleted at once and KMS
    keys after 7 days. Leave false for a service whose data must outlive a mistaken destroy.
  EOT
  type        = bool
  default     = false
}

variable "menu_fetch_image" {
  description = "Image of the container that copies a consult brain's menu from S3 before the server starts (it runs `aws s3 cp`)."
  type        = string
  default     = "public.ecr.aws/aws-cli/aws-cli:2.27.50"
}

variable "tags" {
  description = "Extra tags for every resource (project, environment and managed-by are always set)."
  type        = map(string)
  default     = {}
}
