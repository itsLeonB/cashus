# Access previews locally

- Scope: operator access, inspection, manual changes and recovery
- Automatic preview behavior: [PR previews](preview-environments.md)
- Production/shared resources: never import, change or delete through preview state

## Prepare local access

1. Use trusted infrastructure code; never execute unreviewed PR scripts with management credentials.
2. Run `make setup-python` online; install curl and Git. Install OpenTofu 1.12.12 at `.tools/bin/tofu`; verify its release checksum.
3. Obtain the existing public preview config; save it as ignored `infra/preview/config.local.json` without overwriting working settings.
4. Export the credentials below; reuse the existing backend and state-encryption key.
5. Keep a recovery copy of that key outside the app secret scope; never replace it to retry.

- Config fields: [example](../../infra/preview/config.example.json); real values: local file only, never force-add
- Provider pins: [versions](../../infra/preview/versions.tf), [checksums](../../infra/preview/.terraform.lock.hcl)
- Existing runtime secrets: preview Infisical scope; discovery reads names only, Dokploy resolves references
- Python setup and pins: [root tooling](../../README.md#root-level-tooling); `/usr/bin/openssl` for HTTPS tests
- For any other OpenTofu location, export `TOFU` with its absolute path; unset `TF_LOG*`

| Service | Environment variables |
| --- | --- |
| Dokploy | `DOKPLOY_HOST`, `DOKPLOY_TOKEN`; optional paired `CF_CLIENT_ID` / `CF_CLIENT_SECRET` |
| Infisical, Neon, Vercel | `INFISICAL_TOKEN`, `NEON_API_KEY`, `VERCEL_API_TOKEN` |
| Cloudflare DNS | `CLOUDFLARE_API_TOKEN`: Zone Read and DNS Edit for the preview zone |
| R2 state | `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`: bucket Object Read/Write, including locks |
| Encryption | `CASHUS_PREVIEW_STATE_KEY`: existing passphrase, at least 32 characters |

- PR inspection commands: also export `GITHUB_TOKEN` with repository metadata/PR access
- Never copy management credentials into PR code, containers, state, plans, logs or commits

## Use Google sign-in

- Register each new preview’s exact callback, for example `https://pr-123.cashus.online/auth/google/callback`; no wildcards
- Preview creation does not register Google callbacks; existing registered URLs need no change

## Inspect without changes

- Run from the trusted repository root
- Example PR: `123`; replace with the actual PR number
- `--dry-run`: API/state reads only; no infrastructure or comment changes

```sh
config=infra/preview/config.local.json
pr=123

scripts/python.sh scripts/preview_pr.py discover --config "$config" --dry-run
scripts/python.sh scripts/preview_pr.py reconcile \
  --config "$config" --pr "$pr" --dry-run
```

## Run the manual lifecycle

- Obtain approval for the target PR and shared-service use before mutation
- `plan`: writes a remote lock; read-only cloud approval is insufficient
- Builds: branch HEAD, not SHA-pinned; components may resolve different commits

1. Check access and prepare branch/head metadata:

   ```sh
   scripts/python.sh scripts/preview.py check --config "$config"
   branch=feature/example
   requested_sha=your_full_40_character_sha
   ```

2. Replace `requested_sha` with the full lowercase Git SHA; inspect the plan:

   ```sh
   scripts/python.sh scripts/preview.py plan --config "$config" \
     --pr "$pr" --branch "$branch" --requested-sha "$requested_sha"
   ```

3. Apply approved changes:

   ```sh
   scripts/python.sh scripts/preview.py apply --config "$config" \
     --pr "$pr" --branch "$branch" --requested-sha "$requested_sha" \
     --confirm-pr "$pr"
   ```

4. Retry a failed backend build or migrator: repeat `apply` with `--redeploy`; no resource replacement or data reset.
5. Destroy approved PR resources, including after source-branch deletion:

   ```sh
   scripts/python.sh scripts/preview.py destroy \
     --config "$config" --pr "$pr" --confirm-pr "$pr"
   ```

- Missing closure guard after partial destroy: use [partial-cleanup recovery](#retry-a-partial-cleanup) instead of repeating `preview.py destroy`.

## Keep state and data safe

- State: `previews/pr-123/terraform.tfstate` + `.tflock`; encrypted state/plans; same bucket/key/encryption key across machines
- Never reset data or remove retained state to retry; never create another state owner
- Keep production/permanent resources, shared test services, routing branch and native Vercel deployments outside preview state
- API/worker may start against an old or missing schema; no migration-success gate or automatic database rollback
- Readiness: verify app checks and actual migrator exit; green builds/domains alone are insufficient

## Recover failed operations

1. Stop retries; wait for remote builds to finish. Inspect existing state and remote ownership.
2. Preserve private recovery output: `.preview/pr-123/recovery-*.log` (`0600`, parent `0700`); never upload or paste it.
3. Recover from `errored.tfstate`, encrypted backups, or the `state` field of the `Emergency state dump` event, with approval.
4. Verify backend, encryption key, lineage, serial and resource ownership; recover under the native lock, without force-pushing state.
5. After verified recovery, archive logs privately and remove `cashus-preview:recovery-required` from the bot comment; retry.

| Condition | Required action |
| --- | --- |
| Recovery marker | Stop mutations until verified recovery; never delete the comment to bypass it |
| Hosted runner lost | Missing local logs do not prove successful persistence; inspect remote state |
| Stale lock | Prove no writer remains before approved `tofu force-unlock`; never delete lock objects manually |
| Lost encryption key | Recover the key/backup; stop mutations. Keep the old key during an approved rotation |
| Unsaved resource ID | Verify ownership; import into existing state if supported. Failed/canceled Vercel deployments require approved manual cleanup |

## Retry a partial cleanup

- Use after partial destroy removes `terraform_data.database_guard` but leaves DB resources
- Requirements: closed GitHub PR; `preview.yml` on `main`; authenticated GitHub CLI with workflow-dispatch access
- Verify the workflow uses the same R2 account, bucket and encryption key as the failed manual run
- Recovery marker or state-write recovery output: complete [state recovery](#recover-failed-operations) first; never bypass it

```sh
gh workflow run preview.yml --repo github.com/itsLeonB/cashus --ref main \
  -f pr="${pr:?Set pr to the target PR number}" \
  -f cleanup_only=true -f dry_run=false
```

- Guard repair: metadata only, no DB replacement; the job then retries guarded cleanup in the existing state
- Open PR or different backend: stop and obtain an approved recovery path; do not bypass the guard

## Verify cleanup

1. Wait for owned queued/running builds; never kill shared host builds.
2. Back up encrypted state under `previews/pr-123/backups/`; verify restoration/decryption.
3. Verify stopped app access, service IDs, zero replicas and terminal tasks before database deletion.
4. Never rotate/drop the shared production role; inspect Docker services, network and volume even after a green destroy.
5. Retain state/backups until verification; match orphan volumes to full ownership records and prove no service uses them before removal.

- No global pruning or deletion by prefix alone
- Reopen: inspect remaining resources before recovery; no atomic transaction across GitHub and providers
- Actual DB/NATS isolation, TLS/auth, alias ownership, lock contention and failure recovery: verify on disposable previews

## Run local checks

Prepare the pinned Python runtime with `make setup-python` and OpenTofu 1.12.12 before running the script tests. Set `TOFU` to the pinned binary if needed. Both groups use local fixtures and synthetic credentials, without cloud access or downloads.

| Command | Use |
| --- | --- |
| `make test-scripts-fast` | CLI/API fixtures during edits; no OpenTofu needed |
| `make test-scripts-native` | Required encrypted local-state recovery and HCL checks; fails if OpenTofu is missing or has another version |
| `make test-scripts` | Full script verification: both groups; fast-only results do not count |

Run both groups before completion:

```sh
make test-scripts
```

`test_script_test_groups.py` injects a failing test into each group and checks that each returns failure. Check the missing-tool failure without changing safety settings:

```sh
make test-scripts-native TOFU=/missing/tofu
```

Add native tests to `scripts/test_preview_guard_recovery.py`, or list their test IDs in `scripts/run_script_tests.py`. The group tests check that fast and native tests cover the full suite without overlap. Neither group accepts skipped tests.

`make test-preview` also checks mock-provider plans; prepare its pinned providers before running offline. `make test` runs the app suites and both script groups.
