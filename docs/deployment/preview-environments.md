# Manage PR previews

- Scope: pull request (PR) preview setup, commands and recovery
- Trusted infrastructure: `main`; application builds: PR branch HEAD

## Check status and risks

- Manual acceptance: owner confirmed before CASH-36
- Automatic workflow, credentials and race handling: live verification pending
- Local tests and mocked plans: offline evidence only

| Risk | Limit |
| --- | --- |
| Public previews | App authentication only; unchanged production financial, identity, session and token data |
| Shared database credentials | May read/write live production; distinct preview hosts do not isolate credentials |
| Mail | Unchanged recipients; test keys do not prove delivery isolation |
| Shared test services | Cross-preview asset changes and shared API charges; no per-PR quotas |
| Production cookies | Owner must narrow scope and clear or expire old parent-domain cookies |

## Prepare local access

1. Install Python 3.12+, curl, Git and OpenTofu 1.12.12; verify the release checksum.
2. Copy `infra/preview/config.example.json` to `infra/preview/config.local.json` **only if absent**; replace placeholders.
3. Set public test-service inputs: Google Cloud Storage buckets, OAuth client, mail sender, OCR and LLM settings.
4. Add runtime secrets and export management access from the tables below.
5. Back up `CASHUS_PREVIEW_STATE_KEY` outside the app secret scope; use at least 32 random characters.

- Config: ignored local file; never force-add
- Pins: [versions](../../infra/preview/versions.tf), [checksums](../../infra/preview/.terraform.lock.hcl)
- Google account: test buckets/OCR only; no production storage writes
- Infisical: one flat preview folder; no imports, duplicate names or required `PREVIEW_` prefix
- Local tools: `/usr/bin/python3` for working TLS; `/usr/bin/openssl` for HTTPS tests

### Store runtime secrets in Infisical

| Purpose | Keys |
| --- | --- |
| Mail and OAuth | `MAIL_API_KEY`, `OAUTH_GOOGLE_CLIENT_SECRET` |
| Google storage and OCR | `GOOGLE_SERVICE_ACCOUNT` |
| LLM and tracing | `LLM_API_KEY`, `LANGFUSE_SECRET_KEY` |
| Payment and database | Sandbox `PAYMENT_SERVER_KEY`, approved inherited `DB_PASSWORD` |
| Optional feature flags | `FLAG_CLIENT_KEY` |

- Payment key: required even with purchases disabled
- Discovery: names only; Dokploy resolves runtime references
- Never store management credentials, other production secrets or generated PR settings here

### Export management access locally

| Service | Environment variables |
| --- | --- |
| Dokploy | `DOKPLOY_HOST`, `DOKPLOY_TOKEN`; optional paired `CF_CLIENT_ID` / `CF_CLIENT_SECRET` |
| Infisical, Neon, Vercel | `INFISICAL_TOKEN`, `NEON_API_KEY`, `VERCEL_API_TOKEN` |
| Cloudflare DNS | `CLOUDFLARE_API_TOKEN`: Zone Read and DNS Edit for the preview zone |
| R2 state | `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`: bucket Object Read/Write, including locks |
| State encryption | `CASHUS_PREVIEW_STATE_KEY`: same recovery key for CI and manual runs |

- Never copy management access into PR code, containers, state, plans, logs or commits
- Local PR commands: export `GITHUB_TOKEN` with metadata/PR access; add Actions write for `discover --dispatch`

### Complete owner-managed setup

1. Narrow production cookies; handle old cookies. Keep preview access gates off except app authentication.
2. Register and verify the base domain on the permanent Vercel project.
3. Create permanent branch `cashus-preview-alias/routing` with `git.deploymentEnabled=false` in `frontend/vercel.json` from its first commit.
4. Never build, merge or delete that routing branch; keep it separate from application source branches.
5. Register each exact Google callback: `https://pr-123.cashus.online/auth/google/callback`; no wildcard support.

## Configure automatic previews

1. Merge trusted code to `main`; reapply older manual previews to add cleanup barriers.
2. Set repository variables: `PREVIEW_CONFIG_JSON` from the trusted local config; `DOKPLOY_HOST` from management setup.
3. Add management secrets from the table above, excluding `DOKPLOY_HOST`; use the existing backend and encryption key.
4. Allow PR comments, collaborator-permission reads and discovery-job Actions writes; allow Dokploy queue/task reads and app stop/deploy operations.
5. Open **Actions → PR previews → Run workflow** on `main`; enter a PR number and keep **dry_run** enabled first.

- Built-in `GITHUB_TOKEN`; no personal token or first-deployment approval
- Never execute PR infrastructure code, download PR artifacts, or upload/cache credentials, `.preview/`, state or plans

| PR event | Action |
| --- | --- |
| Ready, same-repository, human author with write/maintain/admin access | Create or update preview |
| Fork, bot, Dependabot or unauthorized author | No deployment |
| Initial draft / return to draft | No creation / retain resources and stop updates |
| Push / ready again | Build branch HEAD; preserve database, NATS data and domains |
| Close or merge | Stop app access, then destroy owned resources |

- Hourly reconciliation; no capacity cap, idle expiry or reset; cleanup-only leaves open PRs unchanged
- Per-PR serialization without active cancellation; native R2 locking also covers manual writers
- Current status, permissions, branch and head: recheck at execution boundaries
- One bot comment: URLs, requested versus observed revisions, components, migration and app readiness

## Inspect or reconcile a PR

- Run from the trusted repository root
- Example PR: `123`; replace with the actual PR number
- `--dry-run`: API/state reads only; no infrastructure or comment changes

```sh
config=infra/preview/config.local.json
pr=123

/usr/bin/python3 scripts/preview_pr.py discover --config "$config" --dry-run
/usr/bin/python3 scripts/preview_pr.py reconcile \
  --config "$config" --pr "$pr" --dry-run
```

- Reconcile ready PRs: omit `--dry-run`
- Remove verified closed-PR resources only:

```sh
/usr/bin/python3 scripts/preview_pr.py reconcile \
  --config "$config" --pr "$pr" --cleanup-only
```

## Run the manual lifecycle

- Obtain approval for the target PR and shared-service use before mutation
- `plan`: writes a remote lock; read-only cloud approval is insufficient
- Set `TOFU` if the pinned binary is outside `PATH`; unset `TF_LOG*`

1. Check inputs and prepare branch/head metadata:

   ```sh
   /usr/bin/python3 scripts/preview.py check --config "$config"
   branch=feature/example
   requested_sha=your_full_40_character_sha
   ```

2. Replace `requested_sha` with the full lowercase Git SHA; inspect the plan:

   ```sh
   /usr/bin/python3 scripts/preview.py plan --config "$config" \
     --pr "$pr" --branch "$branch" --requested-sha "$requested_sha"
   ```

3. Apply approved changes:

   ```sh
   /usr/bin/python3 scripts/preview.py apply --config "$config" \
     --pr "$pr" --branch "$branch" --requested-sha "$requested_sha" \
     --confirm-pr "$pr"
   ```

4. Retry a failed backend build or migrator: repeat `apply` with `--redeploy`; no resource replacement or data reset.
5. Destroy approved PR resources, including after source-branch deletion:

   ```sh
   /usr/bin/python3 scripts/preview.py destroy \
     --config "$config" --pr "$pr" --confirm-pr "$pr"
   ```

## Preserve runtime and state boundaries

| Area | Rule |
| --- | --- |
| Merge order | Allowlisted public defaults/config → preview secret references → generated DB/NATS endpoints, URLs, cookies and signing keys |
| Disabled integrations | Payments, Turnstile, push, OpenTelemetry; copied subscriptions remain unchanged |
| Migration | API/worker start in parallel; possible old/missing schema; no automatic rollback |
| Readiness | Green domains/deployments are insufficient; unknown migration association stays unknown |
| State | `previews/pr-123/terraform.tfstate` + `.tflock`; encrypted state/plans; same bucket/key/encryption key across machines |

- Keep production/permanent resources, shared test services, routing branch and native Vercel deployments outside PR state
- Never reset data or remove retained state to retry; never create another state owner or discard unverified cleanup backups
- NATS: private network and storage; no public messaging/monitoring ports; verify actual isolation
- Domains: `pr-123.cashus.online`, `api-pr-123.cashus.online`; API DNS proxied, frontend direct; explicit aliases, replacement readiness before old-deployment removal
- `CASHUS_MANAGED_PREVIEW=true`: managed deployments only, never project-wide; ownership/guards: [resources](../../infra/preview/main.tf), [CLI](../../scripts/preview.py)

## Recover failed operations

1. Stop retries; wait for remote builds to finish. Inspect existing state and remote ownership.
2. Preserve private recovery output: `.preview/pr-123/recovery-*.log` (`0600`, parent `0700`); never upload or paste it.
3. Recover from `errored.tfstate`, encrypted backups, or the `state` field of the `Emergency state dump` event, with approval.
4. Verify backend, encryption key, lineage, serial and resource ownership; recover under the native lock, without force-pushing state.
5. After verified recovery, archive logs privately and remove `cashus-preview:recovery-required` from the bot comment; reconcile again.

| Condition | Required action |
| --- | --- |
| Recovery marker | Saved before mutation; later runs block if interruption, state-write failure or failed final reporting leaves it |
| Hosted runner lost | Treat missing local logs as no evidence of successful persistence; inspect remote state |
| Stale lock | Prove no CI/manual writer remains before approved `tofu force-unlock`; never delete lock objects manually |
| Lost encryption key | Recover the key/backup; stop mutations. Keep the old key during an approved rotation |
| Provider created an object without saving its ID | Verify ownership; import into existing state if supported. Failed/canceled Vercel deployments require approved manual cleanup |

## Verify cleanup and live behavior

1. Wait for owned queued/running builds; never kill shared host builds.
2. Back up encrypted state under `previews/pr-123/backups/` before destruction; verify restoration/decryption.
3. Stop backend apps; verify service IDs, zero replicas and terminal tasks before deleting apps.
4. Recheck PR closure under the state lock before database deletion; never rotate/drop the shared production role.
5. Inspect Docker services, network and volume even after a green destroy; retain state/backups through verification.

- Dokploy may hide runtime deletion errors; successful destroy does not prove complete removal
- Reopen: stop remaining destruction and restore apps against retained data; no atomic transaction across GitHub and providers
- Orphan volumes: match the full owner-suffixed name to state and prove no service uses it; never prune by prefix alone

| Live check | Evidence to collect |
| --- | --- |
| Two previews | Distinct DB hosts, private NATS networks/messages/volumes; persistent markers across updates |
| App access | HTTPS, CORS, cookies, login, exact OAuth callbacks, disabled push and test-service permissions |
| Domain ownership | Two PRs on one branch retain aliases through source/native/production builds |
| State safety | CI/manual lock contention, stale-lock recovery, encrypted state/plan, backup restore, wrong-key refusal |
| Failure recovery | Partial create/deploy/destroy retries; actual migrator exit; only owned resources removed; shared resources unchanged |

## Run offline checks

```sh
make test-scripts PYTHON=/usr/bin/python3
make test-preview
make test PYTHON=/usr/bin/python3
```
