.PHONY: help \
lint lint-backend lint-frontend \
test test-backend test-frontend test-scripts test-scripts-fast test-scripts-native test-preview \
vulncheck vulncheck-backend \
build-all build-all-backend build-frontend \
openapi openapi-backend openapi-frontend \
openapi-check openapi-check-backend openapi-check-frontend \
install-pre-push-hook uninstall-pre-push-hook \
install-language-servers

.DEFAULT_GOAL := check

override PYTHON := $(CURDIR)/scripts/python.sh
export TOFU ?= $(CURDIR)/.tools/bin/tofu
CHECK_ARGS ?=

.PHONY: setup-tools setup-go-tools setup-preview-tools setup-frontend-tools push
setup-tools: setup-python setup-go-tools setup-preview-tools setup-frontend-tools

setup-go-tools:
	@sh scripts/setup-tools.sh go

setup-preview-tools:
	@sh scripts/setup-tools.sh preview

setup-frontend-tools:
	cd frontend && bun install --frozen-lockfile

push:
	@scripts/push.sh

.PHONY: setup-python check-python check check-quick check-plan install-git-hooks install-pre-commit-hook
setup-python:
	@scripts/python.sh --setup

check-python:
	@"$(PYTHON)" -c 'import ssl,sys; ssl.create_default_context(); print(sys.version); print(ssl.OPENSSL_VERSION)'

check:
	"$(PYTHON)" scripts/checks.py $(CHECK_ARGS)

check-quick:
	"$(PYTHON)" scripts/checks.py --phase quick $(CHECK_ARGS)

check-plan:
	"$(PYTHON)" scripts/checks.py --plan $(CHECK_ARGS)

install-git-hooks: install-pre-commit-hook install-pre-push-hook

install-pre-commit-hook:
	@hooks=$$(git rev-parse --git-path hooks); mkdir -p "$$hooks"; \
	cp scripts/git-pre-commit.sh "$$hooks/pre-commit"; chmod +x "$$hooks/pre-commit"


help:
	@echo "Makefile commands:"
	@echo "  make setup-tools            - Install check tools and frontend dependencies (online)"
	@echo "  make push                   - Push with separate hook and Git exit receipts"
	@echo "  make setup-python           - Install pinned uv and Python (online)"
	@echo "  make check-python           - Verify the selected Python version and TLS"
	@echo "  make check / check-quick     - Shared full / quick changed-path checks (Python 3.12+)"
	@echo "  make check-plan             - Print selected checks without running them"
	@echo "  make install-git-hooks      - Install quick pre-commit and full pre-push checks"
	@echo "  make lint                    - Lint backend + frontend"
	@echo "  make test                    - Test backend + frontend + scripts"
	@echo "  make test-scripts            - Run fast + required native script tests offline"
	@echo "  make test-scripts-fast       - Run script fixtures during edits (no OpenTofu)"
	@echo "  make test-scripts-native     - Run encrypted-state tests (OpenTofu 1.12.12)"
	@echo "  make test-preview            - Validate and test OpenTofu preview plans (mock providers)"
	@echo "  make vulncheck               - Run backend govulncheck (no frontend equivalent)"
	@echo "  make build-all               - Build backend binaries + frontend bundle"
	@echo "  make openapi                 - Regenerate backend/openapi.json and the frontend types generated from it"
	@echo "  make openapi-check           - Fail if either generated artifact is stale (CASH-17 drift check)"
	@echo "  make install-pre-push-hook   - Install root git pre-push hook"
	@echo "  make uninstall-pre-push-hook - Remove root git pre-push hook"
	@echo "  make install-language-servers - Install Go + TypeScript language servers (for Serena MCP)"

lint: lint-backend lint-frontend

lint-backend:
	$(MAKE) -C backend lint

lint-frontend:
	cd frontend && bun lint

test: test-backend test-frontend test-scripts

test-backend:
	$(MAKE) -C backend test

test-frontend:
	cd frontend && bun test

test-scripts: test-scripts-fast test-scripts-native

test-scripts-fast:
	PYTHONDONTWRITEBYTECODE=1 "$(PYTHON)" scripts/run_script_tests.py fast

test-scripts-native:
	PYTHONDONTWRITEBYTECODE=1 TOFU="$(TOFU)" "$(PYTHON)" scripts/run_script_tests.py native

unexport $(filter TF_CLI_ARGS TF_CLI_ARGS_%,$(.VARIABLES))

test-preview:
	@set -eu; data=$$(mktemp -d); trap 'rm -rf "$$data"' EXIT; \
	export TF_DATA_DIR="$$data"; \
	export TF_ENCRYPTION='key_provider "pbkdf2" "preview" { passphrase = "offline-test-key-not-for-real-state-12345" }'; \
	"$(TOFU)" -chdir=infra/preview init -backend=false -input=false -lockfile=readonly; \
	"$(TOFU)" -chdir=infra/preview fmt -recursive -check; \
	"$(TOFU)" -chdir=infra/preview validate; \
	"$(PYTHON)" scripts/check_preview_guard_schema.py "$(TOFU)"; \
	"$(TOFU)" -chdir=infra/preview test

vulncheck: vulncheck-backend

vulncheck-backend:
	$(MAKE) -C backend vulncheck

build-all: build-all-backend build-frontend

build-all-backend:
	$(MAKE) -C backend build-all

build-frontend:
	cd frontend && bun run build

openapi: openapi-backend openapi-frontend

openapi-backend:
	$(MAKE) -C backend openapi

# Depends on openapi-backend (not just listed as a sibling prerequisite of
# `openapi`) since it reads the backend/openapi.json that target writes —
# under `make -j` a plain sibling-prerequisite list gives no ordering
# guarantee and the two could run concurrently, leaving this stale.
openapi-frontend: openapi-backend
	cd frontend && bun run codegen:api

openapi-check: openapi-check-backend openapi-check-frontend

openapi-check-backend:
	$(MAKE) -C backend openapi-check

openapi-check-frontend:
	cd frontend && bun run codegen:api:check

install-pre-push-hook:
	@hooks=$$(git rev-parse --git-path hooks); mkdir -p "$$hooks"; \
	cp scripts/git-pre-push.sh "$$hooks/pre-push"; chmod +x "$$hooks/pre-push"
	@echo "Pre-push hook installed successfully!"

uninstall-pre-push-hook:
	@rm -f "$$(git rev-parse --git-path hooks)/pre-push"
	@echo "Pre-push hook uninstalled successfully!"

install-language-servers:
	@scripts/install-language-servers.sh
