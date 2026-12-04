#!/bin/sh
# A new network namespace has no external interface; subprocesses cannot bypass it.
set -eu
cd "$(git rev-parse --show-toplevel)"
python=${PYTHON:-/usr/bin/python3}
"$python" -c 'import sys; assert sys.version_info >= (3, 12), "Python 3.12+ required"'
exec sudo -n unshare --net sh -eu -c '
    ip link set lo up
    exec setpriv --reuid "$4" --regid "$5" --init-groups \
        env -i PATH="$1" HOME=/tmp PYTHONDONTWRITEBYTECODE=1 \
        CASHUS_OFFLINE_TESTS=1 TOFU="$3" \
        make test-scripts PYTHON="$2"
' sh "$PATH" "$python" "${TOFU:-tofu}" "$(id -u)" "$(id -g)"
