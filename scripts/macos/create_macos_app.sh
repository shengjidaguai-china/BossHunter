#!/bin/bash
# Builds a native macOS BossHunter.app bundle with double-click start/stop management.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
APP_PATH="$HOME/Desktop/BossHunter.app"
BROWSER_APP="${BOSS_HUNTER_CHROME:-}"

while [ "$#" -gt 0 ]; do
	case "$1" in
		--browser)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --browser requires a value." >&2
				exit 1
			fi
			BROWSER_APP="$2"
			shift
			;;
		*)
			echo "[BossHunter] Unknown argument: $1" >&2
			exit 1
			;;
	esac
	shift
done

if [ -z "$BROWSER_APP" ]; then
	if [ -d "/Applications/Microsoft Edge.app" ]; then
		BROWSER_APP="/Applications/Microsoft Edge.app"
	elif [ -d "$HOME/Applications/Microsoft Edge.app" ]; then
		BROWSER_APP="$HOME/Applications/Microsoft Edge.app"
	elif [ -d "/Applications/Google Chrome.app" ]; then
		BROWSER_APP="/Applications/Google Chrome.app"
	elif [ -d "$HOME/Applications/Google Chrome.app" ]; then
		BROWSER_APP="$HOME/Applications/Google Chrome.app"
	elif [ -d "/Applications/ego lite.app" ]; then
		BROWSER_APP="/Applications/ego lite.app"
	elif [ -d "$HOME/Applications/ego lite.app" ]; then
		BROWSER_APP="$HOME/Applications/ego lite.app"
	else
		echo "[BossHunter] 未找到 Microsoft Edge、Google Chrome 或 ego lite。" >&2
		exit 1
	fi
fi

if [ ! -e "$BROWSER_APP" ] && [ ! -d "/Applications/$BROWSER_APP.app" ] && [ ! -d "$HOME/Applications/$BROWSER_APP.app" ]; then
	echo "[BossHunter] 指定的浏览器不存在: $BROWSER_APP" >&2
	exit 1
fi

BROWSER_LABEL="$(basename "$BROWSER_APP" .app)"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/bosshunter_app_build.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

# 1. 准备应用图标
if [ -f "$REPO_ROOT/assets/bosshunter.ico" ]; then
	sips -s format png "$REPO_ROOT/assets/bosshunter.ico" --out "$TMP_DIR/icon.png" >/dev/null 2>&1 || true
	mkdir -p "$TMP_DIR/BossHunter.iconset"
	sips -z 16 16     "$TMP_DIR/icon.png" --out "$TMP_DIR/BossHunter.iconset/icon_16x16.png" >/dev/null 2>&1 || true
	sips -z 32 32     "$TMP_DIR/icon.png" --out "$TMP_DIR/BossHunter.iconset/icon_16x16@2x.png" >/dev/null 2>&1 || true
	sips -z 32 32     "$TMP_DIR/icon.png" --out "$TMP_DIR/BossHunter.iconset/icon_32x32.png" >/dev/null 2>&1 || true
	sips -z 64 64     "$TMP_DIR/icon.png" --out "$TMP_DIR/BossHunter.iconset/icon_32x32@2x.png" >/dev/null 2>&1 || true
	sips -z 128 128   "$TMP_DIR/icon.png" --out "$TMP_DIR/BossHunter.iconset/icon_128x128.png" >/dev/null 2>&1 || true
	sips -z 256 256   "$TMP_DIR/icon.png" --out "$TMP_DIR/BossHunter.iconset/icon_128x128@2x.png" >/dev/null 2>&1 || true
	sips -z 256 256   "$TMP_DIR/icon.png" --out "$TMP_DIR/BossHunter.iconset/icon_256x256.png" >/dev/null 2>&1 || true
	sips -z 512 512   "$TMP_DIR/icon.png" --out "$TMP_DIR/BossHunter.iconset/icon_256x256@2x.png" >/dev/null 2>&1 || true
	iconutil -c icns "$TMP_DIR/BossHunter.iconset" -o "$TMP_DIR/applet.icns" >/dev/null 2>&1 || true
fi

# 2. 准备 AppleScript 逻辑
cat > "$TMP_DIR/launcher.applescript" <<EOF
set repoDir to "$REPO_ROOT"
set browserApp to "$BROWSER_APP"
set startScript to repoDir & "/scripts/macos/start_bosshunter.sh"
set stopScript to repoDir & "/scripts/macos/stop_bosshunter.sh"
set ctrlScript to repoDir & "/src/bosshunter/macos_launcher.py"
set venvPython to repoDir & "/.venv/bin/python"
set profileDir to POSIX path of (path to home folder) & ".bosshunter-chrome"

set ctrlPython to "python3"
try
	do shell script "test -x " & quoted form of venvPython
	set ctrlPython to venvPython
end try

set statusJson to ""
try
	set statusJson to do shell script quoted form of ctrlPython & " " & quoted form of ctrlScript & " status --repo-root " & quoted form of repoDir & " --json"
end try

set isRunning to false
set hasConflict to false
set isBrowserRunning to false
if statusJson contains "\"running\": true" then
	set isRunning to true
else if statusJson contains "\"conflict\": true" then
	set hasConflict to true
end if
if statusJson contains "\"browser_running\": true" then
	set isBrowserRunning to true
end if

if hasConflict then
	display dialog "检测到端口 8686 已被其他服务或非当前目录的实例占用，无法确认属于本 BossHunter 实例。" & return & return & "请先关闭占用程序或改用其他端口启动。" buttons {"确定"} default button "确定" with title "BossHunter" with icon caution
else if isRunning then
	set actionChoice to button returned of (display dialog "BossHunter（当前目录实例）正在后台运行中。" & return & return & "请选择要执行的操作：" buttons {"取消", "打开工作台", "关闭退出"} default button "打开工作台" with title "BossHunter" with icon note)
	if actionChoice is "打开工作台" then
		if isBrowserRunning then
			try
				do shell script "curl -sS --noproxy '127.0.0.1,localhost' --max-time 5 -X POST -H 'Content-Type: application/json' -d '{\"platform\":\"workbench\",\"only_if_unlogged\":false}' http://127.0.0.1:8686/api/browser/open-platform >/dev/null 2>&1 || true"
				do shell script "curl -sS --noproxy '127.0.0.1,localhost' --max-time 20 -X POST -H 'Content-Type: application/json' -d '{\"platform\":\"boss\",\"only_if_unlogged\":true}' http://127.0.0.1:8686/api/browser/open-platform >/dev/null 2>&1 || true"
				do shell script "open -a " & quoted form of browserApp
			on error
				do shell script "open -na " & quoted form of browserApp & " --args --remote-debugging-port=9222 --user-data-dir=" & quoted form of profileDir & " " & quoted form of "http://127.0.0.1:8686/"
			end try
		else
			display notification "正在重新拉起 ${BROWSER_LABEL} 专用窗口与工作台..." with title "BossHunter"
			do shell script "BOSS_HUNTER_CHROME=" & quoted form of browserApp & " /bin/bash " & quoted form of startScript & " </dev/null >/dev/null 2>&1 &"
		end if
	else if actionChoice is "关闭退出" then
		try
			do shell script "/bin/bash " & quoted form of stopScript
			display notification "BossHunter 服务已安全关闭。" with title "BossHunter"
		on error errMsg
			display dialog "关闭 BossHunter 时未能确认部分进程归属，已保护其他服务不予误杀：" & return & return & errMsg buttons {"确定"} default button "确定" with title "BossHunter" with icon caution
		end try
	end if
else
	display notification "正在启动 BossHunter 与 ${BROWSER_LABEL} 专用窗口..." with title "BossHunter"
	do shell script "BOSS_HUNTER_CHROME=" & quoted form of browserApp & " /bin/bash " & quoted form of startScript & " </dev/null >/dev/null 2>&1 &"
end if
EOF

# 3. 编译生成 .app
rm -rf "$APP_PATH"
osacompile -o "$APP_PATH" "$TMP_DIR/launcher.applescript"

# 4. 替换 App 图标
if [ -f "$TMP_DIR/applet.icns" ]; then
	cp "$TMP_DIR/applet.icns" "$APP_PATH/Contents/Resources/applet.icns"
	touch "$APP_PATH"
fi

echo "[BossHunter] 已在桌面成功生成应用：${APP_PATH}（浏览器：${BROWSER_APP}）"

