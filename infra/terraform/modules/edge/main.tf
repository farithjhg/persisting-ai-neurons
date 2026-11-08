# The load balancer every brain shares: TLS with one wildcard certificate (a new brain needs no new certificate),
# HTTP redirected to HTTPS, and host-based listener rules (added by each brain_service) that route
# <brain>.<domain_name> to that brain's task. A host with no brain gets a 404 in the server's error shape.
#
# Without a domain (domain_name null) the ALB is internal and has no certificate: each brain gets its own CloudFront
# distribution (brain_service) at https://<id>.cloudfront.net, which reaches the ALB privately through one CloudFront
# VPC origin on port 80 and tells it which brain with the X-Neurons-Brain header.

locals {
  tls = var.domain_name != null
}

resource "aws_acm_certificate" "this" {
  count = local.tls ? 1 : 0

  domain_name       = "*.${var.domain_name}"
  validation_method = "DNS"

  tags = { Name = "${var.name_prefix}-brains" }

  lifecycle {
    create_before_destroy = true
  }
}

# The certificate has one name (the wildcard), so one validation record: no for_each keyed on values that are only
# known after the certificate exists.
locals {
  validation = local.tls ? one(aws_acm_certificate.this[0].domain_validation_options) : null
}

resource "aws_route53_record" "validation" {
  count = local.tls ? 1 : 0

  zone_id         = var.hosted_zone_id
  name            = local.validation.resource_record_name
  type            = local.validation.resource_record_type
  records         = [local.validation.resource_record_value]
  ttl             = 300
  allow_overwrite = true
}

resource "aws_acm_certificate_validation" "this" {
  count = local.tls ? 1 : 0

  certificate_arn         = aws_acm_certificate.this[0].arn
  validation_record_fqdns = [aws_route53_record.validation[0].fqdn]
}

resource "aws_lb" "this" {
  name                       = var.name_prefix
  load_balancer_type         = "application"
  internal                   = var.internal
  subnets                    = var.subnet_ids
  security_groups            = [var.security_group_id]
  drop_invalid_header_fields = true
  # idle_timeout stays at its 60 s default: the server answers HTTP/1.0 and closes every connection after one
  # response, so the ALB never reuses a back-end connection the server's 5 s socket timeout could close.

  dynamic "access_logs" {
    for_each = var.enable_access_logs ? [1] : []
    content {
      bucket  = aws_s3_bucket.access_logs[0].id
      enabled = true
    }
  }

  depends_on = [aws_s3_bucket_policy.access_logs]
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.this.arn
  port              = 80
  protocol          = "HTTP"

  # With a domain, HTTP only redirects to HTTPS. Behind CloudFront it is the listener the brains attach to.
  default_action {
    type = local.tls ? "redirect" : "fixed-response"

    dynamic "redirect" {
      for_each = local.tls ? [1] : []
      content {
        protocol    = "HTTPS"
        port        = "443"
        status_code = "HTTP_301"
      }
    }

    dynamic "fixed_response" {
      for_each = local.tls ? [] : [1]
      content {
        content_type = "application/json"
        status_code  = "404"
        message_body = jsonencode({ error = "no brain at this host", code = "not_found" })
      }
    }
  }
}

resource "aws_lb_listener" "https" {
  count = local.tls ? 1 : 0

  load_balancer_arn = aws_lb.this.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = aws_acm_certificate_validation.this[0].certificate_arn

  default_action {
    type = "fixed-response"

    fixed_response {
      content_type = "application/json"
      status_code  = "404"
      message_body = jsonencode({ error = "no brain at this host", code = "not_found" })
    }
  }
}

# ---------------------------------------------------------------- optional access logs

data "aws_elb_service_account" "this" {
  count = var.enable_access_logs ? 1 : 0
}

resource "aws_s3_bucket" "access_logs" {
  count = var.enable_access_logs ? 1 : 0

  bucket_prefix = "${var.name_prefix}-alb-logs-"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "access_logs" {
  count = var.enable_access_logs ? 1 : 0

  bucket                  = aws_s3_bucket.access_logs[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "access_logs" {
  count = var.enable_access_logs ? 1 : 0

  bucket = aws_s3_bucket.access_logs[0].id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# ALB access logs support SSE-S3 only, not SSE-KMS.
resource "aws_s3_bucket_server_side_encryption_configuration" "access_logs" {
  count = var.enable_access_logs ? 1 : 0

  bucket = aws_s3_bucket.access_logs[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "access_logs" {
  count = var.enable_access_logs ? 1 : 0

  bucket = aws_s3_bucket.access_logs[0].id

  rule {
    id     = "expire"
    status = "Enabled"

    filter {}

    expiration {
      days = var.access_logs_retention_days
    }
  }
}

resource "aws_s3_bucket_policy" "access_logs" {
  count = var.enable_access_logs ? 1 : 0

  bucket = aws_s3_bucket.access_logs[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AlbWrite"
        Effect    = "Allow"
        Principal = { AWS = data.aws_elb_service_account.this[0].arn }
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.access_logs[0].arn}/*"
      },
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.access_logs[0].arn, "${aws_s3_bucket.access_logs[0].arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.access_logs]
}

# ---------------------------------------------------------------- CloudFront, without a domain

# One VPC origin for the internal ALB, shared by every brain's distribution. CloudFront ends TLS; the hop to the ALB
# is HTTP inside AWS's network, never over the internet.
resource "aws_cloudfront_vpc_origin" "this" {
  count = local.tls ? 0 : 1

  vpc_origin_endpoint_config {
    name                   = var.name_prefix
    arn                    = aws_lb.this.arn
    http_port              = 80
    https_port             = 443
    origin_protocol_policy = "http-only"

    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }
}

# Nothing is cached (the default TTL is 0 and the server sends no cache headers); the policy exists because CloudFront
# forwards the Authorization header only when it is part of the cache key.
resource "aws_cloudfront_cache_policy" "this" {
  count = local.tls ? 0 : 1

  name        = "${var.name_prefix}-brains"
  comment     = "Forward Authorization and every query string; cache nothing"
  min_ttl     = 0
  default_ttl = 0
  max_ttl     = 1

  parameters_in_cache_key_and_forwarded_to_origin {
    headers_config {
      header_behavior = "whitelist"
      headers {
        items = ["Authorization"]
      }
    }

    cookies_config {
      cookie_behavior = "none"
    }

    query_strings_config {
      query_string_behavior = "all"
    }
  }
}
