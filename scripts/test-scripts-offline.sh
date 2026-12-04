#!/bin/sh
# A new network namespace has no external interface; subprocesses cannot bypass it.
set -eu
cd "$(git rev-parse --show-toplevel)"
python_dir=$(scripts/python.sh -c 'from pathlib import Path; import sys; print(Path(sys.executable).parents[2])')
exec sudo -n unshare --net sh -eu -c '
    ip link set lo up
    exec setpriv --reuid "$4" --regid "$5" --init-groups \
        env -i PATH="$1" HOME=/tmp PYTHONDONTWRITEBYTECODE=1 \
        UV_PYTHON_INSTALL_DIR="$2" CASHUS_OFFLINE_TESTS=1 TOFU="$3" \
        make test-scripts
' sh "$PATH" "$python_dir" "${TOFU:-tofu}" "$(id -u)" "$(id -g)"
