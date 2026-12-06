#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
exec "$root/scripts/python.sh" "$root/scripts/checks.py" --scope frontend --phase full "$@"
