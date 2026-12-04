# Check Go standards and repair baseline findings

Use the [backend verification targets](../CLAUDE.md#verification) to check backend changes. This reference defines the checker’s limits and the repair plan for existing findings.

## Mechanical rules

`cmd/standards` parses Go source with the standard-library Abstract Syntax Tree (AST) parser. It sorts diagnostics by file, line, column, and rule. It reads all build-tag variants, including generated Go files. Like Go package discovery, it skips dot-prefixed directories, underscore-prefixed directories, `vendor`, and `testdata`; these are not production-file exceptions. Formatting uses the existing gofmt and goimports configuration through `golangci-lint fmt --diff`. Neither check writes source files.

| Rule | Failure condition |
| --- | --- |
| `test-filename` | No same-directory non-test `foo.go` matches `foo_test.go` or `foo_<scenario>_test.go`; the scenario must not be empty |
| `library-error-wrap` | A returned bare error identifier was assigned from a direct imported-package call in the function |
| `error-context` | An `ungerr.Wrap`/`Wrapf` context is not a literal operation phrase; also checks `fmt.Errorf` calls that refer to an error and use `%w` |
| `error-chain` | `fmt.Errorf` refers to an error without `%w`, or `ungerr.Unknown`/`Unknownf` refers to an error instead of wrapping it |

For `library-error-wrap`, the checker tracks identifiers named `err`, ending in `Err`, or ending in `Error`. It follows AST object identity, so nested declarations do not share an origin. Imports from this module and recognized wrapping constructors (`ungerr.Wrap`, `ungerr.Wrapf`, and `fmt.Errorf` with `%w`) are not raw library origins. Context and cause checks still apply to those constructors. Explicit import aliases work; inferred package names use the final import-path segment.

A wrapper reassignment clears a raw origin only at returns within that assignment’s block, including nested blocks. The wrapper must be the last assignment to that variable before the return in AST order. Conditional wrappers do not clear an origin at returns outside their block. A wrapper outside a loop does not clear an origin inside that loop. Functions with `goto` keep raw-origin findings. Each closure inherits enclosing raw origins, but its assignments do not change enclosing checks.

An operation phrase has at least two words and starts with an action from `operationContext` in the checker. It may start with `error`, `failed to`, `failure`, or `could not`. Generic data phrases such as `error retrieving data` fail. Dynamic contexts and constants fail because the checker cannot prove their content. Prefer a literal such as `read reminder` instead of a shared generic constant.

## What review must still check

The checker checks syntax, not types or full data flow. Review must check these cases:

- Receiver calls, direct returned calls, named returns, `var` declarations, renamed error variables, dot imports, and aliases passed through other variables
- Reassignments outside the direct-block wrapper case, including branch joins, loop flow, and assignments in statement initializers or switch/select cases; these can retain findings after wrapping
- Closure call order and captured-variable changes; the checker checks closure bodies without following calls
- Whether operation words describe the actual operation, and whether each error argument uses `%w` in a multi-error format
- Typed error translations and custom wrappers; the checker does not prove their cause retention
- Error handling inside test files, which only receive the filename check

`ungerr` v0.5.0 retains causes in `Wrap`/`Wrapf`, accessible through `ungerr.Unwrap`. It does not implement the standard `Unwrap() error` method. Do not assume `errors.Is` can traverse that wrapper.

## Exact baseline and repair plan

`scripts/standards-baseline.json` records existing findings by exact file, line, column, rule, and printed source node. New findings fail. Changed or removed entries fail as stale. Duplicate entries fail. There are no file-wide or directory-wide baseline exceptions.

The baseline has 127 findings: 50 library wrapping, 71 operation context, one lost error cause, and five test filenames. `make standards-report` prints the current findings as JSON without applying the baseline; it is a report, not a passing gate.

Repair each category without changing public error status codes:

1. Replace raw library returns with operation-specific wrappers. Check typed errors before wrapping so callers keep their current status mappings.
2. Replace generic contexts with literals that name the actual operation and object. Replace `ungerr.Unknownf` with `ungerr.Wrapf` in `internal/core/service/storage/storage_repository.go` to retain the GCS client error.
3. Rename the five test files below to source-derived names, or move their tests to the owning source-derived test file.
4. Remove each repaired baseline entry. For an unrelated line shift, confirm the unchanged source and update only that entry’s location. Run `make standards-check` and the owning tests. Do not regenerate the baseline to accept new findings.

The five filename exceptions have these repair destinations:

| Current test file | Owning source / repair |
| --- | --- |
| `internal/adapters/http/huma/status_error_test.go` | `config.go`: rename to `config_status_test.go` |
| `internal/adapters/http/routes/smoke_registration_test.go` | `noop.go`: rename to `noop_registration_test.go` |
| `internal/endpoint/list_endpoint_test.go` | `endpoint.go`: rename to `endpoint_list_test.go` |
| `internal/endpoint/no_body_endpoint_test.go` | `endpoint.go`: rename to `endpoint_no_body_test.go` |
| `internal/endpoint/redirect_endpoint_test.go` | `endpoint.go`: rename to `endpoint_redirect_test.go` |

## Disposable internal integration tests

`make test-integration` requires Docker, Bash, GNU `timeout`, and the `postgres:18` image, which Docker can pull. It creates a new container with a random loopback port and a throwaway password. It overrides any caller DSN. It does not start app services or read app credentials.

The target runs only `TestSplitRemindersHTTPPostgres` under `./internal/...`. Add future internal database test names to the script’s explicit selector. It does not run migration CLI tests: those remain in `make test`, `make test-coverage`, and `make test-migrate` with their existing TLS fixture. The migration tests launch an external, uninstrumented binary, so their package coverage reports 0% despite executing the CLI.

Limits: container startup command 90 seconds, 60 readiness attempts with 3-second command limits and 1-second pauses, test process 360 seconds, Go test 5 minutes, database connect 3 seconds, and cleanup 15 seconds. Cleanup removes the owned container on normal exit, failure, or handled signals. A killed host or `SIGKILL` can prevent cleanup.
