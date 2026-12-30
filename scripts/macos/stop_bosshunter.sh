#!/bin/bash
# BossHunter macOS stop helper.
# Verifies PID, launch identity, executable path, and process start time before
# terminating only processes owned by this BossHunter repository instance.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
LAUNCHER_CTRL="$REPO_ROOT/src/bosshunter/macos_launcher.py"

WEB_PORT="${BOSSHUNTER_WEB_PORT:-8686}"
PROXY_PORT="${BOSSHUNTER_BROWSER_PROXY_PORT:-${CDP_PROXY_PORT:-3456}}"
STATE_FILE="${BOSSHUNTER_STATE_FILE:-}"
CUSTOM_PYTHON=""

while [ "$#" -gt 0 ]; do
	case "$1" in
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
		--state-file)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --state-file requires a value." >&2
				exit 1
			fi
			STATE_FILE="$2"
			shift
			;;
		--python-path)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --python-path requires a value." >&2
				exit 1
			fi
			CUSTOM_PYTHON="$2"
			shift
			;;
		*)
			echo "[BossHunter] Unknown argument: $1" >&2
			exit 1
			;;
	esac
	shift
done

CTRL_PYTHON=""
if [ -n "$CUSTOM_PYTHON" ] && [ -x "$CUSTOM_PYTHON" ]; then
	CTRL_PYTHON="$CUSTOM_PYTHON"
elif [ -x "$REPO_ROOT/.venv/bin/python" ]; then
	CTRL_PYTHON="$REPO_ROOT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
	CTRL_PYTHON="$(command -v python3)"
fi

if [ -z "$CTRL_PYTHON" ] || [ ! -f "$LAUNCHER_CTRL" ]; then
	echo "[BossHunter] 无法找到 Python 实例核验控制器，无法确认进程归属，已拒绝停止。" >&2
	exit 1
fi

echo "[BossHunter] 正在核验并关闭当前 BossHunter 实例服务..."

STOP_ARGS=(stop --repo-root "$REPO_ROOT" --web-port "$WEB_PORT" --proxy-port "$PROXY_PORT")
if [ -n "$STATE_FILE" ]; then
	STOP_ARGS+=(--state-file "$STATE_FILE")
fi

exec "$CTRL_PYTHON" "$LAUNCHER_CTRL" "${STOP_ARGS[@]}"
