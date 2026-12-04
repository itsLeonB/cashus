#!/bin/sh
# Shared full checks; Git supplies all pushed ref updates on stdin.
set -eu
cd "$(git rev-parse --show-toplevel)"
if [ -n "${CASHUS_PUSH_RESULTS:-}" ]; then
    results=$(mktemp -d "$CASHUS_PUSH_RESULTS/hook.XXXXXX")
else
    parent=$(git rev-parse --git-path check-results)
    mkdir -p "$parent"
    results=$(mktemp -d "$parent/pre-push.XXXXXX")
fi
unset CASHUS_PUSH_RESULTS
git rev-parse HEAD > "$results/sha"
status=0
scripts/python.sh scripts/checks.py --pre-push --phase full --results "$results/checks.json" || status=$?
printf '%s\n' "$status" > "$results/hook-exit-code"
exit "$status"
