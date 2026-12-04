#!/bin/sh
# Fast, check-only rules for staged paths. Full suites run before push.
set -eu
cd "$(git rev-parse --show-toplevel)"
exec scripts/python.sh scripts/checks.py --staged --phase quick
