#!/usr/bin/env bash
# The Make target clears caller DB/config variables before this script starts.
set -euo pipefail

work=$(mktemp -d)
cleanup() {
  if [[ -s "$work/container" ]]; then
    timeout 15s docker rm -f "$(<"$work/container")" >/dev/null
  fi
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# A cidfile lets cleanup find the container even if docker run times out.
timeout 90s docker run --rm --detach --cidfile "$work/container" \
  -e POSTGRES_PASSWORD=disposable -p 127.0.0.1::5432 postgres:18 >/dev/null
container=$(<"$work/container")
ready=false
for ((attempt = 0; attempt < 60; attempt++)); do
  if timeout 3s docker exec "$container" pg_isready -h 127.0.0.1 -U postgres -d postgres >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done
if [[ "$ready" != true ]]; then
  echo 'Disposable Postgres did not become ready.' >&2
  exit 1
fi
port=$(timeout 10s docker port "$container" 5432/tcp)
port=${port#127.0.0.1:}
export SPLIT_REMINDER_TEST_DSN="host=127.0.0.1 port=$port user=postgres password=disposable dbname=postgres sslmode=disable connect_timeout=3"
# Only internal DB tests run here; the migration CLI has its own TLS fixture.
timeout 360s go test -race -tags integration -count=1 -timeout=5m \
  -run '^Test(SplitReminders|GroupExpenseDate)HTTPPostgres$' ./internal/... "$@"
