#!/bin/bash
# Builds a native macOS BossHunter.app bundle with double-click start/stop management.
# Automatically selects the system default Chromium browser unless --browser / BOSS_HUNTER_CHROME is given.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
LAUNCHER_CTRL="$REPO_ROOT/src/bosshunter/macos_launcher.py"
APP_PATH="$HOME/Desktop/BossHunter.app"
EXPLICIT_BROWSER="${BOSS_HUNTER_CHROME:-}"

while [ "$#" -gt 0 ]; do
	case "$1" in
		--browser)
			if [ "$#" -lt 2 ]; then
				echo "[BossHunter] --browser requires a value." >&2
				exit 1
			fi
			EXPLICIT_BROWSER="$2"
			shift
			;;
		*)
			echo "[BossHunter] Unknown argument: $1" >&2
			exit 1
			;;
	esac
	shift
done

# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
bosshunter_resolve_ctrl_python "$REPO_ROOT" "" 0
if [ -z "$CTRL_PYTHON" ] || [ ! -f "$LAUNCHER_CTRL" ]; then
	echo "[BossHunter] 无法找到 Python 实例控制器：$LAUNCHER_CTRL" >&2
	exit 1
fi

# Resolve browser via shared controller: explicit override -> system default Chromium -> installed Chromium.
RESOLVE_ARGS=(resolve-browser --shell)
if [ -n "$EXPLICIT_BROWSER" ]; then
	RESOLVE_ARGS+=("$EXPLICIT_BROWSER")
else
	RESOLVE_ARGS+=(--auto)
fi
BROWSER_ENV=$("$CTRL_PYTHON" "$LAUNCHER_CTRL" "${RESOLVE_ARGS[@]}")
eval "$BROWSER_ENV"

# Keep empty when user did not pin --browser so double-clicking BossHunter.app
# always follows the current system default Chromium browser dynamically.
PINNED_BROWSER="$EXPLICIT_BROWSER"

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

# 2. 准备 AppleScript 逻辑（全部端口、状态、浏览器解析统一委托 macos_launcher.py）
cat > "$TMP_DIR/launcher.applescript" <<EOF
set repoDir to "$REPO_ROOT"
set pinnedBrowser to "$PINNED_BROWSER"
set defaultBrowserLabel to "$BROWSER_LABEL"
set startScript to repoDir & "/scripts/macos/start_bosshunter.sh"
set stopScript to repoDir & "/scripts/macos/stop_bosshunter.sh"
set ctrlScript to repoDir & "/src/bosshunter/macos_launcher.py"
set venvPython to repoDir & "/.venv/bin/python"

set ctrlPython to "python3"
try
	do shell script "test -x " & quoted form of venvPython
	set ctrlPython to venvPython
end try

set statusRaw to ""
try
	set statusRaw to do shell script quoted form of ctrlPython & " " & quoted form of ctrlScript & " status --repo-root " & quoted form of repoDir & " --shell"
end try

set isRunning to false
set hasConflict to false
set isBrowserRunning to false
set webPort to "8686"

repeat with lineText in paragraphs of statusRaw
	if lineText is "IS_RUNNING=1" then
		set isRunning to true
	else if lineText is "HAS_CONFLICT=1" then
		set hasConflict to true
	else if lineText is "IS_BROWSER_RUNNING=1" then
		set isBrowserRunning to true
	else if lineText starts with "WEB_PORT=" then
		set webPort to text 10 thru -1 of lineText
	end if
end repeat

set activeBrowser to pinnedBrowser
if activeBrowser is "" then
	try
		set browserEnv to do shell script quoted form of ctrlPython & " " & quoted form of ctrlScript & " resolve-browser --auto --shell"
		repeat with bLine in paragraphs of browserEnv
			if bLine starts with "BROWSER_APP=" then
				set activeBrowser to do shell script "eval " & quoted form of bLine & "; printf '%s' \"\$BROWSER_APP\""
			else if bLine starts with "BROWSER_LABEL=" then
				set defaultBrowserLabel to do shell script "eval " & quoted form of bLine & "; printf '%s' \"\$BROWSER_LABEL\""
			end if
		end repeat
	end try
end if

set launchEnvPrefix to ""
if pinnedBrowser is not "" then
	set launchEnvPrefix to "BOSS_HUNTER_CHROME=" & quoted form of pinnedBrowser & " "
end if

if hasConflict then
	display dialog "检测到端口 " & webPort & " 已被其他服务或非当前目录的实例占用，无法确认属于本 BossHunter 实例。" & return & return & "请先关闭占用程序或改用其他端口启动。" buttons {"确定"} default button "确定" with title "BossHunter" with icon caution
else if isRunning then
	set actionChoice to button returned of (display dialog "BossHunter（当前目录实例）正在后台运行中。" & return & return & "请选择要执行的操作：" buttons {"取消", "打开工作台", "关闭退出"} default button "打开工作台" with title "BossHunter" with icon note)
	if actionChoice is "打开工作台" then
		if isBrowserRunning then
			try
				do shell script quoted form of ctrlPython & " " & quoted form of ctrlScript & " open-ui --web-port " & quoted form of webPort & " --browser " & quoted form of activeBrowser
			on error
				do shell script launchEnvPrefix & "/bin/bash " & quoted form of startScript & " </dev/null >/dev/null 2>&1 &"
			end try
		else
			display notification "正在重新拉起 " & defaultBrowserLabel & " 专用窗口与工作台..." with title "BossHunter"
			do shell script launchEnvPrefix & "/bin/bash " & quoted form of startScript & " </dev/null >/dev/null 2>&1 &"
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
	display notification "正在启动 BossHunter 与 " & defaultBrowserLabel & " 专用窗口..." with title "BossHunter"
	do shell script launchEnvPrefix & "/bin/bash " & quoted form of startScript & " </dev/null >/dev/null 2>&1 &"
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

echo "[BossHunter] 已在桌面成功生成应用：${APP_PATH}（${BROWSER_REASON}）"
