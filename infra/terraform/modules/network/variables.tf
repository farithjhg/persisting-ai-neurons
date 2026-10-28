variable "name_prefix" {
  description = "Prefix of every resource name (<project>-<environment>)."
  type        = string
}

variable "vpc_cidr" {
  description = "CIDR block of the VPC; each subnet takes 8 more bits."
  type        = string
}

variable "use_nat_gateway" {
  description = "Create private subnets and one NAT gateway, and run the tasks there."
  type        = bool
}

variable "internal_alb" {
  description = "Place the load balancer in the private subnets (needs use_nat_gateway)."
  type        = bool
  default     = false
}

variable "container_port" {
  description = "Port the server listens on in the tasks."
  type        = number
}

variable "allowed_ingress_cidrs" {
  description = "IPv4 CIDR blocks allowed to reach the load balancer on 80 and 443."
  type        = list(string)
}
