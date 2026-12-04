variable "pr_number" {
  type = number
  validation {
    condition     = var.pr_number > 0 && floor(var.pr_number) == var.pr_number
    error_message = "PR number must be a positive integer."
  }
}
variable "source_branch" {
  type = string
  validation {
    condition     = !startswith(var.source_branch, "cashus-preview-alias/")
    error_message = "The cashus-preview-alias/ namespace is reserved for non-built domain selectors."
  }
}
variable "redeploy_nonce" {
  type    = string
  default = ""
}
variable "requested_sha" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-f]{40}$", var.requested_sha))
    error_message = "Requested revision must be a full lowercase Git SHA."
  }
}
variable "settings" {
  type = object({
    base_domain           = optional(string, "cashus.online")
    dokploy_project_id    = string
    github_id             = string
    neon_project_id       = string
    neon_parent_branch_id = string
    database_user         = string
    database_name         = string
    vercel_project_id     = string
    vercel_team_id        = string
    cloudflare_zone_id    = string
    api_dns_target        = string
    secret_provider       = string
  })
}
variable "preview_keys" { type = set(string) }
variable "runtime_defaults" { type = map(string) }
variable "frontend_defaults" { type = map(string) }
variable "frontend_dns_target" { type = string }

locals {
  name          = "cashus-pr-${var.pr_number}"
  frontend_host = "pr-${var.pr_number}.${var.settings.base_domain}"
  api_host      = "api-pr-${var.pr_number}.${var.settings.base_domain}"
  references = {
    for key in var.preview_keys : key => "$${{vault.${var.settings.secret_provider}.${key}}}"
  }
  # Blank optional integration settings block shared keys from enabling them.
  runtime = merge(var.runtime_defaults, local.references, {
    APP_PORT                           = "8080"
    APP_CLIENT_URLS                    = "https://${local.frontend_host}"
    APP_REGISTER_VERIFICATION_URL      = "https://${local.frontend_host}/auth/verify-registration"
    APP_RESET_PASSWORD_URL             = "https://${local.frontend_host}/auth/reset-password"
    OAUTH_GOOGLE_REDIRECT_URL          = "https://${local.frontend_host}/auth/google/callback"
    AUTH_SECRET_KEY                    = random_password.signing["auth"].result
    ADMIN_AUTH_SECRET_KEY              = random_password.signing["admin"].result
    AUTH_COOKIE_DOMAIN                 = local.api_host
    AUTH_COOKIE_SECURE                 = "true"
    AUTH_COOKIE_SAME_SITE              = "lax"
    AUTH_STATE_STORE                   = "nats"
    AUTH_TURNSTILE_SECRET_KEY          = ""
    DB_HOST                            = neon_endpoint.preview.host
    DB_PORT                            = "5432"
    DB_USER                            = var.settings.database_user
    DB_NAME                            = var.settings.database_name
    DB_PASSWORD                        = "$${{vault.${var.settings.secret_provider}.DB_PASSWORD}}"
    DB_SSL_MODE                        = "verify-full"
    PUSH_VAPID_PUBLIC_KEY              = ""
    PUSH_VAPID_PRIVATE_KEY             = ""
    PUSH_VAPID_SUBJECT                 = ""
    NATS_URL                           = "nats://preview:${random_password.signing["nats"].result}@${dokploy_application.nats.app_name}:4222"
    FLAG_SUBSCRIPTION_PURCHASE_ENABLED = "false"
    PAYMENT_ENV                        = "sandbox"
    OTEL_ENABLED                       = "false"
    OTEL_SERVICE_NAME                  = local.name
    OTEL_RESOURCE_ATTRIBUTES           = "deployment.environment=preview,service.instance.id=${local.name}"
  })
  frontend = merge(var.frontend_defaults, {
    CASHUS_MANAGED_PREVIEW             = "true"
    VITE_SITE_URL                      = "https://${local.frontend_host}"
    VITE_API_BASE_URL                  = "https://${local.api_host}/api"
    VITE_SUBSCRIPTION_PURCHASE_ENABLED = "false"
    VITE_VAPID_PUBLIC_KEY              = ""
    VITE_TURNSTILE_SITE_KEY            = ""
  })
  workloads = {
    api      = "Dockerfile"
    worker   = "Dockerfile.worker"
    migrator = "Dockerfile.migrate"
  }
  migrator_env = {
    for key, value in local.runtime : key => value
    if startswith(key, "DB_") || startswith(key, "MIGRATE_")
  }
}

resource "random_id" "owner" { byte_length = 6 }
resource "random_password" "signing" {
  for_each = toset(["auth", "admin", "nats"])
  length   = 48
  special  = false
}

resource "neon_branch" "preview" {
  project_id = var.settings.neon_project_id
  parent_id  = var.settings.neon_parent_branch_id
  name       = local.name
}
# Respect account suspend/scaling defaults; some plans reject or override them.
resource "neon_endpoint" "preview" {
  project_id               = var.settings.neon_project_id
  branch_id                = neon_branch.preview.id
  type                     = "read_write"
  autoscaling_limit_min_cu = 0.25
}
resource "dokploy_environment" "preview" {
  project_id  = var.settings.dokploy_project_id
  name        = local.name
  description = "Owned by CASH-35 remote state for PR ${var.pr_number}"
}
resource "dokploy_network" "preview" {
  name       = local.name
  driver     = "overlay"
  attachable = false
}

# The provider owns mount records, but not the Docker volume. Track its cleanup separately.
resource "terraform_data" "nats_volume" {
  input = { name = "${local.name}-${random_id.owner.hex}-js" }
  provisioner "local-exec" {
    when        = destroy
    interpreter = ["/bin/sh", "${path.module}/../../scripts/python.sh", "${path.module}/../../scripts/preview.py"]
    command     = "internal-volume-remove"
    environment = { PREVIEW_VOLUME_NAME = self.input.name }
  }
}
resource "dokploy_application" "nats" {
  environment_id         = dokploy_environment.preview.id
  name                   = "nats"
  app_name_prefix        = "${local.name}-nats"
  docker                 = { image = "nats:2.11.10-alpine" }
  command                = "nats-server"
  args                   = ["-js", "-sd", "/data", "-m", "8222", "--user", "preview", "--pass", random_password.signing["nats"].result]
  create_env_file        = false
  auto_deploy            = false
  deploy_on_change       = false
  network_ids            = [dokploy_network.preview.id]
  detach_dokploy_network = true
  replicas               = 1
  swarm = {
    health_check = {
      test         = ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8222/healthz?js-enabled-only=true"]
      interval     = 5000000000
      timeout      = 2000000000
      retries      = 3
      start_period = 5000000000
    }
  }
  depends_on = [terraform_data.nats_volume]
}
resource "dokploy_mount" "nats" {
  service_id   = dokploy_application.nats.id
  service_type = "application"
  type         = "volume"
  volume_name  = terraform_data.nats_volume.output.name
  mount_path   = "/data"
}
# Start NATS only after its mount exists. No custom migration/release coordinator.
resource "terraform_data" "nats_start" {
  input = { application_id = dokploy_application.nats.id }
  triggers_replace = [dokploy_mount.nats.id, sha256(jsonencode({
    image    = dokploy_application.nats.docker.image, args = dokploy_application.nats.args,
    networks = dokploy_application.nats.network_ids, health = dokploy_application.nats.swarm
  }))]
  provisioner "local-exec" {
    interpreter = ["/bin/sh", "${path.module}/../../scripts/python.sh", "${path.module}/../../scripts/preview.py"]
    command     = "internal-nats-start"
    environment = { PREVIEW_APPLICATION_ID = self.input.application_id }
  }
}

# On destroy, apps disappear before this barrier and the DB disappears after it.
resource "terraform_data" "database_guard" {
  input = { pr = var.pr_number }
  provisioner "local-exec" {
    when        = destroy
    interpreter = ["/bin/sh", "${path.module}/../../scripts/python.sh", "${path.module}/../../scripts/preview_pr.py"]
    command     = "internal-closed-check"
    environment = { PREVIEW_PR_NUMBER = tostring(self.input.pr) }
  }
  depends_on = [neon_endpoint.preview]
}

resource "dokploy_application" "workload" {
  for_each        = local.workloads
  environment_id  = dokploy_environment.preview.id
  name            = each.key
  app_name_prefix = "${local.name}-${each.key}"
  github = {
    github_id  = var.settings.github_id
    owner      = "itsLeonB"
    repository = "cashus"
    branch     = var.source_branch
    build_path = "/backend"
  }
  build = { type = "dockerfile", dockerfile = each.value, context_path = "backend" }
  # A changed requested SHA triggers a branch-HEAD build; this is not a SHA pin.
  build_args             = "CASHUS_REQUESTED_SHA=${var.requested_sha}"
  env                    = join("\n", [for key, value in(each.key == "migrator" ? local.migrator_env : local.runtime) : "${key}=${value}"])
  auto_deploy            = false
  create_env_file        = false
  deploy_on_change       = true
  network_ids            = [dokploy_network.preview.id]
  detach_dokploy_network = each.key != "api"
  replicas               = 1
  swarm                  = each.key == "migrator" ? { restart_policy = { condition = "none" } } : null
  depends_on             = [terraform_data.nats_start, terraform_data.database_guard]
}

# Stop and verify access under the state lock before provider deletion starts.
resource "terraform_data" "access_guard" {
  input = {
    pr   = var.pr_number
    apps = { for role, app in dokploy_application.workload : role => { id = app.id, name = app.app_name } }
  }
  provisioner "local-exec" {
    when        = destroy
    interpreter = ["/bin/sh", "${path.module}/../../scripts/python.sh", "${path.module}/../../scripts/preview_pr.py"]
    command     = "internal-stop"
    environment = {
      PREVIEW_PR_NUMBER = tostring(self.input.pr)
      PREVIEW_STOP_APPS = jsonencode(self.input.apps)
    }
  }
}

# Failed provider deploys can save unchanged settings. Explicit retries keep app IDs and storage.
resource "terraform_data" "backend_retry" {
  count            = var.redeploy_nonce != "" ? 1 : 0
  triggers_replace = [var.redeploy_nonce]
  input = {
    apps           = { for role, app in dokploy_application.workload : role => app.id }
    environment_id = dokploy_environment.preview.id
    source_branch  = var.source_branch
  }
  provisioner "local-exec" {
    interpreter = ["/bin/sh", "${path.module}/../../scripts/python.sh", "${path.module}/../../scripts/preview.py"]
    command     = "internal-redeploy"
    environment = {
      PREVIEW_BACKEND_APPS   = jsonencode(self.input.apps)
      PREVIEW_ENVIRONMENT_ID = self.input.environment_id
      PREVIEW_SOURCE_BRANCH  = self.input.source_branch
    }
  }
}

resource "cloudflare_dns_record" "api" {
  zone_id = var.settings.cloudflare_zone_id
  name    = local.api_host
  type    = can(regex(":", var.settings.api_dns_target)) ? "AAAA" : can(cidrhost("${var.settings.api_dns_target}/32", 0)) ? "A" : "CNAME"
  content = var.settings.api_dns_target
  # Match production ingress; direct origin connections can be blocked.
  proxied = true
  ttl     = 1
}
resource "dokploy_domain" "api" {
  application_id   = dokploy_application.workload["api"].id
  host             = local.api_host
  port             = 8080
  path             = "/"
  https            = true
  certificate_type = "letsencrypt"
  depends_on       = [cloudflare_dns_record.api]
}
resource "cloudflare_dns_record" "frontend" {
  zone_id = var.settings.cloudflare_zone_id
  name    = local.frontend_host
  type    = "CNAME"
  content = var.frontend_dns_target
  proxied = false
  ttl     = 1
}
resource "vercel_project_domain" "preview" {
  project_id     = var.settings.vercel_project_id
  team_id        = var.settings.vercel_team_id
  domain         = local.frontend_host
  git_branch     = "cashus-preview-alias/routing"
  wait_for_ready = true
  depends_on     = [cloudflare_dns_record.frontend]
}
# Domain verification can finish before its TLS certificate is ready.
resource "terraform_data" "frontend_tls_ready" {
  input            = { url = "https://${local.frontend_host}" }
  triggers_replace = [vercel_project_domain.preview.id]
  provisioner "local-exec" {
    interpreter = ["/bin/sh", "${path.module}/../../scripts/python.sh", "${path.module}/../../scripts/preview.py"]
    command     = "internal-frontend-tls-ready"
    environment = { PREVIEW_FRONTEND_URL = self.input.url }
  }
}
resource "vercel_deployment" "preview" {
  project_id        = var.settings.vercel_project_id
  team_id           = var.settings.vercel_team_id
  ref               = var.source_branch
  production        = false
  environment       = local.frontend
  meta              = { cashus_preview_pr = tostring(var.pr_number), requested_sha = var.requested_sha }
  project_settings  = { root_directory = "frontend" }
  delete_on_destroy = true
  lifecycle { create_before_destroy = true }
}
resource "vercel_alias" "preview" {
  team_id       = var.settings.vercel_team_id
  alias         = vercel_project_domain.preview.domain
  deployment_id = vercel_deployment.preview.id
  depends_on    = [terraform_data.frontend_tls_ready]
}

output "preview" {
  value = {
    frontend_url         = "https://${local.frontend_host}"
    api_url              = "https://${local.api_host}"
    requested_sha        = var.requested_sha
    backend_revision     = "unknown: branch HEAD builds can differ"
    deployment_result    = "unknown: inspect builds/tasks, including explicit redeploy requests"
    migration_result     = "unknown: inspect actual task exit, not deployment status"
    neon_branch_id       = neon_branch.preview.id
    neon_host            = neon_endpoint.preview.host
    environment_id       = dokploy_environment.preview.id
    application_ids      = { for key, app in dokploy_application.workload : key => app.id }
    nats_application_id  = dokploy_application.nats.id
    nats_volume          = terraform_data.nats_volume.output.name
    vercel_deployment_id = vercel_deployment.preview.id
  }
}
