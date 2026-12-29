#!/bin/bash
# BossHunter macOS stop helper.
# Stops the local workbench (port 8686), CDP proxy (port 3456), and background processes.

set -u

echo "[BossHunter] 正在关闭 BossHunter 服务..."

# 1. 查找并停止占用 8686 (web) 和 3456 (cdp-proxy) 的端口进程
PIDS=$(lsof -ti :8686 -ti :3456 2>/dev/null || true)
if [ -n "$PIDS" ]; then
	kill $PIDS 2>/dev/null || true
	sleep 0.5
	REMAINING=$(lsof -ti :8686 -ti :3456 2>/dev/null || true)
	if [ -n "$REMAINING" ]; then
		kill -9 $REMAINING 2>/dev/null || true
	fi
fi

# 2. 终止可能残留的后台进程与 BossHunter 专用调试浏览器（不影响个人日常浏览器）
pkill -f "bosshunter\.main web" 2>/dev/null || true
pkill -f "cdp-proxy\.mjs" 2>/dev/null || true
pkill -f "user-data-dir=.*\.bosshunter-chrome" 2>/dev/null || true

echo "[BossHunter] 服务已完全关闭。"

