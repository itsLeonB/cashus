#!/bin/sh
# Shared full checks; Git supplies all pushed ref updates on stdin.
set -eu
cd "$(git rev-parse --show-toplevel)"
exec "${PYTHON:-python3}" scripts/checks.py --pre-push --phase full
