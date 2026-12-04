#!/bin/sh
# Select only the pinned uv-managed runtime; normal commands never download tools.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
uv_version=$(tr -d '\r\n' < "$root/.uv-version")
python_version=$(tr -d '\r\n' < "$root/.python-version")

if [ "${1:-}" = --setup ]; then
    installer=$(mktemp)
    trap 'rm -f "$installer"' EXIT HUP INT TERM
    curl --fail --silent --show-error --location --proto '=https' \
        "https://astral.sh/uv/$uv_version/install.sh" --output "$installer"
    UV_UNMANAGED_INSTALL="$root/.tools/bin" sh "$installer"
    rm -f "$installer"
    trap - EXIT HUP INT TERM
fi

uv="$root/.tools/bin/uv"
if [ ! -x "$uv" ]; then
    uv=$(command -v uv) || { echo 'uv is missing; run make setup-python.' >&2; exit 1; }
fi
actual=$("$uv" --version)
case "$actual" in
    "uv $uv_version"|"uv $uv_version ("*) ;;
    *) echo "Expected uv $uv_version, got $actual; run make setup-python." >&2; exit 1 ;;
esac

if [ "${1:-}" = --setup ]; then
    "$uv" python install --no-config --no-bin "$python_version"
    shift
    set -- -c 'import ssl,sys; ssl.create_default_context(); print(sys.version); print(ssl.OPENSSL_VERSION)'
fi

python=$("$uv" python find --no-config --no-project --offline \
    --managed-python --no-python-downloads "$python_version") || {
    echo "Python $python_version is missing; run make setup-python while online." >&2
    exit 1
}
exec "$python" "$@"
