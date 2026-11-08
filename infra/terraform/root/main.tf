# The brain server on AWS: one ECS Fargate service per brain behind one HTTPS load balancer, each brain on its own
# EFS access point with its own tokens. A brain of kind "consult" runs the waiter consult server (Dockerfile.consult)
# for a host such as ai-waiter-pro. See docs/DEPLOY_AWS.md.

module "network" {
  source = "../modules/network"

  name_prefix           = local.name_prefix
  vpc_cidr              = var.vpc_cidr
  use_nat_gateway       = var.use_nat_gateway
  internal_alb          = var.internal_alb || local.cloudfront
  cloudfront_origin     = local.cloudfront
  container_port        = local.container_port
  allowed_ingress_cidrs = var.allowed_ingress_cidrs
}

module "storage" {
  source = "../modules/storage"

  name_prefix           = local.name_prefix
  brain_names           = toset(keys(var.brains))
  subnet_ids            = module.network.task_subnet_ids
  efs_security_group_id = module.network.efs_security_group_id
  posix_uid             = local.container_uid
  posix_gid             = local.container_uid
  enable_backup         = var.enable_backup
  backup_retention_days = var.backup_retention_days
  force_destroy         = var.force_destroy
}

module "edge" {
  source = "../modules/edge"

  name_prefix                = local.name_prefix
  domain_name                = var.domain_name
  hosted_zone_id             = var.hosted_zone_id
  subnet_ids                 = module.network.alb_subnet_ids
  security_group_id          = module.network.alb_security_group_id
  internal                   = var.internal_alb || local.cloudfront
  enable_waf                 = var.enable_waf
  waf_rate_limit             = var.waf_rate_limit
  enable_access_logs         = var.enable_alb_access_logs
  access_logs_retention_days = var.alb_access_logs_retention_days
}

module "brain" {
  source   = "../modules/brain_service"
  for_each = var.brains

  name        = each.key
  name_prefix = local.name_prefix
  kind        = each.value.kind
  cpu         = each.value.cpu
  memory      = each.value.memory
  # Until an image is pushed and its tag set, the services exist with 0 tasks.
  image = "${local.repositories[each.value.kind].repository_url}:${coalesce(local.image_tags[each.value.kind], "unset")}"
  run   = local.image_tags[each.value.kind] != null && (each.value.kind != "console" || var.image_tag != null)
  # A console brain's own episode server.
  brain_image          = "${aws_ecr_repository.server.repository_url}:${coalesce(var.image_tag, "unset")}"
  brain_repository_arn = aws_ecr_repository.server.arn

  cluster_arn       = aws_ecs_cluster.this.arn
  vpc_id            = module.network.vpc_id
  subnet_ids        = module.network.task_subnet_ids
  assign_public_ip  = module.network.assign_public_ip
  security_group_id = module.network.tasks_security_group_id
  container_port    = local.container_port
  posix_uid         = local.container_uid

  file_system_id   = module.storage.file_system_id
  file_system_arn  = module.storage.file_system_arn
  access_point_id  = module.storage.access_point_ids[each.key]
  access_point_arn = module.storage.access_point_arns[each.key]

  listener_arn      = module.edge.listener_arn
  listener_priority = each.value.priority
  domain_name       = var.domain_name
  hosted_zone_id    = var.hosted_zone_id
  alb_dns_name      = module.edge.alb_dns_name
  alb_zone_id       = module.edge.alb_zone_id
  vpc_origin_id     = module.edge.vpc_origin_id
  cache_policy_id   = module.edge.cache_policy_id

  menu_bucket      = each.value.kind == "consult" ? aws_s3_bucket.menus[0].id : null
  menu_key         = each.value.kind == "consult" ? aws_s3_object.menu[each.key].key : null
  menu_version     = each.value.kind == "consult" ? aws_s3_object.menu[each.key].source_hash : null
  menu_fetch_image = var.menu_fetch_image

  ecr_repository_arn          = local.repositories[each.value.kind].arn
  log_retention_days          = var.log_retention_days
  secret_recovery_window_days = var.force_destroy ? 0 : var.secret_recovery_window_days
  token_generation            = each.value.token_generation
  admin_token_generation      = each.value.admin_token_generation
  trust_credentials           = each.value.trust_credentials
  trust_token_generation      = each.value.trust_token_generation
}
