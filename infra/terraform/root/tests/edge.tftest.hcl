# The edge module on its own, with a mocked AWS provider (no credentials, no AWS calls).

mock_provider "aws" {
  source = "./tests/mocks"
}

variables {
  name_prefix       = "neurons-prod"
  domain_name       = "brains.example.com"
  hosted_zone_id    = "Z0123456789ABCDEFGHIJ"
  subnet_ids        = ["subnet-aaaa", "subnet-bbbb"]
  security_group_id = "sg-alb"
}

run "https_listener_and_redirect" {
  command = apply

  module {
    source = "../modules/edge"
  }

  assert {
    condition     = aws_acm_certificate.this.domain_name == "*.brains.example.com" && aws_acm_certificate.this.validation_method == "DNS"
    error_message = "One DNS-validated wildcard certificate covers every brain."
  }

  assert {
    condition     = aws_lb_listener.https.ssl_policy == "ELBSecurityPolicy-TLS13-1-2-2021-06" && aws_lb_listener.https.port == 443
    error_message = "The HTTPS listener uses the TLS 1.3/1.2 policy."
  }

  assert {
    condition = (
      aws_lb_listener.http.default_action[0].type == "redirect" &&
      aws_lb_listener.http.default_action[0].redirect[0].protocol == "HTTPS" &&
      aws_lb_listener.http.default_action[0].redirect[0].port == "443" &&
      aws_lb_listener.http.default_action[0].redirect[0].status_code == "HTTP_301"
    )
    error_message = "HTTP redirects to HTTPS with a 301."
  }

  assert {
    condition     = aws_lb_listener.https.default_action[0].fixed_response[0].status_code == "404" && jsondecode(aws_lb_listener.https.default_action[0].fixed_response[0].message_body).code == "not_found"
    error_message = "A host with no brain gets a 404 in the server's error shape."
  }

  assert {
    condition     = aws_lb.this.drop_invalid_header_fields == true && aws_lb.this.internal == false
    error_message = "The ALB is internet-facing by default and drops invalid headers."
  }

  assert {
    condition     = length(aws_wafv2_web_acl.this) == 1 && length(aws_wafv2_web_acl_association.this) == 1
    error_message = "WAF is on by default."
  }

  assert {
    condition     = one([for r in aws_wafv2_web_acl.this[0].rule : r.statement[0].rate_based_statement[0].limit if r.name == "rate-limit-per-ip"]) == 1000
    error_message = "The rate rule limits each IP to waf_rate_limit (1000) requests per 5 minutes."
  }

  assert {
    condition = one([for r in aws_wafv2_web_acl.this[0].rule : (
      r.statement[0].managed_rule_group_statement[0].rule_action_override[0].name == "SizeRestrictions_BODY" &&
      length(r.statement[0].managed_rule_group_statement[0].rule_action_override[0].action_to_use[0].count) == 1
    ) if r.name == "aws-common-rule-set"]) == true
    error_message = "The common rule set only counts SizeRestrictions_BODY (the server takes 64 KB bodies)."
  }

  assert {
    condition     = length(aws_s3_bucket.access_logs) == 0
    error_message = "No access-log bucket by default."
  }
}

run "waf_off" {
  command = apply

  module {
    source = "../modules/edge"
  }

  variables {
    enable_waf = false
  }

  assert {
    condition     = length(aws_wafv2_web_acl.this) == 0 && output.web_acl_arn == null
    error_message = "enable_waf = false creates no web ACL."
  }
}

run "access_logs_on" {
  command = apply

  module {
    source = "../modules/edge"
  }

  variables {
    enable_access_logs = true
  }

  assert {
    condition     = length(aws_s3_bucket.access_logs) == 1 && one(aws_s3_bucket_server_side_encryption_configuration.access_logs[0].rule).apply_server_side_encryption_by_default[0].sse_algorithm == "AES256"
    error_message = "Access logs go to an SSE-S3 encrypted bucket."
  }

  assert {
    condition     = aws_s3_bucket_public_access_block.access_logs[0].block_public_policy == true && aws_s3_bucket_public_access_block.access_logs[0].restrict_public_buckets == true
    error_message = "The access-log bucket blocks public access."
  }
}
