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

Use Python 3.12+, the Go version from `backend/go.mod`, Bun, installed frontend dependencies, and Docker. Install `golangci-lint`, `gosec`, and OpenTofu at the version in `infra/preview/versions.tf`. Script tests also need OpenSSL, `ip`, `unshare`, and password-free `sudo` for a network namespace. CI installs tools before tests; tests cannot install missing tools. If `python3` points to an older version, set `PYTHON` to your Python 3.12+ binary.

For example, run the full plan and save its results:

```sh
PYTHON=/usr/bin/python3 make check \
  CHECK_ARGS='--results .check-results/local.json'
```

Local checks compare against the merge-base with `origin/main` and include staged, unstaged, and untracked files. Use `CHECK_ARGS='--base your_base_ref'` to select another base. The pre-commit hook checks staged paths and rejects unstaged edits to those files. Pre-push checks require a clean worktree and the pushed commit at `HEAD`. They check every pushed ref, use all checks for first pushes or missing remote history, and ignore branch deletions. File deletions and renames include both affected scopes.

| Changed inputs | Selected scopes |
| --- | --- |
| `backend/**` | Backend; `backend/openapi.json` also selects frontend |
| `frontend/**` | Frontend |
| Root scripts or `infra/preview/**` | Offline scripts and preview validation |
| Root Makefile, shared check plan/hooks, or unknown shared configuration | All scopes |
| Component CI or setup action | Its component plus script contract tests |
| Documentation only | No application builds or tests |

The three existing CI workflows use this plan without separate path filters. Image scans and CodeQL remain CI-only checks. Full checks include migration CLI tests and disposable database integration tests. Preview validation keeps provider installation, schema checks, and mock plans outside the offline script phase; neither phase uses live cloud credentials or a cloud backend.

The offline script command creates a network namespace with only loopback enabled. Fake HTTP/TLS servers work; external requests and child-process downloads fail. Run `make test-scripts` for the same suite without network isolation when diagnosing a local failure. `make test-preview` installs pinned providers and runs the separate preview checks.

Each check reports `PASSED`, `FAILED`, or `SKIPPED`. A failed or timed-out check returns a nonzero exit; later checks still report their results. The runner never rewrites source files or suppresses security failures. Existing leaf commands (`make lint`, `make test`, and build targets) remain available, but do not select checks by changed paths.

### Review check results

Pass reviewers the receipt from `--results`, its exact commit SHA, and the command. Commit first, rerun affected checks, and give reviewers that receipt. Results from a different SHA or input hash do not count. The receipt includes each command, scope, exit status, and elapsed time. Reviewers reuse matching results and run focused checks for suspected faults instead of repeating full suites. Receipts never bypass pre-push or CI checks.

### Frontend command dependency

[CASH-41](https://youtrack.rleonb.com/issue/CASH-41) owns `bun run typecheck`, `bun run lint:browser`, and `bun run test:browser`. The shared plan calls these commands now, without adding another browser-test system. Until CASH-41 adds them, these checks fail explicitly. The browser command must fail if its matching Playwright Chromium browser is missing. CI installs that browser once the package is present.

`make install-language-servers` installs the Go and TypeScript language servers used by Serena MCP.

## Preview deployments

Eligible ready-for-review PRs receive automatic full-stack previews. See [preview behavior](docs/deployment/preview-environments.md) or [local access and recovery](docs/deployment/preview-local-access.md).

## License

GNU Affero General Public License v3.0 (AGPL-3.0) — see [LICENSE](LICENSE).
