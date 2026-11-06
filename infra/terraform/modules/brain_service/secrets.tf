# The brain's tokens. They live in Secrets Manager (and, as with any Terraform-generated secret, in the state): the
# task gets them as environment secrets, never as plain environment values. 48 alphanumerics: about 285 bits, safe in
# an Authorization header and in a shell. Changing a generation replaces that token, writes a new secret version and
# (main.tf) redeploys the task.
#
# An episode brain has two: the brain token (NEURONS_BRAIN_TOKEN, consumers) and the admin token (NEURONS_ADMIN_TOKEN).
# A consult brain has one, the consult token (WAITER_CONSULT_TOKEN, the host's backend): its admin API is not routed.

resource "random_password" "brain" {
  length  = 48
  special = false

  keepers = {
    generation = var.token_generation
  }
}

resource "random_password" "admin" {
  count = local.consult ? 0 : 1

  length  = 48
  special = false

  keepers = {
    generation = var.admin_token_generation
  }
}

resource "aws_secretsmanager_secret" "brain" {
  name                    = "${var.name_prefix}/${var.name}/${local.consult ? "consult" : "brain"}-token"
  description             = local.consult ? "Consult token of the ${var.name} brain (WAITER_CONSULT_TOKEN): opens /consult." : "Brain token of the ${var.name} brain (NEURONS_BRAIN_TOKEN): opens the episode API."
  recovery_window_in_days = var.secret_recovery_window_days

  tags = { brain = var.name }
}

resource "aws_secretsmanager_secret_version" "brain" {
  secret_id     = aws_secretsmanager_secret.brain.id
  secret_string = random_password.brain.result
}

resource "aws_secretsmanager_secret" "admin" {
  count = local.consult ? 0 : 1

  name                    = "${var.name_prefix}/${var.name}/admin-token"
  description             = "Admin token of the ${var.name} brain (NEURONS_ADMIN_TOKEN): opens the admin API only."
  recovery_window_in_days = var.secret_recovery_window_days

  tags = { brain = var.name }
}

resource "aws_secretsmanager_secret_version" "admin" {
  count = local.consult ? 0 : 1

  secret_id     = aws_secretsmanager_secret.admin[0].id
  secret_string = random_password.admin[0].result

  lifecycle {
    # The server refuses to start when both tokens are equal: fail here instead of in a crash-looping task.
    precondition {
      condition     = random_password.admin[0].result != random_password.brain.result
      error_message = "The admin token must differ from the brain token: bump admin_token_generation."
    }
  }
}

# The admin token became optional (consult brains have none): keep an existing episode brain's token and secret.
moved {
  from = random_password.admin
  to   = random_password.admin[0]
}

moved {
  from = aws_secretsmanager_secret.admin
  to   = aws_secretsmanager_secret.admin[0]
}

moved {
  from = aws_secretsmanager_secret_version.admin
  to   = aws_secretsmanager_secret_version.admin[0]
}
