# Cashus

**Split Expenses, Track Debts, Never Forget.**

Cashus is a modern web application designed to make financial interactions with friends effortless — tracking who owes what for shared expenses, trips, and rent.

This is a monorepo containing:

- [`frontend/`](frontend/README.md) — React 19 + Vite SPA
- [`backend/`](backend/README.md) — Go API (Gin + GORM)

See each component's own README for its setup and development commands.

## Root-level tooling

Run `make check-plan` to see which checks your changes need. `scripts/checks.json` defines the commands and path rules for local checks, Git hooks, and continuous integration (CI).

| Command | Purpose |
| --- | --- |
| `make check-plan` | Show selected checks without running them |
| `make check-quick` | Check formatting, mechanical rules, and lint |
| `make check` | Run the full selected plan, including tests, builds, and security |
| `make install-git-hooks` | Install check-only pre-commit and full pre-push hooks |
| `make check CHECK_ARGS='--all'` | Run every check, regardless of changed paths |

Run `make setup-python` while online before checks. It installs uv from `.uv-version` into ignored `.tools/bin` and installs the managed Python patch from `.python-version`. `make check-python` checks the runtime and TLS support. The Python pin selects the [Python 3.12 security release](https://www.python.org/downloads/release/python-31213/); uv supplies its prebuilt runtime.

Use `scripts/python.sh scripts/your_script.py` for root Python scripts. Make, Git hooks, CI, child checks, and preview lifecycle hooks use this selector. It rejects other uv versions and never downloads Python or packages during normal commands. Missing tools fail with a setup command; host Python and `PYTHON` overrides cannot change the runtime. Standard-library scripts need no virtual environment or package install.

Other checks need the Go version from `backend/go.mod`, Bun, installed frontend dependencies, and Docker. Install `golangci-lint` on `PATH`. Install `gosec` and OpenTofu in the ignored `.tools/bin` directory; checks call those paths directly. Use the OpenTofu version in `infra/preview/versions.tf` and verify the release checksum from `.github/actions/setup-preview/action.yml`. Script tests also need OpenSSL; they do not need sudo. CI installs tools before tests; tests cannot install missing tools.

For example, run the full plan and save its results:

```sh
make check \
  CHECK_ARGS='--results .check-results/local.json'
```

Local checks compare against the merge-base with `origin/main` and include staged, unstaged, and untracked files. Use `CHECK_ARGS='--base your_base_ref'` to select another base. The pre-commit hook checks staged paths and rejects unstaged edits to those files. Pre-push checks require a clean worktree and the pushed commit at `HEAD`. They check every pushed ref, use all checks for first pushes or missing remote history, and ignore branch deletions. File deletions and renames include both affected scopes.

| Changed inputs | Selected scopes |
| --- | --- |
| `backend/**` | Backend; `backend/openapi.json` also selects frontend |
| `frontend/**` | Frontend |
| Root scripts or `infra/preview/**` | Script tests and preview validation |
| Root Makefile, shared check plan/hooks, or unknown shared configuration | All scopes |
| Component CI or setup action | Its component plus script contract tests |
| Documentation only | No application builds or tests |

The three existing CI workflows use this plan without separate path filters. Image scans and CodeQL remain CI-only checks. Full checks include migration CLI tests and disposable database integration tests. Preview validation keeps provider installation, schema checks, and mock plans outside the script test phase; neither phase uses live cloud credentials or a cloud backend.

The shared plan runs `make test-scripts` directly, without network isolation or sudo. Tests use fake services, but the runner does not block external requests. `make test-preview` installs pinned providers and runs the separate preview checks.

Successful and skipped checks stay silent. Failed checks print their output, command, and exit code. The JSON receipt records `passed`, `failed`, and `skipped` for every check. A failed or timed-out check returns a nonzero exit; later checks still run. The runner never rewrites source files or suppresses security failures. Existing leaf commands (`make lint`, `make test`, and build targets) remain available, but do not select checks by changed paths.

### Review check results

Pass reviewers the receipt from `--results`, its exact commit SHA, and the command. Commit first, rerun affected checks, and give reviewers that receipt. Results from a different SHA or input hash do not count. The receipt includes each command, scope, exit status, and elapsed time. Reviewers reuse matching results and run focused checks for suspected faults instead of repeating full suites. Receipts never bypass pre-push or CI checks.

### Frontend command dependency

[CASH-41](https://youtrack.rleonb.com/issue/CASH-41) owns `bun run typecheck`, `bun run lint:browser`, and `bun run test:browser`. Add those commands to the shared plan when CASH-41 defines them. Until then, the plan keeps the existing frontend lint, Bun tests, build, and quality checks; it does not invoke undefined scripts or install another browser-test system.

`make install-language-servers` installs the Go and TypeScript language servers used by Serena MCP.

## Preview deployments

Eligible ready-for-review PRs receive automatic full-stack previews. See [preview behavior](docs/deployment/preview-environments.md) or [local access and recovery](docs/deployment/preview-local-access.md).

## License

GNU Affero General Public License v3.0 (AGPL-3.0) — see [LICENSE](LICENSE).
