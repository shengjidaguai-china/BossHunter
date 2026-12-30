"""macOS launcher instance tracking, system-default Chromium discovery, and safe lifecycle control.

This module intentionally uses only the Python standard library so it works
with any system Python 3 interpreter as well as the repository virtualenv.
"""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import signal
import subprocess
import sys
import time
from typing import Any, Callable, Protocol
import urllib.error
import urllib.request
import uuid

if __package__ in {None, ""}:
    _src_root = str(Path(__file__).resolve().parents[1])
    if _src_root not in sys.path:
        sys.path.insert(0, _src_root)

from bosshunter.launcher_common import (
    instance_id as compute_instance_id,
    probe_debug_port as _probe_debug_port,
    probe_proxy_health as _probe_proxy_health,
    probe_workbench_health as _probe_workbench_health,
    read_json_private,
    remove_private_file,
    write_json_atomic_private,
)

DEFAULT_WEB_PORT = 8686
DEFAULT_PROXY_PORT = 3456
DEFAULT_DEBUG_PORT = 9222
STATE_RELATIVE_PATH = Path("data") / ".bosshunter-macos-instance.json"

_PS_LINE_RE = re.compile(
    r"^\s*([A-Z][a-z]{2}\s+[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4})\s+(.*)$"
)

# Known Chromium-based macOS browsers: bundle_id -> (display_name, supports_isolated_debug, fallback_priority)
KNOWN_CHROMIUM_BUNDLES: dict[str, tuple[str, bool, int]] = {
    "com.google.Chrome": ("Google Chrome", True, 10),
    "com.microsoft.edgemac": ("Microsoft Edge", True, 20),
    "org.chromium.Chromium": ("Chromium", True, 30),
    "com.brave.Browser": ("Brave Browser", True, 40),
    "com.vivaldi.Vivaldi": ("Vivaldi", True, 50),
    "com.operasoftware.Opera": ("Opera", True, 60),
    "com.operasoftware.OperaGX": ("Opera GX", True, 65),
    "com.citrolabs.ego.lite": ("ego lite", True, 70),
    "com.citrolabs.ego": ("ego", True, 72),
    "com.google.Chrome.beta": ("Google Chrome Beta", True, 80),
    "com.microsoft.edgemac.Beta": ("Microsoft Edge Beta", True, 82),
    "com.google.Chrome.canary": ("Google Chrome Canary", True, 85),
    "com.google.Chrome.dev": ("Google Chrome Dev", True, 88),
    "com.microsoft.edgemac.Dev": ("Microsoft Edge Dev", True, 90),
    "org.thorium.Thorium": ("Thorium", True, 92),
    "net.imput.helium": ("Helium", True, 94),
    # Arc is Chromium-based but does not reliably support isolated --user-data-dir remote debugging.
    "company.thebrowser.Browser": ("Arc", False, 999),
}

NON_CHROMIUM_BUNDLES: set[str] = {
    "com.apple.Safari",
    "com.apple.SafariTechnologyPreview",
    "org.mozilla.firefox",
    "org.mozilla.firefoxdeveloperedition",
    "org.mozilla.nightly",
    "app.zen-browser.zen",
    "com.kagi.kagimacOS",
    "org.torproject.torbrowser",
}

_EXCLUDED_EMBEDDED_FRAMEWORKS = {
    "Electron Framework.framework",
    "Chromium Embedded Framework.framework",
}

_CHROMIUM_FRAMEWORK_MARKERS = (
    "chromium framework",
    "chrome framework",
    "edge framework",
    "brave framework",
    "vivaldi framework",
    "opera framework",
    "ego framework",
)

_LIBSYSTEM: ctypes.CDLL | None = None
_LIBSYSTEM_CHECKED = False


def _proc_pidpath(pid: int) -> str:
    """Fast, zero-subprocess executable path lookup on macOS via libproc."""
    global _LIBSYSTEM, _LIBSYSTEM_CHECKED
    if sys.platform != "darwin" or pid <= 0:
        return ""
    if not _LIBSYSTEM_CHECKED:
        _LIBSYSTEM_CHECKED = True
        try:
            lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            lib.proc_pidpath.restype = ctypes.c_int
            _LIBSYSTEM = lib
        except OSError:
            _LIBSYSTEM = None
    if _LIBSYSTEM is None:
        return ""
    buf = ctypes.create_string_buffer(4096)
    length = _LIBSYSTEM.proc_pidpath(pid, buf, len(buf))
    if length <= 0:
        return ""
    return buf.raw[:length].decode("utf-8", errors="replace").strip()


def default_state_path(repo_root: Path | str) -> Path:
    return Path(repo_root).resolve() / STATE_RELATIVE_PATH


def normalize_start_time(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def expand_executable_candidates(executable_path: str | Path) -> list[str]:
    """Return raw, resolved, macOS Framework Python, and shebang-interpreter paths."""
    raw = str(executable_path).strip()
    if not raw:
        return []
    candidates: list[str] = []

    def _add(item: str) -> None:
        if item and item not in candidates:
            candidates.append(item)

    path = Path(raw)
    _add(os.path.abspath(raw))
    try:
        resolved = path.resolve()
        _add(str(resolved))
    except OSError:
        resolved = path

    # macOS framework Python (e.g. Homebrew) re-execs Python.app/Contents/MacOS/Python.
    framework_python = resolved.parent.parent / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
    if framework_python.is_file():
        _add(str(framework_python))
        try:
            _add(str(framework_python.resolve()))
        except OSError:
            pass

    # Console scripts (e.g. `.venv/bin/bosshunter`) appear under their `#!` interpreter in `ps`.
    try:
        if path.is_file():
            with open(path, "rb") as handle:
                first_line = handle.readline(512)
            if first_line.startswith(b"#!"):
                shebang = first_line[2:].decode("utf-8", errors="ignore").strip()
                parts = shlex.split(shebang)
                if parts:
                    interp = parts[1] if Path(parts[0]).name == "env" and len(parts) > 1 else parts[0]
                    _add(os.path.abspath(interp))
                    try:
                        _add(str(Path(interp).resolve()))
                    except OSError:
                        pass
    except OSError:
        pass
    return candidates


@dataclass(frozen=True)
class BrowserCandidate:
    app_path: str
    executable: str
    display_name: str
    bundle_id: str = ""
    is_chromium: bool = True
    supports_isolated_debug: bool = True
    source: str = "fallback"  # "explicit" | "system_default" | "fallback"
    reason: str = ""
    fallback_priority: int = 100


def _read_app_plist(app_path: Path) -> dict[str, Any] | None:
    plist_path = app_path / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return None
    try:
        data = plistlib.loads(plist_path.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _declares_http_https(info: dict[str, Any]) -> bool:
    schemes: set[str] = set()
    for url_type in info.get("CFBundleURLTypes") or []:
        if not isinstance(url_type, dict):
            continue
        for scheme in url_type.get("CFBundleURLSchemes") or []:
            schemes.add(str(scheme).strip().lower())
    return "http" in schemes and "https" in schemes


def _has_chromium_bundle_structure(app_path: Path) -> bool:
    """Detect Chromium-based macOS browsers generically without false-matching Electron/CEF apps."""
    frameworks_dir = app_path / "Contents" / "Frameworks"
    if not frameworks_dir.is_dir():
        return False
    try:
        entries = list(frameworks_dir.iterdir())
    except OSError:
        return False

    names = {entry.name for entry in entries}
    if names & _EXCLUDED_EMBEDDED_FRAMEWORKS:
        return False

    for entry in entries:
        if not entry.name.endswith(".framework"):
            continue
        lower_name = entry.name.lower()
        if any(marker in lower_name for marker in _CHROMIUM_FRAMEWORK_MARKERS):
            return True
        helpers_dirs = [
            entry / "Versions" / "Current" / "Helpers",
            entry / "Helpers",
        ]
        for helpers_dir in helpers_dirs:
            if not helpers_dir.is_dir():
                continue
            try:
                helper_names = [child.name for child in helpers_dir.iterdir()]
            except OSError:
                continue
            has_renderer = any("Helper (Renderer).app" in name for name in helper_names)
            has_gpu = any("Helper (GPU).app" in name for name in helper_names)
            if (has_renderer and has_gpu) or "chrome_crashpad_handler" in helper_names:
                return True
    return False


def inspect_browser_bundle(app_path: Path) -> BrowserCandidate | None:
    """Inspect a macOS ``.app`` bundle and classify whether it is a Chromium browser."""
    if not (app_path.is_dir() and app_path.name.endswith(".app")):
        return None
    info = _read_app_plist(app_path)
    if not info:
        return None
    exe_name = str(info.get("CFBundleExecutable") or "").strip()
    if not exe_name:
        return None
    exe_path = app_path / "Contents" / "MacOS" / exe_name
    if not exe_path.is_file():
        return None

    bundle_id = str(info.get("CFBundleIdentifier") or "").strip()
    display_name = str(
        info.get("CFBundleDisplayName") or info.get("CFBundleName") or app_path.stem
    ).strip()

    if bundle_id in KNOWN_CHROMIUM_BUNDLES:
        known_name, supports_debug, priority = KNOWN_CHROMIUM_BUNDLES[bundle_id]
        return BrowserCandidate(
            app_path=str(app_path),
            executable=str(exe_path),
            display_name=known_name,
            bundle_id=bundle_id,
            is_chromium=True,
            supports_isolated_debug=supports_debug,
            fallback_priority=priority,
        )

    if bundle_id in NON_CHROMIUM_BUNDLES:
        return BrowserCandidate(
            app_path=str(app_path),
            executable=str(exe_path),
            display_name=display_name,
            bundle_id=bundle_id,
            is_chromium=False,
            supports_isolated_debug=False,
            fallback_priority=999,
        )

    is_chromium = _declares_http_https(info) and _has_chromium_bundle_structure(app_path)
    return BrowserCandidate(
        app_path=str(app_path),
        executable=str(exe_path),
        display_name=display_name,
        bundle_id=bundle_id,
        is_chromium=is_chromium,
        supports_isolated_debug=is_chromium,
        fallback_priority=150 if is_chromium else 999,
    )


def _default_app_dirs() -> list[Path]:
    return [Path("/Applications"), Path.home() / "Applications"]


def _find_app_by_bundle_id(bundle_id: str, app_dirs: list[Path]) -> Path | None:
    target = bundle_id.strip().lower()
    if not target:
        return None
    for base in app_dirs:
        if not base.is_dir():
            continue
        try:
            apps = sorted(base.glob("*.app"))
        except OSError:
            continue
        for app in apps:
            info = _read_app_plist(app)
            if info and str(info.get("CFBundleIdentifier") or "").strip().lower() == target:
                return app
    return None


def detect_macos_default_browser_app(app_dirs: list[Path] | None = None) -> Path | None:
    """Return the macOS system default HTTPS browser ``.app`` path, if resolvable."""
    dirs = app_dirs if app_dirs is not None else _default_app_dirs()
    ls_plist = (
        Path.home()
        / "Library"
        / "Preferences"
        / "com.apple.LaunchServices"
        / "com.apple.launchservices.secure.plist"
    )
    if ls_plist.is_file():
        try:
            data = plistlib.loads(ls_plist.read_bytes())
            handlers = data.get("LSHandlers") if isinstance(data, dict) else None
            if isinstance(handlers, list):
                preferred_bundle = ""
                for scheme in ("https", "http"):
                    for handler in handlers:
                        if not isinstance(handler, dict):
                            continue
                        if str(handler.get("LSHandlerURLScheme") or "").lower() == scheme:
                            role = str(handler.get("LSHandlerRoleAll") or "").strip()
                            if role:
                                preferred_bundle = role
                                break
                    if preferred_bundle:
                        break
                if preferred_bundle:
                    found = _find_app_by_bundle_id(preferred_bundle, dirs)
                    if found is not None:
                        return found
        except (OSError, plistlib.InvalidFileException, ValueError):
            pass

    if sys.platform != "darwin":
        return None
    try:
        res = subprocess.run(
            [
                "osascript",
                "-l",
                "JavaScript",
                "-e",
                (
                    'ObjC.import("AppKit");'
                    'var u = $.NSWorkspace.sharedWorkspace.URLForApplicationToOpenURL('
                    '$.NSURL.URLWithString("https://www.zhipin.com"));'
                    "u ? u.path.js : '';"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        raw = res.stdout.strip()
        if res.returncode == 0 and raw:
            candidate = Path(raw)
            if candidate.exists():
                return candidate
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def resolve_browser_app_binary(browser_spec: str) -> tuple[str, list[str]]:
    """Resolve a macOS browser name, ``.app`` bundle, or binary into an executable path."""
    spec = str(browser_spec or "").strip()
    if not spec:
        raise ValueError("浏览器路径不能为空")

    candidate_paths: list[Path] = [Path(spec)]
    if not spec.endswith(".app") and "/" not in spec:
        candidate_paths.extend(
            [
                Path("/Applications") / f"{spec}.app",
                Path.home() / "Applications" / f"{spec}.app",
            ]
        )

    for candidate in candidate_paths:
        if candidate.is_dir() and candidate.name.endswith(".app"):
            inspected = inspect_browser_bundle(candidate)
            if inspected is not None:
                return inspected.executable, expand_executable_candidates(inspected.executable)
        elif candidate.is_file():
            return str(candidate), expand_executable_candidates(candidate)

    raise FileNotFoundError(f"无法定位可执行浏览器二进制文件：{spec}")


def select_chromium_browser(
    explicit_spec: str | None = None,
    *,
    default_app_detector: Callable[[], Path | None] | None = None,
    app_dirs: list[Path] | None = None,
) -> BrowserCandidate:
    """Select the browser to launch: explicit override -> system default Chromium -> installed Chromium."""
    dirs = app_dirs if app_dirs is not None else _default_app_dirs()

    if explicit_spec and str(explicit_spec).strip():
        spec = str(explicit_spec).strip()
        candidate_paths: list[Path] = [Path(spec)]
        if not spec.endswith(".app") and "/" not in spec:
            candidate_paths.extend(base / f"{spec}.app" for base in dirs)
        for path in candidate_paths:
            if path.is_dir() and path.name.endswith(".app"):
                inspected = inspect_browser_bundle(path)
                if inspected is not None:
                    return BrowserCandidate(
                        app_path=inspected.app_path,
                        executable=inspected.executable,
                        display_name=inspected.display_name,
                        bundle_id=inspected.bundle_id,
                        is_chromium=inspected.is_chromium,
                        supports_isolated_debug=inspected.supports_isolated_debug,
                        source="explicit",
                        reason=f"已使用指定浏览器：{inspected.display_name}",
                        fallback_priority=inspected.fallback_priority,
                    )
            elif path.is_file():
                return BrowserCandidate(
                    app_path=str(path),
                    executable=str(path),
                    display_name=path.stem,
                    source="explicit",
                    reason=f"已使用指定浏览器可执行文件：{path.name}",
                )
        raise FileNotFoundError(f"指定的浏览器不存在或无法解析：{spec}")

    detector = default_app_detector or (lambda: detect_macos_default_browser_app(dirs))
    default_app = detector()
    default_skip_note = ""
    if default_app is not None:
        inspected_default = inspect_browser_bundle(default_app)
        if inspected_default is not None:
            if inspected_default.is_chromium and inspected_default.supports_isolated_debug:
                return BrowserCandidate(
                    app_path=inspected_default.app_path,
                    executable=inspected_default.executable,
                    display_name=inspected_default.display_name,
                    bundle_id=inspected_default.bundle_id,
                    is_chromium=True,
                    supports_isolated_debug=True,
                    source="system_default",
                    reason=f"已选用系统默认 Chromium 浏览器：{inspected_default.display_name}",
                    fallback_priority=0,
                )
            if inspected_default.is_chromium and not inspected_default.supports_isolated_debug:
                default_skip_note = f"系统默认浏览器 {inspected_default.display_name} 不支持独立调试配置目录，"
            else:
                default_skip_note = f"系统默认浏览器 {inspected_default.display_name} 非 Chromium 内核，"

    discovered: list[BrowserCandidate] = []
    seen_apps: set[str] = set()
    for base in dirs:
        if not base.is_dir():
            continue
        try:
            apps = sorted(base.glob("*.app"))
        except OSError:
            continue
        for app in apps:
            key = str(app.resolve())
            if key in seen_apps:
                continue
            seen_apps.add(key)
            inspected = inspect_browser_bundle(app)
            if inspected and inspected.is_chromium and inspected.supports_isolated_debug:
                discovered.append(inspected)

    if not discovered:
        raise FileNotFoundError(
            "未找到可用的 Chromium 内核浏览器（支持 Chrome、Microsoft Edge、Chromium、Brave、Vivaldi、Opera、ego lite 等）。"
            "请先安装任意 Chromium 内核浏览器，或通过 --browser / BOSS_HUNTER_CHROME 指定路径。"
        )

    discovered.sort(key=lambda item: (item.fallback_priority, item.display_name.lower()))
    chosen = discovered[0]
    return BrowserCandidate(
        app_path=chosen.app_path,
        executable=chosen.executable,
        display_name=chosen.display_name,
        bundle_id=chosen.bundle_id,
        is_chromium=True,
        supports_isolated_debug=True,
        source="fallback",
        reason=f"{default_skip_note}已自动回退选用 Chromium 浏览器：{chosen.display_name}",
        fallback_priority=chosen.fallback_priority,
    )


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    start_time: str
    args: str
    executable: str = ""


@dataclass(frozen=True)
class VerificationResult:
    status: str  # "verified" | "dead" | "reused" | "mismatch" | "unverified"
    reason: str
    info: ProcessInfo | None = None


@dataclass(frozen=True)
class RoleSpec:
    role: str
    label: str
    probe_method: str | None = None
    launch_id_key: str = ""
    require_instance_match: bool = False


ROLE_SPECS: dict[str, RoleSpec] = {
    "workbench": RoleSpec(
        role="workbench",
        label="工作台",
        probe_method="probe_workbench_health",
        launch_id_key="launch_id",
        require_instance_match=True,
    ),
    "cdp_proxy": RoleSpec(
        role="cdp_proxy",
        label="CDP 代理",
        probe_method="probe_proxy_health",
        launch_id_key="launchId",
        require_instance_match=False,
    ),
    "browser": RoleSpec(
        role="browser",
        label="浏览器",
        probe_method="probe_debug_port",
    ),
}


class SystemProtocol(Protocol):
    def inspect_process(self, pid: int) -> ProcessInfo | None: ...

    def listening_pids(self, port: int) -> list[int]: ...

    def probe_workbench_health(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]: ...

    def probe_proxy_health(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]: ...

    def probe_debug_port(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]: ...

    def send_signal(self, pid: int, sig: int) -> None: ...

    def sleep(self, seconds: float) -> None: ...

    def monotonic(self) -> float: ...


class MacOSSystem:
    """Real POSIX / macOS process, socket, and HTTP probe implementation."""

    def inspect_process(self, pid: int) -> ProcessInfo | None:
        if pid <= 0:
            return None
        try:
            os.kill(pid, 0)
        except (ProcessLookupError, PermissionError):
            return None

        env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
        try:
            res = subprocess.run(
                ["ps", "-ww", "-p", str(pid), "-o", "lstart=,args="],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if res.returncode != 0 or not res.stdout.strip():
            return None
        line = res.stdout.strip().splitlines()[0]
        match = _PS_LINE_RE.match(line)
        if not match:
            return None
        start_time = normalize_start_time(match.group(1))
        args = match.group(2).strip()
        executable = self._process_txt_path(pid)
        return ProcessInfo(pid=pid, start_time=start_time, args=args, executable=executable)

    @staticmethod
    def _process_txt_path(pid: int) -> str:
        fast_path = _proc_pidpath(pid)
        if fast_path:
            return fast_path
        try:
            res = subprocess.run(
                ["lsof", "-nP", "-p", str(pid), "-a", "-d", "txt", "-Fn"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        if res.returncode != 0:
            return ""
        for raw_line in res.stdout.splitlines():
            if raw_line.startswith("n/"):
                return raw_line[1:].strip()
        return ""

    def listening_pids(self, port: int) -> list[int]:
        if not 1 <= port <= 65535:
            return []
        try:
            res = subprocess.run(
                ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        pids: list[int] = []
        for token in res.stdout.split():
            try:
                pid = int(token.strip())
            except ValueError:
                continue
            if pid > 0 and pid not in pids:
                pids.append(pid)
        return pids

    def probe_workbench_health(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]:
        return _probe_workbench_health(port, timeout=timeout)

    def probe_proxy_health(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]:
        return _probe_proxy_health(port, timeout=timeout)

    def probe_debug_port(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]:
        return _probe_debug_port(port, timeout=timeout)

    def send_signal(self, pid: int, sig: int) -> None:
        os.kill(pid, sig)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def monotonic(self) -> float:
        return time.monotonic()


def save_instance_state(state_path: Path, state: dict[str, Any]) -> None:
    """Atomically persist instance metadata with owner-only permissions."""
    write_json_atomic_private(state_path, state)


def load_instance_state(state_path: Path, expected_instance_id: str) -> tuple[str, dict[str, Any] | None, str]:
    """Load and validate an instance state file."""
    status, data, reason = read_json_private(state_path)
    if status != "ok":
        return status, None, reason.replace("状态文件", "实例状态文件")

    if (
        not isinstance(data, dict)
        or data.get("version") != 1
        or data.get("instance_id") != expected_instance_id
        or not isinstance(data.get("launch_id"), str)
        or not data["launch_id"].strip()
        or not isinstance(data.get("processes"), dict)
    ):
        return "invalid", None, "实例状态文件缺少有效的 instance_id、launch_id 或进程记录"
    return "ok", data, ""


def remove_instance_state(state_path: Path) -> None:
    remove_private_file(state_path)


def _executable_matches(info: ProcessInfo, expected_executables: list[str]) -> bool:
    candidates: set[str] = set()
    for item in expected_executables:
        raw = str(item or "").strip()
        if not raw:
            continue
        candidates.add(raw)
        try:
            candidates.add(str(Path(raw).resolve()))
        except OSError:
            pass
    if not candidates:
        return False

    if info.executable:
        exec_candidates = {info.executable}
        try:
            exec_candidates.add(str(Path(info.executable).resolve()))
        except OSError:
            pass
        if exec_candidates & candidates:
            return True

    args = info.args.lstrip()
    for cand in candidates:
        if args == cand or args.startswith(cand + " "):
            return True
    return False


def _merge_executable_candidates(initial: list[str], extra_path: str) -> list[str]:
    merged = list(initial)
    if extra_path:
        for cand in expand_executable_candidates(extra_path):
            if cand not in merged:
                merged.append(cand)
    return merged


def verify_managed_process(
    role: str,
    entry: dict[str, Any],
    *,
    expected_instance_id: str,
    system: SystemProtocol,
    check_health: bool = True,
    check_listeners: bool = True,
) -> VerificationResult:
    """Verify PID, launch identity, executable path, and start_time for one process."""
    if not isinstance(entry, dict):
        return VerificationResult("unverified", f"{role} 记录结构无效")

    pid = entry.get("pid")
    launch_id = str(entry.get("launch_id") or "").strip()
    start_time = normalize_start_time(entry.get("start_time"))
    expected_executables = entry.get("expected_executables")
    if not isinstance(expected_executables, list) or not expected_executables:
        single_exe = str(entry.get("executable") or "").strip()
        expected_executables = [single_exe] if single_exe else []
    cmd_markers = [str(m) for m in (entry.get("cmd_markers") or []) if str(m)]
    launch_arg = str(entry.get("launch_arg") or "").strip()
    port = entry.get("port")

    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or not launch_id or not start_time or not expected_executables:
        return VerificationResult("unverified", f"{role} 缺少 PID、启动标识、启动时间或程序路径记录")

    info = system.inspect_process(pid)
    if info is None:
        return VerificationResult("dead", f"{role} (PID {pid}) 已退出")

    if normalize_start_time(info.start_time) != start_time:
        return VerificationResult(
            "reused",
            f"{role} PID {pid} 启动时间不匹配（记录：{start_time}，当前：{info.start_time}），疑似发生 PID 复用",
            info,
        )

    if not _executable_matches(info, expected_executables):
        return VerificationResult(
            "mismatch",
            f"{role} PID {pid} 程序路径不匹配（期望：{expected_executables[0]}，实际：{info.executable or info.args}）",
            info,
        )

    for marker in cmd_markers:
        if marker not in info.args:
            return VerificationResult(
                "mismatch",
                f"{role} PID {pid} 命令行缺少预期标识：{marker}",
                info,
            )

    if launch_arg and launch_arg not in info.args:
        return VerificationResult(
            "mismatch",
            f"{role} PID {pid} 启动标识不匹配（缺少 {launch_arg}）",
            info,
        )

    if check_listeners and isinstance(port, int) and port > 0:
        listeners = system.listening_pids(port)
        if listeners and pid not in listeners:
            return VerificationResult(
                "mismatch",
                f"端口 {port} 当前监听进程为 {listeners}，与记录的 {role} PID {pid} 不符",
                info,
            )

    spec = ROLE_SPECS.get(role)
    if check_health and spec and spec.probe_method and spec.launch_id_key and isinstance(port, int) and port > 0:
        prober = getattr(system, spec.probe_method)
        state, payload = prober(port, 1.5)
        if state == "unhealthy":
            return VerificationResult("mismatch", f"端口 {port} 上运行的不是 BossHunter {spec.label}", info)
        if state == "healthy" and payload:
            inst_value = payload.get("instance")
            if (spec.require_instance_match and inst_value != expected_instance_id) or (
                inst_value and inst_value != expected_instance_id
            ):
                return VerificationResult("mismatch", f"端口 {port} {spec.label}不属于当前目录实例", info)
            reported_launch = payload.get(spec.launch_id_key)
            if reported_launch and reported_launch != launch_id:
                return VerificationResult("mismatch", f"端口 {port} {spec.label}启动标识不匹配", info)
            if payload.get("pid") and payload.get("pid") != pid:
                return VerificationResult("mismatch", f"端口 {port} {spec.label} PID 不匹配", info)

    return VerificationResult("verified", "归属核验通过", info)


def preflight_start(
    repo_root: Path | str,
    *,
    web_port: int = DEFAULT_WEB_PORT,
    proxy_port: int = DEFAULT_PROXY_PORT,
    debug_port: int = DEFAULT_DEBUG_PORT,
    skip_browser: bool = False,
    state_path: Path | None = None,
    system: SystemProtocol | None = None,
) -> tuple[bool, dict[str, Any], list[str]]:
    """Check whether required ports are free or cleanly owned by this repository."""
    sys_impl = system or MacOSSystem()
    repo_path = Path(repo_root).resolve()
    inst_id = compute_instance_id(repo_path)
    resolved_state = state_path or default_state_path(repo_path)
    state_status, state_data, _ = load_instance_state(resolved_state, inst_id)
    processes = state_data.get("processes", {}) if state_status == "ok" and state_data else {}

    reusable: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    recorded_proxy = processes.get("cdp_proxy") if isinstance(processes, dict) else None
    effective_proxy_port = (
        int(recorded_proxy["port"])
        if isinstance(recorded_proxy, dict) and isinstance(recorded_proxy.get("port"), int) and recorded_proxy["port"] > 0
        else proxy_port
    )

    checks: list[tuple[str, int, Any]] = [
        ("workbench", web_port, sys_impl.probe_workbench_health),
        ("cdp_proxy", effective_proxy_port, sys_impl.probe_proxy_health),
    ]
    if effective_proxy_port != proxy_port:
        checks.append(("cdp_proxy", proxy_port, sys_impl.probe_proxy_health))
    if not skip_browser:
        checks.append(("browser", debug_port, sys_impl.probe_debug_port))

    checked_ports: set[tuple[str, int]] = set()
    for role, port, prober in checks:
        if (role, port) in checked_ports:
            continue
        checked_ports.add((role, port))
        listeners = sys_impl.listening_pids(port)
        http_state, payload = prober(port, 1.5)
        if not listeners and http_state == "unreachable":
            continue

        entry = processes.get(role) if isinstance(processes, dict) else None
        if isinstance(entry, dict) and entry.get("port") == port:
            verdict = verify_managed_process(
                role,
                entry,
                expected_instance_id=inst_id,
                system=sys_impl,
                check_health=True,
                check_listeners=bool(listeners),
            )
            if verdict.status == "verified":
                reusable[role] = entry
                continue

        if role == "workbench" and http_state == "healthy" and (payload or {}).get("instance") == inst_id:
            errors.append(
                f"端口 {port} 上已有同目录工作台（PID {listeners or '未知'}），但缺少有效实例记录无法核验归属；请先检查或退出后再启动。"
            )
        else:
            owner_hint = f"（监听 PID：{listeners}）" if listeners else ""
            errors.append(
                f"端口 {port} 已被其他服务或非当前目录实例占用{owner_hint}，无法确认属于当前 BossHunter 实例，已中止启动。"
            )

    if errors:
        return False, {"instance_id": inst_id, "reusable": reusable}, errors

    launch_id = (
        str(state_data["launch_id"])
        if state_data and reusable and isinstance(state_data.get("launch_id"), str)
        else uuid.uuid4().hex
    )
    return True, {"instance_id": inst_id, "launch_id": launch_id, "reusable": reusable}, []


def instance_status(
    repo_root: Path | str,
    *,
    web_port: int = DEFAULT_WEB_PORT,
    proxy_port: int = DEFAULT_PROXY_PORT,
    debug_port: int = DEFAULT_DEBUG_PORT,
    state_path: Path | None = None,
    system: SystemProtocol | None = None,
) -> dict[str, Any]:
    """Return verified running state for this repository instance only."""
    sys_impl = system or MacOSSystem()
    repo_path = Path(repo_root).resolve()
    inst_id = compute_instance_id(repo_path)
    resolved_state = state_path or default_state_path(repo_path)
    state_status, state_data, reason = load_instance_state(resolved_state, inst_id)

    web_listeners = sys_impl.listening_pids(web_port)
    debug_listeners = sys_impl.listening_pids(debug_port)

    if state_status != "ok" or not state_data:
        conflict = bool(web_listeners)
        return {
            "running": False,
            "proxy_running": False,
            "browser_running": False,
            "conflict": conflict,
            "message": f"端口 {web_port} 已被其他服务占用，无法确认属于当前实例" if conflict else reason,
            "instance_id": inst_id,
            "web_port": web_port,
            "debug_port": debug_port,
        }

    processes = state_data.get("processes", {})
    verdicts: dict[str, VerificationResult] = {}
    for role in ("workbench", "cdp_proxy", "browser"):
        entry = processes.get(role)
        verdicts[role] = (
            verify_managed_process(role, entry, expected_instance_id=inst_id, system=sys_impl)
            if isinstance(entry, dict)
            else VerificationResult("dead", f"未记录 {role}")
        )

    web_verdict = verdicts["workbench"]
    proxy_verdict = verdicts["cdp_proxy"]
    browser_verdict = verdicts["browser"]

    running = web_verdict.status == "verified"
    conflict = (not running and bool(web_listeners)) or web_verdict.status in {"reused", "mismatch"}
    browser_entry = processes.get("browser")
    recorded_debug_port = (
        int(browser_entry["port"])
        if isinstance(browser_entry, dict) and isinstance(browser_entry.get("port"), int)
        else debug_port
    )
    effective_debug_listeners = (
        debug_listeners if recorded_debug_port == debug_port else sys_impl.listening_pids(recorded_debug_port)
    )
    browser_running = browser_verdict.status == "verified" and bool(effective_debug_listeners)

    return {
        "running": running,
        "proxy_running": proxy_verdict.status == "verified",
        "browser_running": browser_running,
        "conflict": conflict,
        "instance_id": inst_id,
        "launch_id": state_data.get("launch_id"),
        "web_status": web_verdict.status,
        "web_port": web_port,
        "debug_port": recorded_debug_port,
        "message": web_verdict.reason,
    }


def record_started_instance(
    repo_root: Path | str,
    *,
    launch_id: str,
    web_pid: int | None = None,
    web_executable: str = "",
    web_markers: list[str] | None = None,
    web_port: int = DEFAULT_WEB_PORT,
    proxy_port: int = DEFAULT_PROXY_PORT,
    browser_pid: int | None = None,
    browser_executable: str = "",
    profile_dir: str = "",
    debug_port: int = DEFAULT_DEBUG_PORT,
    state_path: Path | None = None,
    system: SystemProtocol | None = None,
) -> dict[str, Any]:
    """Inspect started processes, verify ownership, and persist instance state."""
    sys_impl = system or MacOSSystem()
    repo_path = Path(repo_root).resolve()
    inst_id = compute_instance_id(repo_path)
    resolved_state = state_path or default_state_path(repo_path)
    _, existing_state, _ = load_instance_state(resolved_state, inst_id)
    existing_processes = (existing_state or {}).get("processes", {}) if isinstance(existing_state, dict) else {}

    info_cache: dict[int, ProcessInfo | None] = {}

    def _get_info(pid: int) -> ProcessInfo | None:
        if pid not in info_cache:
            info_cache[pid] = sys_impl.inspect_process(pid)
        return info_cache[pid]

    processes: dict[str, Any] = {}
    for role in ("workbench", "cdp_proxy", "browser"):
        if isinstance(existing_processes.get(role), dict):
            verdict = verify_managed_process(
                role,
                existing_processes[role],
                expected_instance_id=inst_id,
                system=sys_impl,
                check_health=False,
                check_listeners=False,
            )
            if verdict.status == "verified":
                processes[role] = existing_processes[role]

    if web_pid and web_pid > 0:
        wb_state, wb_health = sys_impl.probe_workbench_health(web_port, 2.0)
        resolved_web_pid: int | None = None
        if wb_state == "healthy" and wb_health:
            if wb_health.get("instance") != inst_id:
                raise RuntimeError(f"端口 {web_port} 上的工作台属于其他目录实例，拒绝记录归属")
            if wb_health.get("launch_id") and wb_health.get("launch_id") != launch_id:
                raise RuntimeError(f"端口 {web_port} 上的工作台启动标识不匹配，拒绝记录归属")
            health_pid = wb_health.get("pid")
            if isinstance(health_pid, int) and health_pid > 0:
                resolved_web_pid = health_pid
        if resolved_web_pid is None and _get_info(web_pid) is not None:
            resolved_web_pid = web_pid
        if resolved_web_pid:
            info = _get_info(resolved_web_pid)
            if info is not None:
                exes = _merge_executable_candidates(
                    expand_executable_candidates(web_executable) if web_executable else [],
                    info.executable,
                )
                processes["workbench"] = {
                    "pid": resolved_web_pid,
                    "launch_id": launch_id,
                    "instance_id": inst_id,
                    "executable": exes[0] if exes else (info.executable or ""),
                    "expected_executables": exes,
                    "start_time": info.start_time,
                    "cmd_markers": list(web_markers or ["web"]),
                    "port": web_port,
                }

    proxy_script = str((repo_path / "src" / "bosshunter" / "browser" / "runtime" / "cdp-proxy.mjs").resolve())
    for candidate_port in range(proxy_port, min(proxy_port + 20, 65535) + 1):
        proxy_state, proxy_health = sys_impl.probe_proxy_health(candidate_port, 1.0)
        if proxy_state != "healthy" or not proxy_health:
            if candidate_port == proxy_port:
                continue
            if proxy_state == "unreachable":
                break
            continue
        proxy_pid = proxy_health.get("pid")
        matches_instance = proxy_health.get("instance") == inst_id and proxy_health.get("launchId") == launch_id
        if isinstance(proxy_pid, int) and proxy_pid > 0 and matches_instance:
            info = _get_info(proxy_pid)
            if info is not None and proxy_script in info.args:
                node_exes = expand_executable_candidates(info.executable) if info.executable else []
                first_arg = info.args.split(" ", 1)[0].strip()
                if first_arg.startswith("/"):
                    node_exes = _merge_executable_candidates(node_exes, first_arg)
                processes["cdp_proxy"] = {
                    "pid": proxy_pid,
                    "launch_id": launch_id,
                    "instance_id": inst_id,
                    "executable": node_exes[0] if node_exes else "",
                    "expected_executables": node_exes,
                    "start_time": info.start_time,
                    "cmd_markers": [proxy_script],
                    "port": candidate_port,
                }
                break

    resolved_browser_pid: int | None = None
    b_exes = expand_executable_candidates(browser_executable) if browser_executable else []
    launch_arg = f"--bosshunter-launch-id={launch_id}"
    if browser_pid and browser_pid > 0:
        info = _get_info(browser_pid)
        if info is not None and (not b_exes or _executable_matches(info, b_exes)):
            resolved_browser_pid = browser_pid
    if resolved_browser_pid is None and browser_executable:
        for listener_pid in sys_impl.listening_pids(debug_port):
            cand_info = _get_info(listener_pid)
            if cand_info and _executable_matches(cand_info, b_exes) and launch_arg in cand_info.args:
                resolved_browser_pid = listener_pid
                break

    if resolved_browser_pid and resolved_browser_pid > 0:
        info = _get_info(resolved_browser_pid)
        if info is not None:
            b_exes = _merge_executable_candidates(b_exes, info.executable)
            markers = [f"--remote-debugging-port={debug_port}"]
            if profile_dir:
                markers.append(f"--user-data-dir={profile_dir}")
            processes["browser"] = {
                "pid": resolved_browser_pid,
                "launch_id": launch_id,
                "instance_id": inst_id,
                "executable": b_exes[0] if b_exes else (info.executable or ""),
                "expected_executables": b_exes,
                "start_time": info.start_time,
                "cmd_markers": markers,
                "launch_arg": launch_arg if launch_arg in info.args else "",
                "port": debug_port,
            }

    state = {
        "version": 1,
        "instance_id": inst_id,
        "launch_id": launch_id,
        "repo_root": str(repo_path),
        "updated_at": time.time(),
        "processes": processes,
    }
    save_instance_state(resolved_state, state)
    return state


def stop_instance(
    repo_root: Path | str,
    *,
    web_port: int = DEFAULT_WEB_PORT,
    proxy_port: int = DEFAULT_PROXY_PORT,
    state_path: Path | None = None,
    graceful_timeout: float = 3.0,
    force_timeout: float = 2.0,
    system: SystemProtocol | None = None,
) -> tuple[int, list[str]]:
    """Stop only processes whose PID, launch identity, and executable path match this instance."""
    sys_impl = system or MacOSSystem()
    repo_path = Path(repo_root).resolve()
    inst_id = compute_instance_id(repo_path)
    resolved_state = state_path or default_state_path(repo_path)
    messages: list[str] = []

    state_status, state_data, state_reason = load_instance_state(resolved_state, inst_id)
    if state_status != "ok" or not state_data:
        active_listeners: list[str] = []
        for port in (web_port, proxy_port):
            pids = sys_impl.listening_pids(port)
            if pids:
                active_listeners.append(f"端口 {port} (PID: {', '.join(str(p) for p in pids)})")
        if active_listeners:
            messages.append(
                f"{state_reason}；且检测到 {'、'.join(active_listeners)} 正在被监听，无法确认进程归属，拒绝终止并退出。"
            )
            return 1, messages
        if state_status == "invalid":
            messages.append(f"{state_reason}；无法确认实例归属，拒绝终止。")
            return 1, messages
        messages.append("未发现当前实例运行记录（且相关端口无监听），服务当前未运行。")
        return 0, messages

    processes = state_data.get("processes", {})
    role_order = ("workbench", "cdp_proxy", "browser")
    known_roles = [*role_order, *(r for r in processes if r not in role_order)]

    targets: list[tuple[str, dict[str, Any]]] = []
    remaining_processes: dict[str, Any] = {}
    blocked: list[str] = []
    verified_pids: set[int] = set()

    for role in known_roles:
        entry = processes.get(role)
        if not isinstance(entry, dict):
            continue
        verdict = verify_managed_process(
            role,
            entry,
            expected_instance_id=inst_id,
            system=sys_impl,
            check_health=True,
            check_listeners=True,
        )
        if verdict.status == "dead":
            messages.append(f"{role} (PID {entry.get('pid')}) 已提前退出。")
            continue
        if verdict.status == "verified":
            targets.append((role, entry))
            verified_pids.add(int(entry["pid"]))
            continue
        blocked.append(verdict.reason)
        remaining_processes[role] = entry

    proxy_entry = processes.get("cdp_proxy")
    recorded_proxy_port = proxy_entry.get("port") if isinstance(proxy_entry, dict) else None
    port_checks: list[int] = [web_port, proxy_port]
    if isinstance(recorded_proxy_port, int) and recorded_proxy_port > 0 and recorded_proxy_port not in port_checks:
        port_checks.append(recorded_proxy_port)
    for port in port_checks:
        for listener_pid in sys_impl.listening_pids(port):
            if listener_pid not in verified_pids:
                blocked.append(
                    f"端口 {port} 当前由未核验进程 PID {listener_pid} 监听，无法确认属于当前实例，拒绝终止该进程。"
                )

    for role, entry in targets:
        pid = int(entry["pid"])
        pre_term = verify_managed_process(
            role,
            entry,
            expected_instance_id=inst_id,
            system=sys_impl,
            check_health=False,
            check_listeners=False,
        )
        if pre_term.status == "dead":
            continue
        if pre_term.status != "verified":
            blocked.append(f"发送退出信号前复核失败：{pre_term.reason}")
            remaining_processes[role] = entry
            continue

        try:
            sys_impl.send_signal(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        except OSError as exc:
            blocked.append(f"无法向 {role} (PID {pid}) 发送退出信号：{exc}")
            remaining_processes[role] = entry
            continue

        deadline = sys_impl.monotonic() + max(0.0, graceful_timeout)
        exited = False
        reused_during_wait = False
        expected_exes = entry.get("expected_executables") or [entry.get("executable", "")]
        while True:
            current = sys_impl.inspect_process(pid)
            if current is None:
                exited = True
                break
            if (
                normalize_start_time(current.start_time) != normalize_start_time(entry["start_time"])
                or not _executable_matches(current, expected_exes)
            ):
                reused_during_wait = True
                break
            if sys_impl.monotonic() >= deadline:
                break
            sys_impl.sleep(0.1)

        if exited:
            messages.append(f"{role} (PID {pid}) 已正常退出。")
            continue
        if reused_during_wait:
            messages.append(f"{role} 原 PID {pid} 已退出且该 PID 已被系统复用给新进程，未对新进程发送任何信号。")
            continue

        pre_kill = verify_managed_process(
            role,
            entry,
            expected_instance_id=inst_id,
            system=sys_impl,
            check_health=False,
            check_listeners=False,
        )
        if pre_kill.status == "dead":
            messages.append(f"{role} (PID {pid}) 已退出。")
            continue
        if pre_kill.status != "verified":
            blocked.append(f"强制终止前再次核验失败（已中止 SIGKILL）：{pre_kill.reason}")
            remaining_processes[role] = entry
            continue

        try:
            sys_impl.send_signal(pid, signal.SIGKILL)
        except ProcessLookupError:
            messages.append(f"{role} (PID {pid}) 已退出。")
            continue
        except OSError as exc:
            blocked.append(f"强制终止 {role} (PID {pid}) 失败：{exc}")
            remaining_processes[role] = entry
            continue

        kill_deadline = sys_impl.monotonic() + max(0.0, force_timeout)
        force_exited = False
        while True:
            current = sys_impl.inspect_process(pid)
            if current is None or normalize_start_time(current.start_time) != normalize_start_time(entry["start_time"]):
                force_exited = True
                break
            if sys_impl.monotonic() >= kill_deadline:
                break
            sys_impl.sleep(0.1)
        if force_exited:
            messages.append(f"{role} (PID {pid}) 未在超时内退出，经二次核验后已强制终止。")
        else:
            blocked.append(f"{role} (PID {pid}) 强制终止后仍未退出。")
            remaining_processes[role] = entry

    if blocked:
        messages.extend(blocked)
        if remaining_processes:
            updated = dict(state_data)
            updated["processes"] = remaining_processes
            try:
                save_instance_state(resolved_state, updated)
            except OSError:
                pass
        else:
            remove_instance_state(resolved_state)
        return 1, messages

    remove_instance_state(resolved_state)
    messages.append("BossHunter 当前实例服务已安全关闭。")
    return 0, messages


def _post_open_platform(web_port: int, platform: str, *, only_if_unlogged: bool, timeout: float) -> bool:
    url = f"http://127.0.0.1:{web_port}/api/browser/open-platform"
    payload = json.dumps({"platform": platform, "only_if_unlogged": only_if_unlogged}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def open_ui_tabs(
    *,
    web_port: int = DEFAULT_WEB_PORT,
    browser_app: str = "",
) -> bool:
    """Focus the workbench tab, reopen BOSS if closed/unlogged, and bring browser to foreground."""
    wb_ok = _post_open_platform(web_port, "workbench", only_if_unlogged=False, timeout=5.0)
    _post_open_platform(web_port, "boss", only_if_unlogged=True, timeout=20.0)
    if browser_app and sys.platform == "darwin":
        try:
            subprocess.run(
                ["open", "-a", browser_app],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    return wb_ok


def _format_shell_vars(mapping: dict[str, Any]) -> str:
    lines: list[str] = []
    for key, value in mapping.items():
        if isinstance(value, bool):
            encoded = "1" if value else "0"
        elif value is None:
            encoded = ""
        else:
            encoded = str(value)
        lines.append(f"{key}={shlex.quote(encoded)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BossHunter macOS instance lifecycle controller.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo-root", required=True)
    common.add_argument("--state-file", default=None)
    common.add_argument("--web-port", type=int, default=DEFAULT_WEB_PORT)
    common.add_argument("--proxy-port", type=int, default=DEFAULT_PROXY_PORT)
    common.add_argument("--debug-port", type=int, default=DEFAULT_DEBUG_PORT)

    p_pre = subparsers.add_parser("preflight-start", parents=[common])
    p_pre.add_argument("--skip-browser", action="store_true")
    p_pre.add_argument("--browser", default="")
    p_pre.add_argument("--json", action="store_true")
    p_pre.add_argument("--shell", action="store_true")

    p_stat = subparsers.add_parser("status", parents=[common])
    p_stat.add_argument("--json", action="store_true")
    p_stat.add_argument("--shell", action="store_true")

    p_rec = subparsers.add_parser("record", parents=[common])
    p_rec.add_argument("--launch-id", required=True)
    p_rec.add_argument("--web-pid", type=int, default=None)
    p_rec.add_argument("--web-executable", default="")
    p_rec.add_argument("--web-marker", action="append", default=[])
    p_rec.add_argument("--browser-pid", type=int, default=None)
    p_rec.add_argument("--browser-executable", default="")
    p_rec.add_argument("--profile-dir", default="")

    p_stop = subparsers.add_parser("stop", parents=[common])
    p_stop.add_argument("--graceful-timeout", type=float, default=3.0)
    p_stop.add_argument("--force-timeout", type=float, default=2.0)

    p_bin = subparsers.add_parser("resolve-browser")
    p_bin.add_argument("browser", nargs="?", default="")
    p_bin.add_argument("--auto", action="store_true")
    p_bin.add_argument("--json", action="store_true")
    p_bin.add_argument("--shell", action="store_true")

    p_open = subparsers.add_parser("open-ui")
    p_open.add_argument("--web-port", type=int, default=DEFAULT_WEB_PORT)
    p_open.add_argument("--browser", default="")

    args = parser.parse_args(argv)

    if args.command == "resolve-browser":
        try:
            explicit = args.browser.strip() if args.browser else ""
            if not explicit and not args.auto:
                raise ValueError("浏览器路径不能为空（或使用 --auto 自动探测系统默认 Chromium 浏览器）")
            chosen = select_chromium_browser(explicit or None)
        except (ValueError, FileNotFoundError) as exc:
            print(f"[BossHunter] {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(asdict(chosen), ensure_ascii=False))
        elif args.shell:
            print(
                _format_shell_vars(
                    {
                        "BROWSER_APP": chosen.app_path,
                        "BROWSER_BIN": chosen.executable,
                        "BROWSER_LABEL": chosen.display_name,
                        "BROWSER_SOURCE": chosen.source,
                        "BROWSER_REASON": chosen.reason,
                    }
                )
            )
        else:
            print(chosen.executable)
        return 0

    if args.command == "open-ui":
        ok = open_ui_tabs(web_port=args.web_port, browser_app=args.browser)
        return 0 if ok else 1

    state_path = Path(args.state_file) if args.state_file else None
    if args.command == "preflight-start":
        chosen_browser: BrowserCandidate | None = None
        browser_error = ""
        if not args.skip_browser:
            try:
                chosen_browser = select_chromium_browser(args.browser or None)
            except (ValueError, FileNotFoundError) as exc:
                browser_error = str(exc)

        ok, payload, errors = preflight_start(
            args.repo_root,
            web_port=args.web_port,
            proxy_port=args.proxy_port,
            debug_port=args.debug_port,
            skip_browser=args.skip_browser,
            state_path=state_path,
        )
        if browser_error:
            ok = False
            errors = [browser_error, *errors]

        if args.json:
            out = {"ok": ok, **payload, "errors": errors}
            if chosen_browser is not None:
                out["browser"] = asdict(chosen_browser)
            print(json.dumps(out, ensure_ascii=False))
        elif args.shell:
            if not ok:
                for err in errors:
                    print(f"[BossHunter] {err}", file=sys.stderr)
                return 1
            reusable = payload.get("reusable") or {}
            shell_vars: dict[str, Any] = {
                "INSTANCE_ID": payload["instance_id"],
                "LAUNCH_ID": payload["launch_id"],
                "REUSE_WEB": "workbench" in reusable,
                "REUSE_BROWSER": "browser" in reusable,
            }
            if chosen_browser is not None:
                shell_vars.update(
                    {
                        "CHROME_APP": chosen_browser.app_path,
                        "BROWSER_BIN": chosen_browser.executable,
                        "BROWSER_LABEL": chosen_browser.display_name,
                        "BROWSER_REASON": chosen_browser.reason,
                    }
                )
            print(_format_shell_vars(shell_vars))
        else:
            for err in errors:
                print(err, file=sys.stderr)
            if ok:
                print(payload["launch_id"])
        return 0 if ok else 1

    if args.command == "status":
        payload = instance_status(
            args.repo_root,
            web_port=args.web_port,
            proxy_port=args.proxy_port,
            debug_port=args.debug_port,
            state_path=state_path,
        )
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        elif args.shell:
            print(
                _format_shell_vars(
                    {
                        "IS_RUNNING": payload.get("running", False),
                        "PROXY_RUNNING": payload.get("proxy_running", False),
                        "IS_BROWSER_RUNNING": payload.get("browser_running", False),
                        "HAS_CONFLICT": payload.get("conflict", False),
                        "WEB_PORT": payload.get("web_port", args.web_port),
                        "DEBUG_PORT": payload.get("debug_port", args.debug_port),
                    }
                )
            )
        else:
            print("running" if payload.get("running") else "stopped")
        return 0

    if args.command == "record":
        try:
            state = record_started_instance(
                args.repo_root,
                launch_id=args.launch_id,
                web_pid=args.web_pid,
                web_executable=args.web_executable,
                web_markers=args.web_marker or None,
                web_port=args.web_port,
                proxy_port=args.proxy_port,
                browser_pid=args.browser_pid,
                browser_executable=args.browser_executable,
                profile_dir=args.profile_dir,
                debug_port=args.debug_port,
                state_path=state_path,
            )
        except RuntimeError as exc:
            print(f"[BossHunter] {exc}", file=sys.stderr)
            return 1
        print(json.dumps(state, ensure_ascii=False))
        return 0

    if args.command == "stop":
        code, messages = stop_instance(
            args.repo_root,
            web_port=args.web_port,
            proxy_port=args.proxy_port,
            state_path=state_path,
            graceful_timeout=args.graceful_timeout,
            force_timeout=args.force_timeout,
        )
        stream = sys.stdout if code == 0 else sys.stderr
        for msg in messages:
            print(f"[BossHunter] {msg}", file=stream)
        return code

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
