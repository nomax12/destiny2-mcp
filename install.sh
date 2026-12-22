#!/usr/bin/env bash
# Destiny 2 MCP installer for macOS and Linux. Run it again to update.
#   curl -fsSL https://raw.githubusercontent.com/nomax12/destiny2-mcp/main/install.sh | bash
# Optional: DESTINY2_MCP_DIR (install folder), DESTINY2_MCP_REF (branch)
set -euo pipefail

main() {
    local repo=https://github.com/nomax12/destiny2-mcp
    local ref=${DESTINY2_MCP_REF:-main}
    local dir=${DESTINY2_MCP_DIR:-$HOME/destiny2-mcp}

    if [ -d "$dir" ] && [ ! -f "$dir/server.py" ] && [ -n "$(ls -A "$dir")" ]; then
        echo "$dir already exists and isn't a Destiny 2 MCP folder. Set DESTINY2_MCP_DIR to install elsewhere." >&2
        exit 1
    fi

    echo "Installing Destiny 2 MCP to $dir"
    if [ -d "$dir/.git" ]; then
        git -C "$dir" pull --ff-only || echo "Could not update this copy. Continuing with the version you have." >&2
    else
        # A tarball works without git, which macOS doesn't include by default.
        mkdir -p "$dir"
        curl -fsSL "$repo/archive/$ref.tar.gz" | tar xz -C "$dir" --strip-components 1
    fi

    # uv installs Python and the dependencies without touching a system Python.
    local uv
    if ! uv=$(command -v uv); then
        uv=$dir/.tools/uv
        if [ ! -x "$uv" ]; then
            echo "Downloading uv (manages Python for this tool)..."
            curl -fsSL https://github.com/astral-sh/uv/releases/latest/download/uv-installer.sh |
                UV_UNMANAGED_INSTALL="$dir/.tools" sh
        fi
    fi

    [ -d "$dir/.venv" ] || "$uv" venv --quiet --python 3.12 "$dir/.venv"
    "$uv" pip install --quiet --python "$dir/.venv" -r "$dir/requirements.txt"

    # Under `curl | bash`, stdin is this script, so read answers from the terminal.
    "$dir/.venv/bin/python" "$dir/setup_wizard.py" </dev/tty ||
        { echo "Setup did not finish. Run the same command again to continue." >&2; exit 1; }
}

main "$@"
