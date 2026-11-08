locals {
  name_prefix = "${var.project}-${var.environment}"

  # The port the server listens on inside the container (the Dockerfile's ENTRYPOINT) and the uid/gid it runs as
  # (the Dockerfile's USER; the EFS access points use the same numbers).
  container_port = 8000
  container_uid  = 10001

  # No domain: CloudFront in front of an internal load balancer.
  cloudfront = var.domain_name == null

  # The image each kind of brain runs.
  repositories = { episode = aws_ecr_repository.server, consult = aws_ecr_repository.consult, console = aws_ecr_repository.console }
  image_tags   = { episode = var.image_tag, consult = var.consult_image_tag, console = var.console_image_tag }
}
