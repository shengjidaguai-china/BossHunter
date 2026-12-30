#!/bin/bash
# Shared helper for macOS BossHunter scripts (Python controller discovery).

bosshunter_resolve_ctrl_python() {
	local repo_root="$1"
	local custom_python="${2:-}"
	local prefer_custom="${3:-0}"

	CTRL_PYTHON=""
	if [ "$prefer_custom" = "1" ] && [ -n "$custom_python" ] && [ -x "$custom_python" ]; then
		CTRL_PYTHON="$custom_python"
	elif [ -x "$repo_root/.venv/bin/python" ]; then
		CTRL_PYTHON="$repo_root/.venv/bin/python"
	elif command -v python3 >/dev/null 2>&1; then
		CTRL_PYTHON="$(command -v python3)"
	elif [ -n "$custom_python" ] && [ -x "$custom_python" ]; then
		CTRL_PYTHON="$custom_python"
	fi
}
