#!/bin/sh
# Record Git's exit separately from the pre-push hook without changing transport.
set -eu
cd "$(git rev-parse --show-toplevel)"
parent=$(git rev-parse --git-path check-results)
mkdir -p "$parent"
results=$(mktemp -d "$parent/push.XXXXXX")
results=$(CDPATH= cd -- "$results" && pwd)
git rev-parse HEAD > "$results/sha"
status=0
CASHUS_PUSH_RESULTS="$results" git push "$@" || status=$?
printf '%s\n' "$status" > "$results/git-exit-code"
if [ "$status" -ne 0 ]; then
    printf 'Push failed (exit %s); evidence: %s\n' "$status" "$results" >&2
fi
exit "$status"
