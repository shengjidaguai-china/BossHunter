#!/bin/bash
# BossHunter macOS one-click launcher.
# Mirrors scripts/windows/start_bosshunter.ps1:
#   ownership preflight -> dedicated Chromium debug profile -> Browser Runtime connect check -> local workbench -> instance record.
#
# Usage: ./start_bosshunter.sh [--skip-chrome] [--python-path /path/to/python] [--browser /path/or/app]

set -u

SKIP_CHROME=0
CUSTOM_PYTHON=""
CUSTOM_BROWSER=""
WEB_PORT="${BOSSHUNTER_WEB_PORT:-8686}"
PROXY_PORT="${BOSSHUNTER_BROWSER_PROXY_PORT:-${CDP_PROXY_PORT:-3456}}"
DEBUG_PORT="${BOSSHUNTER_DEBUG_PORT:-9222}"
STATE_FILE="${BOSSHUNTER_STATE_FILE:-}"

while [ "$#" -gt 0 ]; do
	case "$1" in
		--skip-chrome)
			SKIP_CHROME=1
			;;
		--python-path)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --python-path requires a value." >&2
				exit 1
			fi
			CUSTOM_PYTHON="$2"
			shift
			;;
		--browser)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --browser requires a value." >&2
				exit 1
			fi
			CUSTOM_BROWSER="$2"
			shift
			;;
		--port)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --port requires a value." >&2
				exit 1
			fi
			WEB_PORT="$2"
			shift
			;;
		--state-file)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --state-file requires a value." >&2
				exit 1
			fi
			STATE_FILE="$2"
			shift
			;;
		*)
			echo "[BossHunter] Unknown argument: $1" >&2
			exit 1
			;;
	esac
	shift
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
LAUNCHER_CTRL="$REPO_ROOT/src/bosshunter/macos_launcher.py"

# Resolve controller Python (standard library only; independent of --python-path
# test shims that only record argv).
CTRL_PYTHON=""
if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
	CTRL_PYTHON="$REPO_ROOT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
	CTRL_PYTHON="$(command -v python3)"
elif [ -n "$CUSTOM_PYTHON" ] && [ -x "$CUSTOM_PYTHON" ]; then
	CTRL_PYTHON="$CUSTOM_PYTHON"
fi
if [ -z "$CTRL_PYTHON" ] || [ ! -f "$LAUNCHER_CTRL" ]; then
	echo "[BossHunter] Could not find Python controller ($LAUNCHER_CTRL)." >&2
	exit 1
fi

CTRL_COMMON_ARGS=(--repo-root "$REPO_ROOT" --web-port "$WEB_PORT" --proxy-port "$PROXY_PORT" --debug-port "$DEBUG_PORT")
if [ -n "$STATE_FILE" ]; then
	CTRL_COMMON_ARGS+=(--state-file "$STATE_FILE")
fi

# Resolve how to invoke bosshunter: CLI command first, then explicit venv Python,
# then python3 on PATH (run as `python3 -m bosshunter.main`). Arrays keep
# interpreters and repository paths that contain spaces intact across calls.
RUNNER=()
RUNNER_PREFIX=()
if [ -n "$CUSTOM_PYTHON" ]; then
	if [ ! -x "$CUSTOM_PYTHON" ]; then
		echo "[BossHunter] Configured Python was not found: $CUSTOM_PYTHON" >&2
		exit 1
	fi
	RUNNER=("$CUSTOM_PYTHON")
	RUNNER_PREFIX=(-m bosshunter.main)
elif command -v bosshunter >/dev/null 2>&1; then
	RUNNER=("$(command -v bosshunter)")
elif [ -x "$REPO_ROOT/.venv/bin/python" ]; then
	# Projects installed inside the repository venv are only importable there.
	RUNNER=("$REPO_ROOT/.venv/bin/python")
	RUNNER_PREFIX=(-m bosshunter.main)
elif command -v python3 >/dev/null 2>&1; then
	RUNNER=("$(command -v python3)")
	RUNNER_PREFIX=(-m bosshunter.main)
else
	echo "[BossHunter] Could not find BossHunter or Python. Install the project first: see docs/QUICKSTART.md (macOS install section)." >&2
	exit 1
fi

# Locate browser app/binary.
CHROME_APP="Microsoft Edge"
# --skip-chrome never launches Chrome, so it must not require Chrome to be installed.
if [ "$SKIP_CHROME" -eq 0 ]; then
	if [ -n "$CUSTOM_BROWSER" ]; then
		CHROME_APP="$CUSTOM_BROWSER"
		if [ ! -e "$CHROME_APP" ] && [ ! -d "/Applications/$CHROME_APP.app" ] && [ ! -d "$HOME/Applications/$CHROME_APP.app" ]; then
			echo "[BossHunter] Configured browser does not exist: $CHROME_APP" >&2
			exit 1
		fi
	elif [ -n "${BOSS_HUNTER_CHROME:-}" ]; then
		CHROME_APP="$BOSS_HUNTER_CHROME"
		if [ ! -e "$CHROME_APP" ] && [ ! -d "/Applications/$CHROME_APP.app" ] && [ ! -d "$HOME/Applications/$CHROME_APP.app" ]; then
			echo "[BossHunter] BOSS_HUNTER_CHROME does not exist: $CHROME_APP" >&2
			exit 1
		fi
	elif [ -d "/Applications/Microsoft Edge.app" ] || [ -d "$HOME/Applications/Microsoft Edge.app" ]; then
		CHROME_APP="Microsoft Edge"
	elif [ -d "/Applications/Google Chrome.app" ] || [ -d "$HOME/Applications/Google Chrome.app" ]; then
		CHROME_APP="Google Chrome"
	elif [ -d "/Applications/ego lite.app" ] || [ -d "$HOME/Applications/ego lite.app" ]; then
		CHROME_APP="ego lite"
	else
		echo "[BossHunter] Could not find Microsoft Edge, Google Chrome, or ego lite. Install a supported Chromium browser or set BOSS_HUNTER_CHROME / --browser." >&2
		exit 1
	fi
fi

# Verify port/instance ownership before launching or reusing any service.
PREFLIGHT_ARGS=("${CTRL_COMMON_ARGS[@]}" --json)
if [ "$SKIP_CHROME" -eq 1 ]; then
	PREFLIGHT_ARGS+=(--skip-browser)
fi
PREFLIGHT_JSON=$("$CTRL_PYTHON" "$LAUNCHER_CTRL" preflight-start "${PREFLIGHT_ARGS[@]}")
PREFLIGHT_RC=$?
if [ "$PREFLIGHT_RC" -ne 0 ]; then
	"$CTRL_PYTHON" -c '
import json, sys
try:
    data = json.loads(sys.argv[1])
    for err in data.get("errors") or []:
        print(f"[BossHunter] {err}", file=sys.stderr)
except Exception:
    print(f"[BossHunter] {sys.argv[1]}", file=sys.stderr)
' "$PREFLIGHT_JSON"
	exit "$PREFLIGHT_RC"
fi

INSTANCE_INFO=$("$CTRL_PYTHON" -c '
import json, sys
data = json.loads(sys.argv[1])
reusable = data.get("reusable") or {}
print(data["instance_id"])
print(data["launch_id"])
print("1" if "workbench" in reusable else "0")
print("1" if "browser" in reusable else "0")
' "$PREFLIGHT_JSON")

INSTANCE_ID=$(printf '%s\n' "$INSTANCE_INFO" | sed -n '1p')
LAUNCH_ID=$(printf '%s\n' "$INSTANCE_INFO" | sed -n '2p')
REUSE_WEB=$(printf '%s\n' "$INSTANCE_INFO" | sed -n '3p')
REUSE_BROWSER=$(printf '%s\n' "$INSTANCE_INFO" | sed -n '4p')

export BOSSHUNTER_INSTANCE_ID="$INSTANCE_ID"
export BOSSHUNTER_LAUNCH_ID="$LAUNCH_ID"
export BOSSHUNTER_BROWSER_PROXY_PORT="$PROXY_PORT"
export BOSSHUNTER_CHROME_PORTS="$DEBUG_PORT,9229,9333"

BROWSER_BIN=""
if [ "$SKIP_CHROME" -eq 0 ]; then
	BROWSER_BIN=$("$CTRL_PYTHON" "$LAUNCHER_CTRL" resolve-browser "$CHROME_APP" 2>/dev/null || true)
fi

LAST_LAUNCHED_BROWSER_PID=""
launch_chrome() {
	# Direct binary execution gives us the exact child PID and start_time for
	# strict ownership verification on shutdown; fall back to `open -na` if needed.
	if [ -f "$CHROME_APP" ]; then
		nohup "$CHROME_APP" "$@" </dev/null >/dev/null 2>&1 &
		LAST_LAUNCHED_BROWSER_PID=$!
	elif [ -n "$BROWSER_BIN" ] && [ -x "$BROWSER_BIN" ]; then
		nohup "$BROWSER_BIN" "$@" </dev/null >/dev/null 2>&1 &
		LAST_LAUNCHED_BROWSER_PID=$!
	else
		open -na "$CHROME_APP" --args "$@"
	fi
}

# Chrome 136+ ignores --remote-debugging-port on the DEFAULT profile, so a
# dedicated --user-data-dir is mandatory. Reuse it for the workbench tab too.
CHROME_PROFILE="$HOME/.bosshunter-chrome"
if [ "$DEBUG_PORT" = "9222" ]; then
	DEBUG_URL="http://127.0.0.1:9222/json/version"
else
	DEBUG_URL="http://127.0.0.1:${DEBUG_PORT}/json/version"
fi
if [ "$WEB_PORT" = "8686" ]; then
	WORKBENCH_URL="http://127.0.0.1:8686/"
else
	WORKBENCH_URL="http://127.0.0.1:${WEB_PORT}/"
fi

BROWSER_PID=""
if [ "$SKIP_CHROME" -eq 0 ]; then
	if [ "$REUSE_BROWSER" = "1" ]; then
		echo "[BossHunter] Reusing verified BossHunter browser instance on port $DEBUG_PORT..."
	else
		echo "[BossHunter] Starting the BossHunter Chrome profile..."
		if [ "$DEBUG_PORT" = "9222" ]; then
			launch_chrome \
				--remote-debugging-port=9222 \
				--user-data-dir="$CHROME_PROFILE" \
				"--bosshunter-instance=$INSTANCE_ID" \
				"--bosshunter-launch-id=$LAUNCH_ID" \
				"https://www.zhipin.com"
		else
			launch_chrome \
				"--remote-debugging-port=$DEBUG_PORT" \
				--user-data-dir="$CHROME_PROFILE" \
				"--bosshunter-instance=$INSTANCE_ID" \
				"--bosshunter-launch-id=$LAUNCH_ID" \
				"https://www.zhipin.com"
		fi
		BROWSER_PID="$LAST_LAUNCHED_BROWSER_PID"

		CHROME_READY=0
		for _ in $(seq 1 20); do
			sleep 0.5
			if curl -fsS --noproxy '127.0.0.1,localhost' --max-time 2 "$DEBUG_URL" >/dev/null 2>&1; then
				CHROME_READY=1
				break
			fi
		done
		if [ "$CHROME_READY" -eq 0 ]; then
			echo "[BossHunter] Warning: Chrome remote debugging did not become ready within 10 seconds." >&2
			echo "[BossHunter] If Chrome was already running with your normal profile, quit it fully and re-run this script." >&2
		fi
	fi
fi

echo "[BossHunter] Starting the Browser Runtime..."
# `bosshunter` on PATH needs no `-m bosshunter.main` prefix, so RUNNER_PREFIX
# stays the empty array declared above. macOS ships bash 3.2, and `set -u`
# treats an empty array expansion as an unbound variable there (fixed only in
# bash 4.4), which aborted the launcher whenever a venv was activated. The
# ${name[@]+...} form expands to nothing for the empty array and to the quoted
# array otherwise, keeping space-containing interpreters intact on bash 4.4+.
if ! "${RUNNER[@]}" ${RUNNER_PREFIX[@]+"${RUNNER_PREFIX[@]}"} connect; then
	echo "[BossHunter] Warning: browser connection check failed with ${RUNNER[0]}; the workbench will still be opened." >&2
fi

WEB_PID=""
if [ "$REUSE_WEB" = "1" ]; then
	echo "[BossHunter] Reusing verified BossHunter workbench on $WORKBENCH_URL..."
	WEB_READY=1
else
	echo "[BossHunter] Starting the local workbench..."
	if [ "$WEB_PORT" = "8686" ]; then
		cd "$REPO_ROOT" && nohup "${RUNNER[@]}" ${RUNNER_PREFIX[@]+"${RUNNER_PREFIX[@]}"} web --no-open </dev/null >/dev/null 2>&1 &
	else
		cd "$REPO_ROOT" && nohup "${RUNNER[@]}" ${RUNNER_PREFIX[@]+"${RUNNER_PREFIX[@]}"} web --no-open --port "$WEB_PORT" </dev/null >/dev/null 2>&1 &
	fi
	WEB_PID=$!

	WEB_READY=0
	for _ in $(seq 1 20); do
		sleep 0.5
		if curl -fsS --noproxy '127.0.0.1,localhost' --max-time 2 "${WORKBENCH_URL}api/health" >/dev/null 2>&1; then
			WEB_READY=1
			break
		fi
	done
	if [ "$WEB_READY" -eq 0 ]; then
		echo "[BossHunter] Warning: the workbench did not answer on $WORKBENCH_URL within 10 seconds (runner: ${RUNNER[0]})." >&2
	fi
fi

# Persist verified PID, launch identity, and executable path for safe shutdown.
RECORD_ARGS=("${CTRL_COMMON_ARGS[@]}" --launch-id "$LAUNCH_ID")
if [ -n "$WEB_PID" ]; then
	RECORD_ARGS+=(--web-pid "$WEB_PID" --web-executable "${RUNNER[0]}")
	if [ "${#RUNNER_PREFIX[@]}" -gt 0 ]; then
		RECORD_ARGS+=(--web-marker "bosshunter.main" --web-marker "web")
	else
		RECORD_ARGS+=(--web-marker "${RUNNER[0]}" --web-marker "web")
	fi
fi
if [ -n "$BROWSER_PID" ] || [ -n "$BROWSER_BIN" ]; then
	[ -n "$BROWSER_PID" ] && RECORD_ARGS+=(--browser-pid "$BROWSER_PID")
	[ -n "$BROWSER_BIN" ] && RECORD_ARGS+=(--browser-executable "$BROWSER_BIN")
	RECORD_ARGS+=(--profile-dir "$CHROME_PROFILE")
fi
if ! "$CTRL_PYTHON" "$LAUNCHER_CTRL" record "${RECORD_ARGS[@]}" >/dev/null; then
	echo "[BossHunter] Error: failed to verify and record instance ownership." >&2
	exit 1
fi

if [ "$SKIP_CHROME" -eq 0 ]; then
	# Ensure BOSS 直聘 is opened if closed or not logged in, and focus workbench inside the dedicated browser.
	if [ "$WEB_READY" -eq 1 ]; then
		curl -sS --noproxy '127.0.0.1,localhost' --max-time 5 -X POST \
			-H 'Content-Type: application/json' \
			-d '{"platform":"workbench","only_if_unlogged":false}' \
			"${WORKBENCH_URL}api/browser/open-platform" >/dev/null 2>&1 || true
		curl -sS --noproxy '127.0.0.1,localhost' --max-time 20 -X POST \
			-H 'Content-Type: application/json' \
			-d '{"platform":"boss","only_if_unlogged":true}' \
			"${WORKBENCH_URL}api/browser/open-platform" >/dev/null 2>&1 || true
		open -a "$CHROME_APP" >/dev/null 2>&1 || true
	else
		# Fallback when workbench was not yet ready: open via the same debug profile.
		launch_chrome \
			--remote-debugging-port="$DEBUG_PORT" \
			--user-data-dir="$CHROME_PROFILE" \
			"$WORKBENCH_URL"
	fi
fi

echo "[BossHunter] BossHunter is ready. Log in manually in the dedicated Chrome window if needed."
