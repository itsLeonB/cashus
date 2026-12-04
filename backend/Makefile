.PHONY: help \
http \
http-hot \
worker \
worker-hot \
job \
wire \
lint \
vulncheck \
test \
test-verbose \
test-coverage \
test-coverage-html \
test-clean \
build \
build-all \
migrate \
build-migrate \
test-migrate \
openapi \
openapi-check \
format-check \
standards-check \
standards-report \
test-standards \
test-integration

help:
	@echo "Makefile commands:"
	@echo "  make http                    - Start the HTTP server"
	@echo "  make http-hot                - Start the HTTP server with hot reload (requires air)"
	@echo "  make worker                  - Start the worker"
	@echo "  make worker-hot              - Start the worker with hot reload (requires air)"
	@echo "  make job                     - Run administrative asset sync"
	@echo "  make wire                    - Regenerate internal/provider/wire_gen.go"
	@echo "  make format-check            - Check gofmt and goimports without edits"
	@echo "  make standards-check         - Quick format and mechanical Go checks"
	@echo "  make test-standards          - Test the standards checker CLI"
	@echo "  make test-integration        - Run internal DB integration tests in disposable Postgres"
	@echo "  make lint                    - Run golangci-lint on the codebase"
	@echo "  make vulncheck               - Run govulncheck for known vulnerabilities"
	@echo "  make test                    - Run all tests"
	@echo "  make test-verbose            - Run all tests with verbose output"
	@echo "  make test-coverage           - Run all tests with coverage report"
	@echo "  make test-coverage-html      - Run all tests and generate HTML coverage report"
	@echo "  make test-clean              - Clean test cache and run tests"
	@echo "  make build                   - Build HTTP server for production"
	@echo "  make build-all               - Build all programs for production"
	@echo "  make migrate                 - Run database migrations"
	@echo "  make build-migrate           - Build the migration CLI"
	@echo "  make test-migrate            - Run migration integration tests"
	@echo "  make openapi                 - Regenerate openapi.json from the Huma router wiring"
	@echo "  make openapi-check           - Verify openapi.json matches the current router wiring"

http:
	go run ./cmd/http

http-hot:
	air --build.cmd "go build -o bin/http ./cmd/http" --build.bin "./bin/http"

worker:
	go run ./cmd/worker

worker-hot:
	air --build.cmd "go build -o bin/worker ./cmd/worker" --build.bin "./bin/worker"

job:
	go run -tags job ./cmd/job

.PHONY: migrate build-migrate test-migrate
migrate:
	go run ./cmd/migrate

build-migrate:
	CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags='-w -s' -o bin/migrate ./cmd/migrate

GOLANGCI_LINT := $(abspath ../.tools/bin/golangci-lint)

TEST_TIMEOUT ?= 10m
TEST_PACKAGES := ./internal/... ./cmd/standards

# Migration tests own TLS-enabled Docker databases; do not add them to the internal DB target.
test-migrate: build-migrate
	go test -race -tags integration -timeout=$(TEST_TIMEOUT) -count=1 -v ./cmd/migrate $(TEST_ARGS)

format-check:
	@set -eu; report=$$(mktemp); trap 'rm -f "$$report"' EXIT HUP INT TERM; \
	status=0; "$(GOLANGCI_LINT)" fmt --diff > "$$report" || status=$$?; \
	cat "$$report"; \
	test "$$status" -eq 0 && test ! -s "$$report"

standards-check:
	go run ./cmd/standards -baseline scripts/standards-baseline.json

standards-report:
	go run ./cmd/standards -json

test-integration:
	env -i PATH="$$PATH" HOME="$$HOME" bash scripts/test-integration.sh $(TEST_ARGS)

wire:
	go generate ./internal/provider/...

lint:
	go vet ./...
	"$(GOLANGCI_LINT)" run ./...

vulncheck:
	go run golang.org/x/vuln/cmd/govulncheck@v1.7.0 ./...

test-standards:
	go test -count=1 ./cmd/standards $(TEST_ARGS)

test:
	go test -race -timeout=$(TEST_TIMEOUT) $(TEST_PACKAGES) $(TEST_ARGS)
	$(MAKE) test-migrate

test-verbose:
	$(MAKE) test TEST_ARGS='-v $(TEST_ARGS)'

test-coverage: build-migrate
	@set -eu; reports=$$(mktemp -d); trap 'rm -rf "$$reports"' EXIT HUP INT TERM; \
	go test -race -timeout=$(TEST_TIMEOUT) -coverprofile="$$reports/unit.out" -covermode=atomic $(TEST_PACKAGES) $(TEST_ARGS); \
	go test -race -tags integration -timeout=$(TEST_TIMEOUT) -count=1 -coverprofile="$$reports/migrate.out" -covermode=atomic ./cmd/migrate $(TEST_ARGS); \
	{ head -n 1 "$$reports/unit.out"; tail -n +2 "$$reports/unit.out"; tail -n +2 "$$reports/migrate.out"; } > coverage.out

test-coverage-html: test-coverage
	go tool cover -html=coverage.out -o coverage.html
	@echo "Coverage report generated: coverage.html"

test-clean:
	go clean -testcache
	$(MAKE) test-verbose

build:
	@echo "Building HTTP server..."
	CGO_ENABLED=0 GOOS=linux go build -trimpath -buildvcs=false -ldflags='-w -s' -o bin/http ./cmd/http
	@echo "Build success! Binary is located at bin/http"

build-all:
	@echo "Building all programs..."
	@mkdir -p bin
	CGO_ENABLED=0 GOOS=linux go build -trimpath -buildvcs=false -ldflags='-w -s' -o bin/http ./cmd/http
	CGO_ENABLED=0 GOOS=linux go build -trimpath -buildvcs=false -ldflags='-w -s' -o bin/worker ./cmd/worker
	CGO_ENABLED=0 GOOS=linux go build -trimpath -buildvcs=false -ldflags='-w -s' -tags job -o bin/job ./cmd/job
	CGO_ENABLED=0 GOOS=linux go build -trimpath -buildvcs=false -ldflags='-w -s' -o bin/migrate ./cmd/migrate
	@echo "Build success! Binaries are located in bin/"
	@ls -lh bin/

# openapi regenerates openapi.json by exercising the same no-op-provider
# Huma router wiring as TestFullRegistrationSmoke (see
# internal/adapters/http/routes.BuildNoopAPI) - no running server, no DB, no
# network. This is the stable input the frontend's codegen step consumes
# (CASH-18); commit the result whenever a route or DTO shape changes.
openapi:
	@echo "Generating openapi.json..."
	go run ./cmd/openapi > openapi.json
	@echo "openapi.json written"

# openapi-check regenerates the document to a temp file and diffs it against
# the checked-in openapi.json, so a route/DTO change that wasn't followed by
# `make openapi` fails CI instead of silently going stale. Deliberately not
# `git diff`-based: comparing generated output to the checked-in file works
# identically in CI and in a dirty local working tree.
openapi-check:
	@echo "Checking openapi.json is up to date..."
	@set -eu; tmpfile=$$(mktemp); trap 'rm -f "$$tmpfile"' EXIT HUP INT TERM; \
	go run ./cmd/openapi > "$$tmpfile"; \
	diff -u openapi.json "$$tmpfile"; \
	echo "openapi.json is up to date."
