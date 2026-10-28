# The brain's two tokens. They live in Secrets Manager (and, as with any Terraform-generated secret, in the state):
# the task gets them as NEURONS_BRAIN_TOKEN and NEURONS_ADMIN_TOKEN, never as plain environment values. 48
# alphanumerics: about 285 bits, safe in an Authorization header and in a shell. Changing a generation replaces that
# token, writes a new secret version and (main.tf) redeploys the task.

resource "random_password" "brain" {
  length  = 48
  special = false

  keepers = {
    generation = var.token_generation
  }
}

resource "random_password" "admin" {
  length  = 48
  special = false

  keepers = {
    generation = var.admin_token_generation
  }
}

resource "aws_secretsmanager_secret" "brain" {
  name                    = "${var.name_prefix}/${var.name}/brain-token"
  description             = "Brain token of the ${var.name} brain (NEURONS_BRAIN_TOKEN): opens the episode API."
  recovery_window_in_days = var.secret_recovery_window_days

  tags = { brain = var.name }
}

resource "aws_secretsmanager_secret_version" "brain" {
  secret_id     = aws_secretsmanager_secret.brain.id
  secret_string = random_password.brain.result
}

resource "aws_secretsmanager_secret" "admin" {
  name                    = "${var.name_prefix}/${var.name}/admin-token"
  description             = "Admin token of the ${var.name} brain (NEURONS_ADMIN_TOKEN): opens the admin API only."
  recovery_window_in_days = var.secret_recovery_window_days

  tags = { brain = var.name }
}

resource "aws_secretsmanager_secret_version" "admin" {
  secret_id     = aws_secretsmanager_secret.admin.id
  secret_string = random_password.admin.result

  lifecycle {
    # The server refuses to start when both tokens are equal: fail here instead of in a crash-looping task.
    precondition {
      condition     = random_password.admin.result != random_password.brain.result
      error_message = "The admin token must differ from the brain token: bump admin_token_generation."
    }
  }
}
