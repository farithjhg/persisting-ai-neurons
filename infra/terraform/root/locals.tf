locals {
  name_prefix = "${var.project}-${var.environment}"

  # The port the server listens on inside the container (the Dockerfile's ENTRYPOINT) and the uid/gid it runs as
  # (the Dockerfile's USER; the EFS access points use the same numbers).
  container_port = 8000
  container_uid  = 10001
}
