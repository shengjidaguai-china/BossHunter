#!/bin/bash
# BossHunter portable launcher (macOS).
# Bundled Python, dependencies, frontend assets, and a Node.js runtime
# (via patchright's bundled driver) live inside this directory. No Git,
# pip, npm, or system Python is required.
set -u

SKIP_CHROME=0
PORT=8686
while [ $# -gt 0 ]; do
    case "$1" in
        --skip-chrome)
            SKIP_CHROME=1
            ;;
        --port)
            PORT="${2:-}"
            shift
            ;;
        --port=*)
            PORT="${1#--port=}"
            ;;
        *)
            echo "Unknown argument: $1" >&2
            echo "Usage: start_macos.command [--skip-chrome] [--port PORT]" >&2
            exit 2
            ;;
    esac
    shift
done
case "$PORT" in
    ''|*[!0-9]*)
        echo "Invalid port: $PORT" >&2
        exit 2
        ;;
esac
if [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
    echo "Invalid port: $PORT" >&2
    exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
DIST_ROOT="$(dirname "$SCRIPT_DIR")"

PYTHON_EXE="$DIST_ROOT/python/bin/python3"
if [ ! -x "$PYTHON_EXE" ]; then
    echo "Bundled Python was not found: $PYTHON_EXE" >&2
    echo "The distribution package may be incomplete." >&2
    exit 1
fi

# patchright ships a private Node.js runtime; point BossHunter at it so the
# Browser Runtime (.mjs) works without a system Node.js installation.
BUNDLED_NODE="$DIST_ROOT/python/lib/python3.12/site-packages/patchright/driver/node"
if [ -x "$BUNDLED_NODE" ]; then
    export BOSSHUNTER_NODE_PATH="$BUNDLED_NODE"
fi

# Data (config.yaml, data/) is stored in the distribution directory and
# survives restarts and version upgrades.
cd "$DIST_ROOT"

CHROME_CANDIDATES=(
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    "$HOME/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
)
CHROME=""
for candidate in "${CHROME_CANDIDATES[@]}"; do
    if [ -x "$candidate" ]; then
        CHROME="$candidate"
        break
    fi
done

if [ "$SKIP_CHROME" -eq 0 ] && [ -z "$CHROME" ]; then
    echo "Warning: Google Chrome was not found. BossHunter needs Chrome with remote debugging to collect jobs." >&2
    echo "Install Chrome from https://www.google.com/chrome/ and start this launcher again." >&2
    SKIP_CHROME=1
fi
CHROME_PROFILE="$HOME/Library/Application Support/BossHunterChrome"

if [ "$SKIP_CHROME" -eq 0 ]; then
    CHROME_RUNNING=0
    if curl -s --max-time 2 "http://127.0.0.1:9222/json/version" >/dev/null 2>&1; then
        CHROME_RUNNING=1
    fi
    if [ "$CHROME_RUNNING" -eq 0 ]; then
        echo "Starting the BossHunter Chrome profile..."
        "$CHROME" --remote-debugging-port=9222 --user-data-dir="$CHROME_PROFILE" "https://www.zhipin.com" >/dev/null 2>&1 &
        CHROME_READY=0
        for _ in $(seq 1 20); do
            sleep 0.5
            if curl -s --max-time 2 "http://127.0.0.1:9222/json/version" >/dev/null 2>&1; then
                CHROME_READY=1
                break
            fi
        done
        if [ "$CHROME_READY" -eq 0 ]; then
            echo "Warning: Chrome remote debugging did not become ready within 10 seconds." >&2
        fi
    fi
fi

# Start or verify the workbench. The helper only reuses an instance that
# reports this exact directory and exits non-zero otherwise, so we never
# report success for another program on the port.
LOG_FILE="$DIST_ROOT/workbench.log"
if ! "$PYTHON_EXE" -m bosshunter.portable_launcher \
    --dist-root "$DIST_ROOT" \
    --port "$PORT" \
    --python "$PYTHON_EXE" \
    --log "$LOG_FILE"; then
    echo "The local workbench could not be started or verified. See $LOG_FILE for details." >&2
    exit 1
fi

WORKBENCH_URL="http://127.0.0.1:$PORT"
if [ "$SKIP_CHROME" -eq 0 ]; then
    "$CHROME" --remote-debugging-port=9222 --user-data-dir="$CHROME_PROFILE" "$WORKBENCH_URL" >/dev/null 2>&1 &
fi

echo "BossHunter is ready at $WORKBENCH_URL. Log in manually in the dedicated Chrome window if needed."
