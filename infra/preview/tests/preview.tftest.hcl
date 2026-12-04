mock_provider "dokploy" {
  mock_resource "dokploy_application" {
    defaults = { id = "test-app", app_name = "test-nats-service" }
  }
}
mock_provider "neon" {
  mock_resource "neon_endpoint" {
    defaults = { host = "preview-db.example.test", autoscaling_limit_max_cu = 2 }
  }
}
mock_provider "vercel" {}
mock_provider "cloudflare" {}
mock_provider "random" {
  mock_resource "random_password" {
    defaults = { result = "test-signing-secret" }
  }
  mock_resource "random_id" {
    defaults = { hex = "0123456789ab" }
  }
}

variables {
  pr_number           = 35
  source_branch       = "feature/test"
  requested_sha       = "1111111111111111111111111111111111111111"
  frontend_dns_target = "current-target.example.test"
  settings = {
    dokploy_project_id    = "permanent-dokploy-project"
    github_id             = "permanent-github-connection"
    neon_project_id       = "permanent-neon-project"
    neon_parent_branch_id = "production-parent"
    database_user         = "inherited-owner"
    database_name         = "cashback"
    vercel_project_id     = "permanent-vercel-project"
    vercel_team_id        = "permanent-vercel-team"
    cloudflare_zone_id    = "permanent-cloudflare-zone"
    api_dns_target        = "192.0.2.1"
    secret_provider       = "cashus-preview"
  }
  runtime_defaults = {
    APP_TIMEOUT                        = "10s"
    FLAG_SUBSCRIPTION_PURCHASE_ENABLED = "false"
  }
  frontend_defaults = { VITE_VAPID_PUBLIC_KEY = "public-test-key", CASHUS_MANAGED_PREVIEW = "false" }
  preview_keys      = ["DB_PASSWORD", "APP_TIMEOUT", "APP_CLIENT_URLS", "AUTH_SECRET_KEY", "PUSH_VAPID_PUBLIC_KEY", "PUSH_VAPID_PRIVATE_KEY", "PUSH_VAPID_SUBJECT"]
}

run "merge_and_domains" {
  command = plan
  assert {
    condition     = terraform_data.database_guard.input.pr == 35 && terraform_data.access_guard.input.pr == 35 && length(terraform_data.access_guard.input.apps) == 3
    error_message = "State must retain PR identity and all backend stop targets before database deletion."
  }
  assert {
    condition     = neon_endpoint.preview.autoscaling_limit_max_cu == 2
    error_message = "Keep the provider-reported compute ceiling instead of forcing an account-specific resize."
  }
  assert {
    condition     = length(terraform_data.backend_retry) == 0
    error_message = "Ordinary applies must not request an explicit backend retry."
  }
  assert {
    condition     = vercel_alias.preview.alias == "pr-35.cashus.online"
    error_message = "Each PR must own its alias, not a source-branch domain assignment."
  }
  assert {
    condition     = terraform_data.frontend_tls_ready.input.url == "https://pr-35.cashus.online"
    error_message = "The certificate gate must check the generated PR hostname without app credentials."
  }
  assert {
    condition     = vercel_project_domain.preview.git_branch == "cashus-preview-alias/routing" && vercel_project_domain.preview.git_branch != var.source_branch
    error_message = "Only the permanent non-deploying routing branch may control automatic domain assignment."
  }
  assert {
    condition     = cloudflare_dns_record.api.proxied && !cloudflare_dns_record.frontend.proxied
    error_message = "Only API ingress must use the Cloudflare proxy; Vercel DNS must stay direct."
  }
  assert {
    condition     = local.runtime.PUSH_VAPID_PUBLIC_KEY == "" && local.runtime.PUSH_VAPID_PRIVATE_KEY == "" && local.runtime.PUSH_VAPID_SUBJECT == "" && local.frontend.VITE_VAPID_PUBLIC_KEY == ""
    error_message = "Push must stay disabled in both apps even when shared settings contain VAPID keys."
  }
  assert {
    condition     = local.runtime.APP_TIMEOUT == "$${{vault.cashus-preview.APP_TIMEOUT}}"
    error_message = "Preview references must replace allowed defaults."
  }
  assert {
    condition     = local.runtime.APP_CLIENT_URLS == "https://pr-35.cashus.online"
    error_message = "Generated URLs must replace shared preview overrides."
  }
  assert {
    condition     = local.runtime.AUTH_SECRET_KEY != "$${{vault.cashus-preview.AUTH_SECRET_KEY}}"
    error_message = "Signing keys must come from per-PR generation."
  }
  assert {
    condition     = local.runtime.AUTH_COOKIE_DOMAIN == "api-pr-35.cashus.online" && local.runtime.AUTH_COOKIE_SECURE == "true"
    error_message = "Cookies must stay scoped to the preview API host."
  }
  assert {
    condition     = local.frontend.VITE_API_BASE_URL == "https://api-pr-35.cashus.online/api"
    error_message = "Vercel must receive the preview API URL at build time."
  }
  assert {
    condition     = vercel_deployment.preview.environment["CASHUS_MANAGED_PREVIEW"] == "true"
    error_message = "Managed deployments must bypass the frontend-only diff skip, even with a stale override."
  }
  assert {
    condition     = dokploy_application.nats.detach_dokploy_network && dokploy_application.workload["worker"].detach_dokploy_network && dokploy_application.workload["migrator"].detach_dokploy_network && !dokploy_application.workload["api"].detach_dokploy_network
    error_message = "Only the routed API may join Dokploy's shared network."
  }
  assert {
    condition     = dokploy_application.workload["migrator"].swarm.restart_policy.condition == "none" && dokploy_application.workload["migrator"].replicas == 1
    error_message = "The migrator must use a one-replica no-restart service, not Swarm job mode."
  }
  assert {
    condition     = local.runtime.DB_PASSWORD == "$${{vault.cashus-preview.DB_PASSWORD}}" && local.runtime.FLAG_SUBSCRIPTION_PURCHASE_ENABLED == "false"
    error_message = "Keep the inherited password as a reference and payments disabled."
  }
}

run "explicit_same_revision_redeploy" {
  command = plan
  variables { redeploy_nonce = "explicit-retry-attempt" }
  assert {
    condition     = length(terraform_data.backend_retry) == 1 && terraform_data.backend_retry[0].input.apps["api"] == dokploy_application.workload["api"].id && terraform_data.backend_retry[0].input.environment_id == dokploy_environment.preview.id
    error_message = "An explicit retry must use the existing app and environment IDs from state."
  }
  assert {
    condition     = dokploy_application.workload["api"].build_args == "CASHUS_REQUESTED_SHA=1111111111111111111111111111111111111111" && neon_branch.preview.name == "cashus-pr-35"
    error_message = "A retry must not need a new source SHA or database branch."
  }
}

run "reserved_selector_not_buildable" {
  command = plan
  variables { source_branch = "cashus-preview-alias/pr-35" }
  expect_failures = [var.source_branch]
}

run "second_preview" {
  command = plan
  variables {
    pr_number     = 36
    requested_sha = "2222222222222222222222222222222222222222"
  }
  assert {
    condition     = neon_branch.preview.name == "cashus-pr-36" && dokploy_network.preview.name == "cashus-pr-36" && startswith(terraform_data.nats_volume.input.name, "cashus-pr-36-")
    error_message = "A second PR must get its own branch, private network and persistent volume."
  }
  assert {
    condition     = local.frontend_host == "pr-36.cashus.online" && local.api_host == "api-pr-36.cashus.online"
    error_message = "Stable hosts must follow the PR number, not its revision."
  }
  assert {
    condition     = vercel_alias.preview.alias == "pr-36.cashus.online" && var.source_branch == "feature/test"
    error_message = "Two PRs on the same source branch must keep separate aliases."
  }
}
