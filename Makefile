.PHONY: help \
lint lint-backend lint-frontend \
test test-backend test-frontend test-scripts test-preview \
vulncheck vulncheck-backend \
build-all build-all-backend build-frontend \
openapi openapi-backend openapi-frontend \
openapi-check openapi-check-backend openapi-check-frontend \
install-pre-push-hook uninstall-pre-push-hook \
install-language-servers

PYTHON ?= python3
TOFU ?= tofu

help:
	@echo "Makefile commands:"
	@echo "  make lint                    - Lint backend + frontend"
	@echo "  make test                    - Test backend + frontend + scripts"
	@echo "  make test-scripts            - Test deployment scripts locally (no cloud calls)"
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

test-scripts:
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m unittest discover -s scripts -p 'test_*.py'

unexport $(filter TF_CLI_ARGS TF_CLI_ARGS_%,$(.VARIABLES))

test-preview:
	@set -eu; data=$$(mktemp -d); trap 'rm -rf "$$data"' EXIT; \
	export TF_DATA_DIR="$$data"; \
	export TF_ENCRYPTION='key_provider "pbkdf2" "preview" { passphrase = "offline-test-key-not-for-real-state-12345" }'; \
	$(TOFU) -chdir=infra/preview init -backend=false -input=false -lockfile=readonly; \
	$(TOFU) -chdir=infra/preview fmt -recursive -check; \
	$(TOFU) -chdir=infra/preview validate; \
	$(PYTHON) scripts/check_preview_guard_schema.py "$(TOFU)"; \
	$(TOFU) -chdir=infra/preview test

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
	@mkdir -p .git/hooks
	@cp scripts/git-pre-push.sh .git/hooks/pre-push
	@chmod +x .git/hooks/pre-push
	@echo "Pre-push hook installed successfully!"

uninstall-pre-push-hook:
	@rm -f .git/hooks/pre-push
	@echo "Pre-push hook uninstalled successfully!"

install-language-servers:
	@scripts/install-language-servers.sh
