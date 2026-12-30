#!/bin/bash
# BossHunter macOS one-click launcher.
# Mirrors scripts/windows/start_bosshunter.ps1:
#   ownership preflight + system-default Chromium discovery -> dedicated debug profile -> Browser Runtime -> local workbench -> instance record.
#
# Usage: ./start_bosshunter.sh [--skip-chrome] [--python-path /path/to/python] [--browser /path/or/app] [--port 8686] [--proxy-port 3456] [--profile-dir DIR]

set -u

SKIP_CHROME=0
CUSTOM_PYTHON=""
CUSTOM_BROWSER="${BOSS_HUNTER_CHROME:-}"
WEB_PORT="${BOSSHUNTER_WEB_PORT:-8686}"
PROXY_PORT="${BOSSHUNTER_BROWSER_PROXY_PORT:-${CDP_PROXY_PORT:-3456}}"
DEBUG_PORT="${BOSSHUNTER_DEBUG_PORT:-9222}"
CHROME_PROFILE="${BOSSHUNTER_CHROME_PROFILE:-$HOME/.bosshunter-chrome}"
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
		--proxy-port)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --proxy-port requires a value." >&2
				exit 1
			fi
			PROXY_PORT="$2"
			shift
			;;
		--profile-dir)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --profile-dir requires a value." >&2
				exit 1
			fi
			CHROME_PROFILE="$2"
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

# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
# Controller uses standard library only and stays independent of test --python-path shims.
bosshunter_resolve_ctrl_python "$REPO_ROOT" "$CUSTOM_PYTHON" 0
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

# Single-call ownership preflight + system-default Chromium browser discovery.
PREFLIGHT_ARGS=("${CTRL_COMMON_ARGS[@]}" --shell)
if [ "$SKIP_CHROME" -eq 1 ]; then
	PREFLIGHT_ARGS+=(--skip-browser)
elif [ -n "$CUSTOM_BROWSER" ]; then
	PREFLIGHT_ARGS+=(--browser "$CUSTOM_BROWSER")
fi

CHROME_APP=""
BROWSER_BIN=""
BROWSER_LABEL=""
BROWSER_REASON=""
INSTANCE_ID=""
LAUNCH_ID=""
REUSE_WEB="0"
REUSE_BROWSER="0"

PREFLIGHT_ENV=$("$CTRL_PYTHON" "$LAUNCHER_CTRL" preflight-start "${PREFLIGHT_ARGS[@]}")
PREFLIGHT_RC=$?
if [ "$PREFLIGHT_RC" -ne 0 ]; then
	exit "$PREFLIGHT_RC"
fi
eval "$PREFLIGHT_ENV"

if [ "$SKIP_CHROME" -eq 0 ] && [ -n "$BROWSER_REASON" ]; then
	echo "[BossHunter] $BROWSER_REASON"
fi

export BOSSHUNTER_INSTANCE_ID="$INSTANCE_ID"
export BOSSHUNTER_LAUNCH_ID="$LAUNCH_ID"
export BOSSHUNTER_BROWSER_PROXY_PORT="$PROXY_PORT"
export BOSSHUNTER_CHROME_PORTS="$DEBUG_PORT,9229,9333"
export BOSSHUNTER_CHROME_PROFILE="$CHROME_PROFILE"
export BOSSHUNTER_BROWSER_LABEL="$BROWSER_LABEL"
export BOSSHUNTER_CHROME_PROFILE="$CHROME_PROFILE"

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

# Chrome/Edge 136+ ignores --remote-debugging-port on the DEFAULT profile, so a
# dedicated --user-data-dir is mandatory. Reuse it for the workbench tab too.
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
		echo "[BossHunter] Starting dedicated Chromium profile (${BROWSER_LABEL:-$CHROME_APP})..."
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
			echo "[BossHunter] Warning: Chromium remote debugging did not become ready within 10 seconds." >&2
			echo "[BossHunter] If the browser was already running with a conflicting lock, try another Chromium browser via --browser." >&2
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
		"$CTRL_PYTHON" "$LAUNCHER_CTRL" open-ui --web-port "$WEB_PORT" --browser "$CHROME_APP" >/dev/null 2>&1 || true
	else
		launch_chrome \
			--remote-debugging-port="$DEBUG_PORT" \
			--user-data-dir="$CHROME_PROFILE" \
			"$WORKBENCH_URL"
	fi
fi

echo "[BossHunter] BossHunter is ready. Log in manually in the dedicated Chromium window if needed."
