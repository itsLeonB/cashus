#!/bin/sh
# Fast, check-only rules for staged paths. Full suites run before push.
set -eu
cd "$(git rev-parse --show-toplevel)"
exec "${PYTHON:-python3}" scripts/checks.py --staged --phase quick
