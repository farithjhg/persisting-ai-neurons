# The network module on its own, with a mocked AWS provider (no credentials, no AWS calls).

mock_provider "aws" {
  source = "./tests/mocks"
}

override_data {
  target = data.aws_availability_zones.available
  values = { names = ["us-east-1a", "us-east-1b", "us-east-1c"] }
}

variables {
  name_prefix           = "neurons-prod"
  vpc_cidr              = "10.40.0.0/16"
  container_port        = 8000
  allowed_ingress_cidrs = ["0.0.0.0/0"]
}

run "default_has_no_nat_and_public_tasks" {
  command = apply

  module {
    source = "../modules/network"
  }

  variables {
    use_nat_gateway = false
  }

  assert {
    condition     = length(aws_nat_gateway.this) == 0 && length(aws_subnet.private) == 0
    error_message = "Without use_nat_gateway there is no NAT gateway and no private subnet."
  }

  assert {
    condition     = output.assign_public_ip == true
    error_message = "Without a NAT gateway the tasks need a public IP."
  }

  assert {
    condition     = tolist(output.task_subnet_ids) == tolist(aws_subnet.public[*].id) && length(output.task_subnet_ids) == 2
    error_message = "Without a NAT gateway the tasks run in the two public subnets."
  }

  assert {
    condition     = toset([for s in aws_subnet.public : s.availability_zone]) == toset(["us-east-1a", "us-east-1b"])
    error_message = "The public subnets span the first two availability zones."
  }

  assert {
    condition     = alltrue([for s in aws_subnet.public : s.map_public_ip_on_launch == false])
    error_message = "Public subnets never hand out public IPs on their own."
  }
}

run "nat_puts_tasks_in_private_subnets" {
  command = apply

  module {
    source = "../modules/network"
  }

  variables {
    use_nat_gateway = true
  }

  assert {
    condition     = length(aws_nat_gateway.this) == 1 && output.nat_gateway_count == 1
    error_message = "use_nat_gateway creates exactly one NAT gateway."
  }

  assert {
    condition     = tolist(output.task_subnet_ids) == tolist(aws_subnet.private[*].id) && length(output.task_subnet_ids) == 2
    error_message = "With a NAT gateway the tasks run in the two private subnets."
  }

  assert {
    condition     = output.assign_public_ip == false
    error_message = "Tasks behind the NAT gateway get no public IP."
  }

  assert {
    condition     = tolist(output.alb_subnet_ids) == tolist(aws_subnet.public[*].id)
    error_message = "An internet-facing ALB stays in the public subnets."
  }
}

run "internal_alb_uses_private_subnets" {
  command = apply

  module {
    source = "../modules/network"
  }

  variables {
    use_nat_gateway = true
    internal_alb    = true
  }

  assert {
    condition     = tolist(output.alb_subnet_ids) == tolist(aws_subnet.private[*].id)
    error_message = "An internal ALB lives in the private subnets."
  }
}

run "security_groups_chain_alb_tasks_efs" {
  command = apply

  module {
    source = "../modules/network"
  }

  variables {
    use_nat_gateway       = false
    allowed_ingress_cidrs = ["203.0.113.0/24", "198.51.100.7/32"]
  }

  assert {
    condition     = aws_vpc_security_group_ingress_rule.tasks_from_alb.referenced_security_group_id == aws_security_group.alb.id && aws_vpc_security_group_ingress_rule.tasks_from_alb.cidr_ipv4 == null
    error_message = "The tasks admit the server port from the ALB security group only."
  }

  assert {
    condition     = aws_vpc_security_group_ingress_rule.tasks_from_alb.from_port == 8000 && aws_vpc_security_group_ingress_rule.tasks_from_alb.to_port == 8000
    error_message = "The tasks admit only the server port."
  }

  assert {
    condition     = aws_vpc_security_group_ingress_rule.efs_from_tasks.referenced_security_group_id == aws_security_group.tasks.id && aws_vpc_security_group_ingress_rule.efs_from_tasks.from_port == 2049
    error_message = "EFS admits NFS from the tasks only."
  }

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.alb) == 4 && toset([for r in aws_vpc_security_group_ingress_rule.alb : r.cidr_ipv4]) == toset(["203.0.113.0/24", "198.51.100.7/32"])
    error_message = "The ALB admits 80 and 443 from each allowed CIDR and nothing else."
  }
}

run "internal_alb_without_nat_gets_private_subnets_with_no_route_out" {
  command = apply

  module {
    source = "../modules/network"
  }

  variables {
    use_nat_gateway = false
    internal_alb    = true
  }

  assert {
    condition     = length(aws_subnet.private) == 2 && output.alb_subnet_ids == aws_subnet.private[*].id
    error_message = "An internal ALB lives in two private subnets."
  }

  assert {
    condition     = length(aws_nat_gateway.this) == 0 && length(aws_route_table_association.private) == 0
    error_message = "Without a NAT gateway the private subnets have no route out (the ALB needs none)."
  }

  assert {
    condition     = output.task_subnet_ids == aws_subnet.public[*].id && output.assign_public_ip
    error_message = "The tasks stay in the public subnets with a public IP (no NAT cost)."
  }
}

run "cloudfront_origin_admits_only_cloudfront" {
  command = apply

  module {
    source = "../modules/network"
  }

  variables {
    use_nat_gateway   = false
    internal_alb      = true
    cloudfront_origin = true
  }

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.alb) == 0
    error_message = "No CIDR reaches the ALB directly."
  }

  assert {
    condition = (
      aws_vpc_security_group_ingress_rule.alb_from_cloudfront[0].prefix_list_id == "pl-3b927c52" &&
      aws_vpc_security_group_ingress_rule.alb_from_cloudfront[0].from_port == 80 &&
      aws_vpc_security_group_ingress_rule.alb_from_cloudfront[0].to_port == 80
    )
    error_message = "Only CloudFront's origin-facing prefix list reaches the ALB, on 80."
  }
}
