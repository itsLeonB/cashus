# Dokploy diagnostics

Use `scripts/dokploy_diagnostics.py` for read-only access and migrator checks,
and offline test payloads. It needs Python 3 and curl; no Python packages are required.

## Check access

From the repo root, after the user approves read-only access:

```sh
(
  set +x
  set -a
  . ./.envrc >/dev/null 2>&1 || exit 1
  set +a
  scripts/python.sh scripts/dokploy_diagnostics.py check
)
```

Required exports: `DOKPLOY_HOST` (HTTPS origin) and `DOKPLOY_TOKEN`. For Cloudflare
Access, also export both `CF_CLIENT_ID` and `CF_CLIENT_SECRET`.

The helper makes one `GET /api/project.all` request. It verifies the response
shape and reports only HTTP status, project count, a safe request ID if present,
and a failure category. It does not print project names, env values, raw bodies,
auth headers, or redirect targets. Headers go to curl through stdin, not command
arguments. Temporary responses stay in a private directory until the check ends.
It uses TLS verification, disables URL expansion, ignores user curl settings,
and follows no redirects.

A 403 with a Cloudflare server header alone does not identify the denial source.
The helper reports Access/challenge markers only when the body contains them;
otherwise it leaves the source unconfirmed. Use the request ID to inspect the
matching policy/log before retrying. A transport error does not prove an auth error.
A valid empty project list verifies the API response, not deploy permissions.

## Check the migrator

After the user approves read-only access, use the same exports as the access
check and select the intended application explicitly:

```sh
PYTHONDONTWRITEBYTECODE=1 scripts/python.sh scripts/dokploy_diagnostics.py migrator \
  --application-id MIGRATOR_APP_ID
```

The command reads the selected app, its runtime service, and up to ten task
records through GET requests only. It checks the saved restart policy **and the
actual Swarm policy**, configured/runtime replica counts, and the newest observed
task's actual state and numeric exit code. It resolves the service by the task's
service ID: Dokploy can give the image and service the same name, so name-based
Docker inspection can return the image instead. It verifies that task/service
identities match the selected app and forwards its server ID for remote reads. It does not read process logs, deploy, change settings, or
run SQL. API response files stay in private temporary directories and are removed
after each request; output excludes environment values and raw errors.

Exit 0 requires one configured replica, at most one runtime replica, both restart
conditions set to `none`, and a completed task with actual exit 0. Runtime replicas
0 means the service is stopped; the output still describes only the last observed
task. Exit 1 means a bad setting, incomplete/failed task, or an unknown result.
A green deployment record is never a substitute for process success.

Missing/expired task records, malformed metadata, API errors, or history above the
probe limit cannot establish success. The command makes no release-attempt mapping
claim: even a PASS is task evidence, not proof that a particular deployment or the
whole release succeeded. A later deploy can change the result. Each HTTP request
has a 20-second limit; checks stop on the first read failure.

If the runtime policy is `any`, even exit 0 permits a restart. After owner approval,
set the migrator's Restart Policy to `{"Condition":"none"}` in Dokploy and deploy
once to apply it. The diagnostic command itself never makes that change.

## Prepare a disposable test

This command only prints JSON. It makes no request and reads no credentials:

```sh
scripts/python.sh scripts/dokploy_diagnostics.py payload \
  --application-id DISPOSABLE_APP_ID --result success
```

Use `--result failure` for a failing process. The payload uses `sleep 15` for a
successful process and `false` for a failed process. These avoid shell quoting:
Dokploy v0.31.4 splits its string command on spaces. This does not test exit 17.
Limits use explicit units: 128 MiB as `134217728` bytes and 0.25 CPU as
`250000000` nanocpus. It selects a normal one-replica service with restart disabled,
not Swarm job mode; Dokploy v0.31.4 adds UpdateConfig, which Swarm jobs reject.

Before sending any mutation, get approval for the target and shared-host use.
Verify the application ID belongs to a disposable test with no secrets, mounts,
or public ports; the payload does not clear existing settings. Use version-matched
API routes. Record the actual process/task result for that attempt, not just green
deployment status. Keep created resource IDs for cleanup approval.

## Local checks

Run `make check` for the shared changed-path plan, including offline script tests and preview validation. CI uses the same plan. Script tests use fake responses and synthetic credentials in a loopback-only network namespace. Use `make test-scripts` to run that suite without network isolation for local diagnosis. See [root tooling prerequisites](../../README.md#root-level-tooling). Live API compatibility still needs an approved test.
