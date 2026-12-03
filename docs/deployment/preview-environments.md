# Manage PR previews

Use this guide to configure automatic previews, run the manual lifecycle, and recover failed operations. This replaces the removed Railway workflow and setup wizard.

GitHub Actions and operators execute trusted infrastructure code. Dokploy and Vercel build the PR source branch remotely. Neither uses PR infrastructure code.

## Current status

Local CLI/HTTPS tests and mocked OpenTofu plans cover configuration boundaries,
merge order, private-network settings, finite migrator settings, and retry guards.
They do not prove a live create/update/destroy cycle. The owner confirmed that manual lifecycle acceptance passed before CASH-36 implementation. The checklist below records the original manual checks, not new automatic-workflow test evidence. Automatic workflow dispatch, credentials and race handling still need live verification.

Read-only setup checks found Dokploy v0.31.4, the Cashus Neon/Vercel projects,
the configured preview Infisical scope with a project-wide assignment, configured
secret names with values hidden, and the configured R2 state bucket.
The authenticated local proxy has passed a read-only call to the installed server.
The owner handles production cookie changes. Existing parent-domain cookies remain
a risk until cleared or expired. No tooling here changes production settings.

## Permanent inputs and ownership

The existing Dokploy project/GitHub connection/secrets provider, Neon project and
production parent, Vercel project/base-domain registration, Cloudflare zone, and
R2 bucket stay outside PR state. The committed example contains placeholders,
not account IDs, resource names or ingress addresses. Keep real values only in
ignored `infra/preview/config.local.json`; never force-add that file. Do not import
permanent resources. Test buckets and external accounts also stay owner-managed.

Each PR uses `s3://<state_bucket>/previews/pr-N/terraform.tfstate` and its
native `.tflock` object. Keep this bucket/key mapping unchanged across machines.
There are no OpenTofu workspaces or state deletion/reset commands. Never copy an
existing PR into a fresh backend or remove a retained resource from state to retry.

OpenTofu owns the branch/endpoint, environment, private overlay, apps, mounts,
API route, individual DNS records, frontend deployment/domain/alias, and signing
keys. Names and retained resources do not depend on source revision.

### Provider exceptions

1. **Cloudflare Access headers:** `scripts/preview.py` runs an authenticated,
   short-lived loopback proxy. The Dokploy provider cannot send these headers.
   The proxy checks a separate random client key, adds real management headers
   only upstream, verifies TLS, blocks redirects, limits request size, and logs
   no request/response data. It uses the existing curl transport: the installed
   Access endpoint rejects urllib requests. This proxy owns no cloud resources.
2. **NATS start:** `terraform_data.nats_start` tracks the app/mount/config trigger.
   It submits NATS with a unique deployment title after the mount exists. That
   deployment must finish before an owned running Swarm task/container passes
   the JetStream health check. Empty or `NOT_FOUND` task/container results cause
   another poll; malformed responses and ownership mismatches stop the operation.
   Retries reuse the application. This is not a migration/release coordinator. No public NATS or
   monitoring ports exist.
3. **Explicit backend retry:** Dokploy can save app settings after a failed build,
   then skip redeployment on an unchanged reapply. `apply --redeploy` creates a
   nonce-tracked `terraform_data.backend_retry` operation under the same state
   lock. It checks all three owned app IDs, environment, roles and branch before
   submitting their deploy requests together. It replaces no apps or storage.
   Submission is not build/process success; inspect actual results before retry.
4. **NATS volume:** the Dokploy provider manages the mount record but has no
   named-volume resource. `terraform_data.nats_volume` records the unique volume
   name before mounting it. Docker creates the volume at deployment. Its destroy
   provisioner checks the PR ownership name and removes only that volume after
   dependent apps/mounts are removed. Failed cleanup keeps the state entry. A
   missing volume is a no-op. Do not prune volumes globally.
5. **Frontend TLS readiness**: domain ownership verification can finish before certificate issuance. `terraform_data.frontend_tls_ready` waits up to five minutes for a valid TLS/SNI handshake before alias assignment. It sends no HTTP request or credentials. Timeout retains state for an explicit retry.

The pinned Dokploy delete API can swallow runtime-service cleanup errors. A
successful OpenTofu destroy is not proof that every Docker object vanished.
Inspect the owned services, network and volume before closing acceptance. Keep
state and an encrypted pre-destroy backup through verification.

If a provider creates an object but fails before saving its ID, verify its exact PR owner. Import it into existing state if the resource supports import. The pinned Vercel deployment resource cannot import failed or canceled builds; record their IDs for approved manual cleanup. Never create a second state owner or import a permanent resource.

## Install and configure

Use Python 3.12+, curl, Git and OpenTofu **1.12.12**. Local HTTPS tests also use
`/usr/bin/openssl`. Verify the OpenTofu release checksum before installation.
The committed `.terraform.lock.hcl` pins Dokploy 1.12.0, Neon 0.18.0, Vercel 5.9.1,
Cloudflare 5.9.0 and Random 3.7.2. Vercel's OpenTofu registry entry supplied no GPG
key during installation; the lockfile records its release checksums.

1. Copy `infra/preview/config.example.json` to `infra/preview/config.local.json`
   only if the local file does not exist. Replace the deployment placeholders and
   sample Infisical URL with your actual inputs. Keep existing local settings.
   Replace the test-service `REPLACE` values with public test-service settings.
   Use GCS bucket names, not an S3 endpoint. The Google account also needs OCR
   permissions and must not grant production storage writes. Check permanent IDs
   and the Dokploy ingress IP against the intended account.
2. Keep secret values in the preview Infisical scope: `MAIL_API_KEY`,
   `OAUTH_GOOGLE_CLIENT_SECRET`, `GOOGLE_SERVICE_ACCOUNT`, `LLM_API_KEY`,
   `LANGFUSE_SECRET_KEY`, `PAYMENT_SERVER_KEY`, `DB_PASSWORD`;
   `FLAG_CLIENT_KEY` is optional. Use test credentials, a sandbox payment key,
   and the explicitly approved inherited DB password. The backend still requires
   a payment key when purchases are disabled. Discovery requests names only;
   Dokploy resolves the required values at deploy time.
3. Export management access in the trusted operator environment only:
   `DOKPLOY_HOST`, `DOKPLOY_TOKEN`, optional paired `CF_CLIENT_ID`/`CF_CLIENT_SECRET`,
   `INFISICAL_TOKEN`, `NEON_API_KEY`, `VERCEL_API_TOKEN`, `CLOUDFLARE_API_TOKEN`,
   `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `CASHUS_PREVIEW_STATE_KEY`.
   Use a random state passphrase with at least 32 characters. Store a recoverable
   copy outside the app secret scope before the first apply. Both CI and manual
   operators must use the same backend and recovery key. Never put these in PR
   code, app environment maps, terminal output, plans, or committed files.

   Grant the Cloudflare API token Zone DNS Edit and Zone Read for the preview zone. Scope R2 S3 Object Read & Write to the state bucket, including lock files.
4. In owner-managed setup, narrow production cookies so they do not cover preview
   hosts and handle old parent-domain cookies. Keep public preview protection off:
   app authentication is the only access gate. Reconciliation does not change
   production Git or native-preview settings.

   Keep the base domain registered and verified on the permanent Vercel project. Create the permanent `cashus-preview-alias/routing` branch with `git.deploymentEnabled` set to `false` in its `frontend/vercel.json` from its first commit. Never build it, merge it into app branches, or remove it during PR cleanup.

   PR project domains track only that non-deploying branch so Vercel manages their TLS certificates. Explicit per-PR aliases select the actual deployments; native builds from source or production branches must not retarget them. Native deployments remain Vercel-owned and outside per-PR cleanup.

   The CLI fetches the routing branch and checks that Git deployments remain disabled before preflight completes. It rejects the `cashus-preview-alias/` namespace as an app source. Verify alias ownership and domain branch tracking on the real account.
5. Register the exact Google callback for each test preview:
   `https://pr-N.cashus.online/auth/google/callback`. Google does not support
   wildcard redirect URIs. The tooling generates URLs but does not manage Google
   client registration.

Turnstile and push need no preview keys. The generated configuration leaves
`AUTH_TURNSTILE_SECRET_KEY`, all three `PUSH_VAPID_*` fields,
`VITE_TURNSTILE_SITE_KEY` and `VITE_VAPID_PUBLIC_KEY` empty. This overrides shared
or inherited values, uses the backend's existing disabled paths, and hides the
frontend controls. Legacy local Turnstile/VAPID entries are ignored. Copied push
subscriptions are not cleared. Production settings stay unchanged.

Do not put generated URLs, DB hosts, NATS credentials, cookie settings, or signing
keys in the shared scope. Required private values remain runtime references;
generated settings win over shared overrides. Infisical discovery never requests
secret values, including public VAPID material. No `PREVIEW_` prefix is needed.
Use one flat folder without imports; duplicate names fail closed.

## Configuration boundary

Merge order is: explicitly allowlisted public production defaults and public
preview config, then references for **all** preview-scope keys, then generated PR
values. Only runtime tuning/issuer/timeout/state-store defaults may come from
production. The CLI resolves their project/environment references outside state,
checks that purchases remain disabled, and discards all other production values.
No production application/environment data source enters OpenTofu state.

Generated settings include DB/NATS endpoints, URLs, secure API-host-scoped cookies,
independent auth/admin keys, disabled payments, sandbox payments, disabled
Turnstile, disabled push and disabled OpenTelemetry. The migrator gets DB/migration
config only.
Public frontend values use Vercel's per-deployment build environment; `VITE_*`
values are not secrets.

Managed deployments set `CASHUS_MANAGED_PREVIEW=true` to bypass the frontend-only diff skip. Native builds keep their existing diff check. Keep this flag out of project/shared environments.

Vercel supplies the current CNAME target through its registered base-domain config.
The PR owns its DNS records, project domain and alias, never the parent registration or permanent routing branch. API DNS uses the Cloudflare proxy to match production ingress; the frontend CNAME stays DNS-only.

Preflight checks names and configuration, not private values, provider delivery
restrictions or GCS IAM grants. Missing required secret names fail before
deployment. Actual credential permissions and required provider values still need
the live checks below. Keep the preview scope limited to test values.

## Configure automatic previews

The owner confirmed the manual lifecycle gate before enabling this workflow. Configure repository inputs after merging the trusted code to `main`. No first-deployment approval or protected GitHub environment applies.

1. Set repository variable `PREVIEW_CONFIG_JSON` to your existing trusted `config.local.json` content. Set `DOKPLOY_HOST` as a repository variable. Do not put credentials in either value.
2. Add the management secrets from installation step 3 as repository secrets with those exact names. `DOKPLOY_HOST` stays a variable; `CF_CLIENT_ID` and `CF_CLIENT_SECRET` remain optional and paired. Use the same R2 bucket, state key and state-encryption passphrase as manual runs. The workflow supplies its own `GITHUB_TOKEN`; do not add a personal token.
3. Allow Actions read/write access to PR comments and collaborator permission metadata. The discovery job also needs Actions write access to dispatch reconciliation jobs. Dokploy access must include deployment queue reads, deployment/task inspection and app stop/deploy permissions. Do not grant these credentials to app containers.
4. Open **Actions → PR previews → Run workflow** on `main`. Enter one PR number and leave **dry_run** enabled. Inspect its current action and state resource addresses before running without dry-run.
5. Keep automatic previews on trusted GitHub-hosted runners. Do not add a step that checks out PR code, runs PR scripts, downloads PR artifacts, or caches credentials/state. Never upload `.preview/`, saved plans or raw recovery logs as workflow artifacts.

### Eligibility and trust

Same-repository PRs from human authors with current write, maintain or admin permission qualify. These rules control their previews:

- Forks and bots, including Dependabot, do not qualify
- An initial draft never creates a preview
- Returning to draft retains data and stops further deployments
- Ready-for-review and later pushes resume branch-HEAD builds
- Closure or merge starts cleanup; no capacity cap, idle expiry or reset command applies

Eligible authors can run arbitrary application code against copied production data and preview credentials, including the shared production DB password. This is a trust decision, not production credential isolation.

### Reconciliation and status

The workflow handles opened, synchronize, reopened, ready-for-review, converted-to-draft and closed events. Each PR has a concurrency group with `cancel-in-progress: false`; pending jobs may coalesce, but active changes continue. Different PRs can run independently, while native R2 locking protects CI and manual state writes.

Every run resolves current PR status, author permission, branch and head again. It rechecks after planning, before applying, after deployment and before final reporting. Hourly discovery pages through retained R2 state keys and open PRs, dispatching one job per PR without a size-limited matrix. Cleanup-only mode leaves every open PR unchanged, regardless of age.

Each PR has one bot-owned status comment. It separates requested metadata from observed revisions and reports components, migration, frontend HTTPS and API readiness. Backend revisions remain unknown when the platform does not expose them.

A completed migrator task is task evidence only: without release association, completion for the requested release remains unknown. Neither allocated domains nor green deployment records produce a ready claim. API and worker deployment never wait for migration success.

### Cleanup order

Destruction uses trusted `main` and existing state, even after source-branch deletion. It never drops or rotates the shared DB role. Cleanup follows this order:

1. Wait for owned queued/running builds. Never kill a shared host build process.
2. Back up encrypted state under `previews/pr-N/backups/`.
3. Resolve service IDs from owned tasks, stop backend apps, and verify zero replicas plus terminal tasks before deleting apps.
4. Recheck PR closure before deleting the database while OpenTofu holds its state lock.

A reopen stops the remaining destroy and lets the next reconciliation restore apps against retained data. GitHub status and cloud mutations do not share a transaction: a change after the last check cannot cancel an accepted operation.

Partial creates before the access barrier use verified app identities from existing state. The database barrier protects backend apps created by this version. Reapply older manual previews with trusted code before enabling automatic cleanup; they lack these barriers.

Dokploy can hide runtime deletion errors, so a green OpenTofu destroy reports runtime removal as unverified. Inspect Docker services, networks and volumes using the retained encrypted backup before closing cleanup acceptance. With approval, recover/import a verified orphan into the existing state if deletion lost its record. Never create a second state owner or prune by prefix alone.

### Recover an interrupted run

Before mutation, the workflow saves a `cashus-preview:recovery-required` marker in the bot comment. A finished operation clears it when state is safe to retry. A state-write failure, interruption or failed final comment leaves the barrier, so later runs refuse further mutation.

Recover before removing that marker:

1. Wait for remote builds to finish. Inspect the failed run and native state lock.
2. Use dry-run to inspect existing state and verify remote resource ownership.
3. Recover and verify encrypted state from the backend backup or approved imports if the previous write failed.
4. Remove the hidden marker only after verification, then reconcile again. Do not delete the comment as a retry method.

GitHub-hosted runners are temporary; their private recovery files do not survive runner removal. A missing local file does not prove that the previous state write succeeded.

Run these commands from trusted `main` to inspect or reconcile without dispatching GitHub jobs:

```sh
/usr/bin/python3 scripts/preview_pr.py discover \
  --config infra/preview/config.local.json --dry-run

/usr/bin/python3 scripts/preview_pr.py reconcile \
  --config infra/preview/config.local.json --pr 123 --dry-run

/usr/bin/python3 scripts/preview_pr.py reconcile \
  --config infra/preview/config.local.json --pr 123 --cleanup-only
```

Export `GITHUB_TOKEN` with repository metadata/PR access for local use. Omit `--cleanup-only` to reconcile a ready PR. Dry-run reads API/state metadata and prints checked resource addresses; it changes neither infrastructure nor comments. `discover --dispatch` requires Actions write access and the workflow on `main`.

## Commands

Run from the trusted repo root with the config and credentials above. Use
`/usr/bin/python3` on the current machine; its default pyenv Python has broken TLS.
Set `TOFU` if the pinned binary is not on PATH.

```sh
/usr/bin/python3 scripts/preview.py check --config infra/preview/config.local.json

/usr/bin/python3 scripts/preview.py plan --config infra/preview/config.local.json \
  --pr 123 --branch feature/example --requested-sha FULL_40_CHARACTER_SHA

/usr/bin/python3 scripts/preview.py apply --config infra/preview/config.local.json \
  --pr 123 --branch feature/example --requested-sha FULL_40_CHARACTER_SHA --confirm-pr 123

# After a failed build/process, explicitly retry the same branch/revision.
# This submits all three backend deployments again without replacing resources.
/usr/bin/python3 scripts/preview.py apply --config infra/preview/config.local.json \
  --pr 123 --branch feature/example --requested-sha FULL_40_CHARACTER_SHA --confirm-pr 123 --redeploy

# Works after source-branch deletion and without Infisical discovery.
/usr/bin/python3 scripts/preview.py destroy --config infra/preview/config.local.json \
  --pr 123 --confirm-pr 123
```

`123` is an example PR number, not CASH-35's issue number. Obtain approval for the
actual disposable PR targets and shared-host use before any mutation. Plan also
writes a transient remote lock; read-only cloud approval does not authorize it.
The CLI prints resource actions, never raw plans/provider errors. It blocks `TF_LOG`, removes inherited `TF_CLI_ARGS` and command-specific variants, and never disables locking. Each run initializes its own temporary `TF_DATA_DIR`; the remote lock protects state writes, with a 60-second wait.

Failure messages add only known resource addresses, Dokploy HTTP status codes, and allowlisted Vercel create-error codes. Unknown formats use the fixed withheld-output message. Summaries, details, URLs, IDs and unknown codes stay hidden. These fields do not prove remote resource or saved-state status.

State and saved plans enforce native AES-GCM encryption; the key is not a variable or backend credential. Private temporary input files contain public settings/references only. Ordinary failures keep captured output in memory; state-write failures keep private recovery output as described below.

An ordinary same-revision reapply should have no deploy changes, but it does not
retry a build that failed after Dokploy saved its settings. Use `--redeploy` for
that explicit recovery, or to retry a failed migrator process. Each request gets a
new operation nonce; a later ordinary apply may remove that retry marker without
redeploying apps. A new requested SHA changes build metadata and requests new
**branch HEAD** builds. It does not pin checkout:
component builds can resolve different commits. Backend observed revisions and
migration exit remain unknown in output, not equal to requested SHA by assumption.
All three backend apps depend on DB/messaging setup, not each other. API/worker
can start before migration completes or after it fails. Use compatible schema
changes, explicit retry, or a compatible application rollback. No down migration
or automatic database rollback runs.

The Vercel provider waits for build completion. Replacement uses
`create_before_destroy`: keep the old deployment through replacement readiness,
move the alias, then remove the old owned deployment. A failed replacement must
leave the previous frontend available; verify this against the real account.

## Recovery and state safety

A failed operation can leave remote state incomplete if the final write fails. Remote builds can continue when the CLI stops. Inspect the server and current state before retry; never reset state to retry.

For a state-write failure, the CLI saves captured recovery output in `.preview/pr-N/recovery-*.log` with mode `0600`. The PR directory uses mode `0700`; run-directory cleanup leaves the recovery file intact. This file can contain secrets and OpenTofu’s emitted emergency state: never upload it or paste its contents into logs. In JSON UI output, the emergency state is the `state` object in the `Emergency state dump` log event.

**Do not retry apply or destroy until state recovery is complete.** Check OpenTofu’s `errored.tfstate` backup or extract its emergency JSON privately from the recovery file. With approval, initialize a fresh private `TF_DATA_DIR` using the same R2 bucket/key and encryption key, then verify lineage, serial and resource ownership before recovery under the native lock. Do not force-push state or create a second state owner.

The update guard rejects deletion/replacement of retained DB, NATS, network and other resources. Only frontend deployments, NATS-start triggers, frontend TLS-readiness markers and explicit backend-retry markers may replace during updates.

Find orphaned preview volumes by the `cashus-pr-N-` prefix, with `N` set to the PR number. Before removal, match the full owner-suffixed name against retained PR state and confirm no running service uses it. A prefix match alone does not prove ownership; remove only the confirmed PR volume with approval, never prune globally.

Back up the encrypted R2 object before destruction and test restoration/decryption
with the recovery key. Keep closed-PR state until cleanup is verified. No bucket
lifecycle expiry or state deletion is configured. Key loss makes encrypted state
and plans unreadable: stop mutations and recover the key/backup, not a new state.
Key rotation needs an approved old/new-key transition; do not discard the old key.

A crashed process can leave a lock. Verify that no CI/manual writer remains before
an operator uses `tofu force-unlock` with the recorded lock ID and the same backend.
Never delete lock objects by hand while a writer may run. GitHub concurrency is not
a substitute for the S3 conditional-write lock.

## Original manual acceptance checklist

- [ ] Approve two disposable PR targets and the non-production shared-service use.
  Create, same-revision reapply, update, induced failure/retry, and destroy both.
  Check actual no-restart migrator task exit separately from deployment status.
- [ ] Prove separate DB branches/hosts and NATS networks, authenticated messages
  and volumes. Write markers through the apps/NATS, update both, and confirm data,
  streams and stable domains remain. Inspect actual network membership; test that
  one PR cannot access the other's NATS credentials/messages. Test storage cleanup.
- [ ] Verify production cookie scope and old-cookie handling, HTTPS, explicit
  CORS, password login, exact registered OAuth callbacks and frontend build URLs.
  Verify push stays off in the frontend and backend, and check test-service
  permissions, including GCS/OCR. Check that two PRs on the same source branch
  keep their own aliases through either build and through a production/native
  Vercel build.
- [ ] Prove R2 lock contention between two operator processes and CI/manual clients
  on the same isolated test key. Verify stale-lock recovery, encrypted state/plan
  bytes, backup restore/decryption, and refusal with a wrong/missing recovery key.
- [ ] Induce partial apply/deploy/destroy failures. Retry the same state, reconcile
  any provider-create/state-write gap by verified import, and check that cleanup
  removes only owned PR resources. Inspect Docker services/network/volume even
  when the delete API reports success. Keep shared buckets/accounts and their
  contents unchanged; retain state until the full check passes.

## Accepted risks

Previews are public and contain unchanged production financial, identity,
session, token, OAuth and push-subscription data. App login/authorization is the
only gate. The inherited DB role/password may also access live production if
reachable. Distinct hosts do not provide credential isolation. Cleanup never
rotates/drops that role or changes production configuration.

Test mail keys do not prove real-recipient isolation. Mail recipients stay
unchanged. This setup disables web push through empty credentials; verify the
deployed configuration. Shared test assets can affect other previews; shared
OCR/LLM/Langfuse use can incur charges. No per-PR quotas/accounts, asset copies,
new delivery-control flags or access gate were added.

## Offline checks

```sh
make test-scripts PYTHON=/usr/bin/python3
make test-preview TOFU=/path/to/tofu
make test PYTHON=/usr/bin/python3
```

Mocked plans and fake HTTPS servers make no cloud changes. They are not live
integration or state-locking evidence.
