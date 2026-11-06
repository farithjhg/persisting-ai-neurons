# The consult brains' menus: the host's business data, so never in an image. Terraform uploads each brain's menu file
# to this private bucket; the brain's "menu" container copies it onto the brain's volume when the task starts, and a
# changed file (its hash) redeploys the task. Only that brain's task role may read its object.

locals {
  consult_brains = { for name, b in var.brains : name => b if b.kind == "consult" }
}

resource "aws_s3_bucket" "menus" {
  count = length(local.consult_brains) > 0 ? 1 : 0

  bucket_prefix = "${local.name_prefix}-menus-"
  force_destroy = var.force_destroy
}

resource "aws_s3_bucket_public_access_block" "menus" {
  count = length(aws_s3_bucket.menus)

  bucket                  = aws_s3_bucket.menus[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "menus" {
  count = length(aws_s3_bucket.menus)

  bucket = aws_s3_bucket.menus[0].id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "menus" {
  count = length(aws_s3_bucket.menus)

  bucket = aws_s3_bucket.menus[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "menus" {
  count = length(aws_s3_bucket.menus)

  bucket = aws_s3_bucket.menus[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_policy" "menus" {
  count = length(aws_s3_bucket.menus)

  bucket = aws_s3_bucket.menus[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.menus[0].arn, "${aws_s3_bucket.menus[0].arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.menus]
}

# The state records the object's hash, not its content.
resource "aws_s3_object" "menu" {
  for_each = local.consult_brains

  bucket       = aws_s3_bucket.menus[0].id
  key          = "menus/${each.key}.json"
  source       = each.value.menu
  source_hash  = filemd5(each.value.menu)
  content_type = "application/json"

  depends_on = [aws_s3_bucket_server_side_encryption_configuration.menus]
}
