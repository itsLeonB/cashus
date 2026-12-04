# Agents

## Verification

After making code changes, verify the implementation using:

```bash
make format-check
make standards-check
make lint
make vulncheck
make test
make test-integration
make build-all
```

Do not use `go build` or `go test` directly.

- Before committing, run `make format-check` and `make standards-check`, or use the root `make check-quick` plan.
- `make test` includes internal tests, checker CLI fixture tests, and migration CLI integration tests. Migration tests run once, with their own disposable Docker TLS databases.
- `make test-coverage` covers the same test set. It combines package profiles in `coverage.out` without rerunning migration tests.
- `make test-integration` runs the internal Postgres test against a separate disposable Docker database. It clears caller environment variables except `PATH` and `HOME`, uses no `.env` file, and sets finite Docker, startup, connection, and test waits.
- For focused checker tests, use `make test-standards TEST_ARGS='-run TestCLIWrapping'`. `make format-check` runs only the check-only formatters.

Read [Go standards and baseline repairs](docs/standards.md) before changing checker rules or baseline entries.

## OpenAPI document

`backend/openapi.json` is a checked-in, generated artifact: the Huma-produced
OpenAPI document for the whole `/api/v1` + `/admin/v1` surface, serialized
without starting an HTTP server, a database, or any network connection. It's
the stable input the frontend's codegen step reads from.

```bash
make openapi        # regenerate openapi.json from the current router wiring
make openapi-check  # verify openapi.json matches the current router wiring (exits non-zero on drift; run in CI)
```

Both drive `cmd/openapi`, which wires up the same zero-value-provider gin
router + Huma API that `internal/adapters/http/routes.BuildNoopAPI` builds
for `TestFullRegistrationSmoke` (see `internal/adapters/http/routes/noop.go`
and `smoke_registration_test.go`), then marshals `api.OpenAPI()` as indented
JSON. Since `huma.Register` only inspects each Input/Output struct's shape
to build the spec, zero-value services are enough to produce the real,
complete document.

Whenever a route, handler Input/Output struct, or DTO shape changes, run
`make openapi` and commit the result. `make openapi-check` catches a missed
regeneration by diffing a fresh run against the checked-in file (not
`git diff`, so it behaves the same in CI and in a dirty local tree).

## Project Structure

```text
cmd/
  http/       → HTTP server entrypoint
  worker/     → Background worker entrypoint
  job/        → One-off jobs (migrations, asset sync)
  openapi/    → Generates openapi.json from the Huma router wiring (make openapi/openapi-check), no server/DB/network
internal/
  appconstant/   → Application-wide constants and enums
  core/          → Framework/infra layer (config, logger, otel, services like cache/mail/queue)
  domain/
    dto/         → Request/response data transfer objects
    entity/      → Domain entities (DB models via go-crud)
    mapper/      → Entity ↔ DTO conversion functions
    message/     → Async message structs (for worker subscribers)
    repository/  → Repository interfaces
    service/     → Business logic (service interfaces + implementations)
  adapters/
    http/        → HTTP server, routes, handlers, middlewares
    repository/  → Repository implementations (GORM)
    core/        → Infrastructure service implementations
    db/          → Database setup (postgres)
    worker/      → Worker subscribers and schedulers
    job/         → Job implementations
  provider/      → Dependency injection / wiring
```

## Conventions

### Architecture

- Clean Architecture: domain layer has no dependency on adapters or framework.
- Service interfaces are defined in `internal/domain/service/services.go`.
- Repository interfaces are defined in `internal/domain/repository/`.
- All wiring happens in `internal/provider/` — constructors use plain dependency injection (no DI container).
- The API process must not hold idle outbound sockets (an idle socket keeps the Railway service from sleeping).

### Command startup

Before adding or changing an entrypoint, inspect the existing owning adapter and
these startup examples:

- `cmd/http/main.go` — full application startup.
- `cmd/migrate/main.go` — DB-only startup without the full application graph.
- `internal/provider/migrate_provider.go` — focused DB wiring and cleanup.

### Naming

- Service implementations: `<name>ServiceImpl` struct, `New<Name>Service` constructor.
- Handlers: `<Name>Handler` struct with a `Routes() []endpoint.Registrable` method; each route's Input→Request mapping and service call lives in a private lowerCamelCase method named after its OperationID (e.g. `createDebt`), passed as the route's `HandlerFunc` field.
- DTOs: `<Action>Request` / `<Action>Response` in the `dto` package.
- Mappers: standalone functions in `mapper/`, named `<Entity>To<DTO>` or `<DTO>To<Entity>`.

### Error Handling

- Use `github.com/itsLeonB/ungerr` for typed errors (`UnauthorizedError`, `NotFoundError`, `Unknown`, `Wrap`).
- Never return raw `errors.New()` from domain services — always use `ungerr`.
- Wrap library errors with operation-specific context: `ungerr.Wrap(err, "open receipt")` or `fmt.Errorf("open receipt: %w", err)`. `ungerr.Wrap` retains its cause through `ungerr.Unwrap`; this version does not implement standard `errors.Unwrap`.

### Testing

- Tests use `testify/assert`; the dependency-free standards checker uses standard-library assertions.
- Test files use same package (e.g., `package middlewares`) with `_test.go` file suffix.
- Derive test filenames from a non-test source file in the same directory: `foo.go` maps to `foo_test.go` or `foo_<scenario>_test.go`.
- Use `github.com/vektra/mockery` for generating mocks.

### Dependencies (key libraries)

- HTTP framework: `gin-gonic/gin`
- ORM: `github.com/itsLeonB/go-crud` (wraps GORM with `BaseEntity`, `Transactor`)
- JWT: `github.com/itsLeonB/sekure`
- Validation: gin's `binding` tags on DTOs
- Decimal: `github.com/shopspring/decimal`
- UUID: `github.com/google/uuid`
- Config: `github.com/kelseyhightower/envconfig` (via `split_words` / `default` struct tags)
- Observability: OpenTelemetry (`internal/core/otel`)

### Configuration

- All config is loaded from environment variables (struct tags in `internal/core/config/`).
- `.env` is auto-loaded via `github.com/joho/godotenv/autoload`.
- See `.env.example` for required variables.

### Adding a New Feature

1. Define or extend the service interface in `services.go`.
2. Implement in `internal/domain/service/`.
3. Add DTOs in `dto/`, mappers in `mapper/` if needed.
4. Add handler in `internal/adapters/http/handler/`.
5. Register route in `internal/adapters/http/routes/`.
6. Wire dependencies in `internal/provider/service_provider.go`.
