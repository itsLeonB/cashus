#!/bin/sh
# Shared local/CI installers; checks never call these installers themselves.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
mkdir -p "$root/.tools/bin"
case "${1:-}" in
    go)
        command -v go >/dev/null || { echo 'Install Go before make setup-tools.' >&2; exit 1; }
        GOBIN="$root/.tools/bin" go -C "$root/backend" install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@latest
        GOBIN="$root/.tools/bin" go -C "$root/backend" install github.com/securego/gosec/v2/cmd/gosec@latest
        ;;
    preview)
        case "$(uname -s)/$(uname -m)" in
            Linux/x86_64) ;;
            *)
                if [ -x "$root/.tools/bin/tofu" ] && version=$("$root/.tools/bin/tofu" version) &&
                    printf '%s\n' "$version" | grep -Fxq 'OpenTofu v1.12.12'; then
                    exit 0
                fi
                echo 'OpenTofu setup supports Linux x86_64; install the pinned release in .tools/bin for your platform.' >&2
                exit 1
                ;;
        esac
        directory=$(mktemp -d)
        trap 'rm -rf "$directory"' EXIT HUP INT TERM
        curl --fail --silent --show-error --location --proto '=https' \
            https://github.com/opentofu/opentofu/releases/download/v1.12.12/tofu_1.12.12_linux_amd64.zip \
            --output "$directory/tofu.zip"
        echo "723df4d3044ca2e1fd8469d715a24869889c53e7f45458b1f2ea2e40e344789d  $directory/tofu.zip" | sha256sum --check --status
        unzip -oq "$directory/tofu.zip" tofu -d "$root/.tools/bin"
        ;;
    *) echo 'Usage: scripts/setup-tools.sh go|preview' >&2; exit 2 ;;
esac
