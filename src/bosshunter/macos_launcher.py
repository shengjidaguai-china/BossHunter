"""macOS launcher instance tracking and ownership-verified lifecycle helpers.

This module intentionally uses only the Python standard library so it works
with any system Python 3 interpreter as well as the repository virtualenv.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time
from typing import Any, Protocol
import urllib.error
import urllib.request
import uuid

DEFAULT_WEB_PORT = 8686
DEFAULT_PROXY_PORT = 3456
DEFAULT_DEBUG_PORT = 9222
MAX_HEALTH_BYTES = 64 * 1024
STATE_RELATIVE_PATH = Path("data") / ".bosshunter-macos-instance.json"

_PS_LINE_RE = re.compile(
    r"^\s*([A-Z][a-z]{2}\s+[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4})\s+(.*)$"
)


def compute_instance_id(repo_root: Path | str) -> str:
    """Match ``bosshunter.portable_launcher.instance_id`` without extra imports."""
    normalized = os.path.normcase(str(Path(repo_root).resolve()))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def default_state_path(repo_root: Path | str) -> Path:
    return Path(repo_root).resolve() / STATE_RELATIVE_PATH


def normalize_start_time(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def _canonical_path_str(value: str | Path) -> str:
    return str(Path(value).resolve())


def expand_executable_candidates(executable_path: str | Path) -> list[str]:
    """Return raw, resolved, and shebang-interpreter paths for a runner."""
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

    # On macOS framework builds (e.g. Homebrew Python), `<framework>/bin/python3.x`
    # re-execs `<framework>/Resources/Python.app/Contents/MacOS/Python` so `ps`
    # reports that bundle binary as argv[0].
    framework_python = resolved.parent.parent / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
    if framework_python.is_file():
        _add(str(framework_python))
        try:
            _add(str(framework_python.resolve()))
        except OSError:
            pass

    # If the runner is a console script (e.g. `.venv/bin/bosshunter`), macOS
    # `ps -o args=` displays the resolved `#!` Python interpreter followed by
    # the script path. Record that interpreter too so path checks succeed.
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
            plist_path = candidate / "Contents" / "Info.plist"
            if plist_path.is_file():
                try:
                    info = plistlib.loads(plist_path.read_bytes())
                    exe_name = str(info.get("CFBundleExecutable") or "").strip()
                    if exe_name:
                        exe_path = candidate / "Contents" / "MacOS" / exe_name
                        if exe_path.is_file():
                            return str(exe_path), expand_executable_candidates(exe_path)
                except (OSError, plistlib.InvalidFileException):
                    pass
        elif candidate.is_file():
            return str(candidate), expand_executable_candidates(candidate)

    raise FileNotFoundError(f"无法定位可执行浏览器二进制文件：{spec}")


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


class SystemProtocol(Protocol):
    def inspect_process(self, pid: int) -> ProcessInfo | None: ...

    def listening_pids(self, port: int) -> list[int]: ...

    def probe_workbench_health(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]: ...

    def probe_proxy_health(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]: ...

    def probe_debug_port(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]: ...

    def send_signal(self, pid: int, sig: int) -> None: ...

    def sleep(self, seconds: float) -> None: ...

    def monotonic(self) -> float: ...


def _http_probe_json(url: str, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as response:
            raw = response.read(MAX_HEALTH_BYTES + 1)
            if len(raw) > MAX_HEALTH_BYTES:
                return "unhealthy", None
    except urllib.error.HTTPError:
        return "unhealthy", None
    except (urllib.error.URLError, OSError, TimeoutError):
        return "unreachable", None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return "unhealthy", None
    if not isinstance(payload, dict):
        return "unhealthy", None
    return "healthy", payload


class MacOSSystem:
    """Real POSIX / macOS process, socket, and HTTP probe implementation."""

    def inspect_process(self, pid: int) -> ProcessInfo | None:
        if pid <= 0:
            return None
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except PermissionError:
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
        state, payload = _http_probe_json(f"http://127.0.0.1:{port}/api/health", timeout=timeout)
        if state == "healthy" and (payload or {}).get("status") != "ok":
            return "unhealthy", None
        return state, payload

    def probe_proxy_health(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]:
        state, payload = _http_probe_json(f"http://127.0.0.1:{port}/health", timeout=timeout)
        if state == "healthy" and (payload or {}).get("runtime") != "bosshunter":
            return "unhealthy", None
        return state, payload

    def probe_debug_port(self, port: int, timeout: float = 2.0) -> tuple[str, dict[str, Any] | None]:
        state, payload = _http_probe_json(f"http://127.0.0.1:{port}/json/version", timeout=timeout)
        if state == "healthy" and not (payload or {}).get("webSocketDebuggerUrl"):
            return "unhealthy", None
        return state, payload

    def send_signal(self, pid: int, sig: int) -> None:
        os.kill(pid, sig)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def monotonic(self) -> float:
        return time.monotonic()


def _ensure_private_parent(parent: Path) -> None:
    if parent.is_symlink():
        raise PermissionError(f"状态目录不能是符号链接：{parent}")
    parent.mkdir(parents=True, exist_ok=True)
    info = os.lstat(parent)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise PermissionError(f"状态目录异常：{parent}")
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise PermissionError(f"状态目录属主不是当前用户：{parent}")
    os.chmod(parent, 0o700)


def save_instance_state(state_path: Path, state: dict[str, Any]) -> None:
    """Atomically persist instance metadata with owner-only permissions."""
    _ensure_private_parent(state_path.parent)
    if state_path.is_symlink():
        raise PermissionError(f"拒绝写入符号链接状态文件：{state_path}")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=state_path.parent,
            prefix=f".{state_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, state_path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except FileNotFoundError:
                pass


def load_instance_state(state_path: Path, expected_instance_id: str) -> tuple[str, dict[str, Any] | None, str]:
    """Load and validate an instance state file.

    Returns ``(status, state_dict, reason)`` where ``status`` is
    ``"ok"``, ``"missing"``, or ``"invalid"``.
    """
    try:
        info = os.lstat(state_path)
    except FileNotFoundError:
        return "missing", None, f"未找到实例状态文件：{state_path}"
    except OSError as exc:
        return "invalid", None, f"无法读取实例状态文件 {state_path}：{exc}"

    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return "invalid", None, f"实例状态文件不是普通文件或为符号链接：{state_path}"
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        return "invalid", None, f"实例状态文件属主不是当前用户：{state_path}"

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(state_path, flags)
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        return "invalid", None, f"实例状态文件格式损坏或不可读：{exc}"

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
    try:
        info = os.lstat(state_path)
    except FileNotFoundError:
        return
    except OSError:
        return
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        return
    try:
        state_path.unlink()
    except FileNotFoundError:
        pass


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

    if check_health and isinstance(port, int) and port > 0:
        if role == "workbench":
            state, payload = system.probe_workbench_health(port, timeout=1.5)
            if state == "unhealthy":
                return VerificationResult("mismatch", f"端口 {port} 上运行的不是 BossHunter 工作台", info)
            if state == "healthy" and payload:
                if payload.get("instance") != expected_instance_id:
                    return VerificationResult("mismatch", f"端口 {port} 工作台不属于当前目录实例", info)
                if payload.get("launch_id") and payload.get("launch_id") != launch_id:
                    return VerificationResult("mismatch", f"端口 {port} 工作台启动标识不匹配", info)
                if payload.get("pid") and payload.get("pid") != pid:
                    return VerificationResult("mismatch", f"端口 {port} 工作台 PID 不匹配", info)
        elif role == "cdp_proxy":
            state, payload = system.probe_proxy_health(port, timeout=1.5)
            if state == "unhealthy":
                return VerificationResult("mismatch", f"端口 {port} 上运行的不是 BossHunter CDP 代理", info)
            if state == "healthy" and payload:
                if payload.get("instance") and payload.get("instance") != expected_instance_id:
                    return VerificationResult("mismatch", f"端口 {port} CDP 代理不属于当前目录实例", info)
                if payload.get("launchId") and payload.get("launchId") != launch_id:
                    return VerificationResult("mismatch", f"端口 {port} CDP 代理启动标识不匹配", info)
                if payload.get("pid") and payload.get("pid") != pid:
                    return VerificationResult("mismatch", f"端口 {port} CDP 代理 PID 不匹配", info)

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

    checks: list[tuple[str, int, Any]] = [
        ("workbench", web_port, sys_impl.probe_workbench_health),
        ("cdp_proxy", proxy_port, sys_impl.probe_proxy_health),
    ]
    if not skip_browser:
        checks.append(("browser", debug_port, sys_impl.probe_debug_port))

    for role, port, prober in checks:
        listeners = sys_impl.listening_pids(port)
        http_state, payload = prober(port, 1.5)
        if not listeners and http_state == "unreachable":
            continue

        entry = processes.get(role) if isinstance(processes, dict) else None
        if isinstance(entry, dict):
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
            "browser_running": False,
            "conflict": conflict,
            "message": f"端口 {web_port} 已被其他服务占用，无法确认属于当前实例" if conflict else reason,
            "instance_id": inst_id,
        }

    processes = state_data.get("processes", {})
    web_entry = processes.get("workbench")
    proxy_entry = processes.get("cdp_proxy")
    browser_entry = processes.get("browser")

    web_verdict = (
        verify_managed_process("workbench", web_entry, expected_instance_id=inst_id, system=sys_impl)
        if isinstance(web_entry, dict)
        else VerificationResult("dead", "未记录 workbench")
    )
    proxy_verdict = (
        verify_managed_process("cdp_proxy", proxy_entry, expected_instance_id=inst_id, system=sys_impl)
        if isinstance(proxy_entry, dict)
        else VerificationResult("dead", "未记录 cdp_proxy")
    )
    browser_verdict = (
        verify_managed_process("browser", browser_entry, expected_instance_id=inst_id, system=sys_impl)
        if isinstance(browser_entry, dict)
        else VerificationResult("dead", "未记录 browser")
    )

    running = web_verdict.status == "verified"
    conflict = (not running and bool(web_listeners)) or web_verdict.status in {"reused", "mismatch"}
    browser_running = browser_verdict.status == "verified" and bool(debug_listeners or True)

    return {
        "running": running,
        "proxy_running": proxy_verdict.status == "verified",
        "browser_running": browser_running,
        "conflict": conflict,
        "instance_id": inst_id,
        "launch_id": state_data.get("launch_id"),
        "web_status": web_verdict.status,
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
        if resolved_web_pid is None:
            info_check = sys_impl.inspect_process(web_pid)
            if info_check is not None:
                resolved_web_pid = web_pid
        if resolved_web_pid:
            info = sys_impl.inspect_process(resolved_web_pid)
            if info is not None:
                exes = expand_executable_candidates(web_executable) if web_executable else []
                if info.executable:
                    for cand in expand_executable_candidates(info.executable):
                        if cand not in exes:
                            exes.append(cand)
                markers = list(web_markers or ["web"])
                processes["workbench"] = {
                    "pid": resolved_web_pid,
                    "launch_id": launch_id,
                    "instance_id": inst_id,
                    "executable": exes[0] if exes else (info.executable or ""),
                    "expected_executables": exes,
                    "start_time": info.start_time,
                    "cmd_markers": markers,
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
            info = sys_impl.inspect_process(proxy_pid)
            if info is not None and proxy_script in info.args:
                node_exes = expand_executable_candidates(info.executable) if info.executable else []
                first_arg = info.args.split(" ", 1)[0].strip()
                if first_arg.startswith("/"):
                    for cand in expand_executable_candidates(first_arg):
                        if cand not in node_exes:
                            node_exes.append(cand)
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
        info = sys_impl.inspect_process(browser_pid)
        if info is not None and (not b_exes or _executable_matches(info, b_exes)):
            resolved_browser_pid = browser_pid
    if resolved_browser_pid is None and browser_executable:
        for listener_pid in sys_impl.listening_pids(debug_port):
            cand_info = sys_impl.inspect_process(listener_pid)
            if cand_info and _executable_matches(cand_info, b_exes) and launch_arg in cand_info.args:
                resolved_browser_pid = listener_pid
                break

    if resolved_browser_pid and resolved_browser_pid > 0:
        info = sys_impl.inspect_process(resolved_browser_pid)
        if info is not None:
            if info.executable:
                for cand in expand_executable_candidates(info.executable):
                    if cand not in b_exes:
                        b_exes.append(cand)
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
        messages.append("未发现当前实例运行记录（且相关端口无监听），未执行任何进程终止。")
        return 1, messages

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

    # Also fail closed if any managed port is listened on by an unrelated PID.
    proxy_entry = processes.get("cdp_proxy")
    recorded_proxy_port = proxy_entry.get("port") if isinstance(proxy_entry, dict) else None
    port_checks: list[int] = [web_port, proxy_port]
    if isinstance(recorded_proxy_port, int) and recorded_proxy_port > 0 and recorded_proxy_port not in port_checks:
        port_checks.append(recorded_proxy_port)
    for port in port_checks:
        listeners = sys_impl.listening_pids(port)
        for listener_pid in listeners:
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
        while True:
            current = sys_impl.inspect_process(pid)
            if current is None:
                exited = True
                break
            if (
                normalize_start_time(current.start_time) != normalize_start_time(entry["start_time"])
                or not _executable_matches(current, entry.get("expected_executables") or [entry.get("executable", "")])
            ):
                # Original process exited and OS recycled its PID before the next poll.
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

        # Re-verify PID, start_time, executable path, and launch identity right before SIGKILL.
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
    p_pre.add_argument("--json", action="store_true")

    p_stat = subparsers.add_parser("status", parents=[common])
    p_stat.add_argument("--json", action="store_true")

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
    p_bin.add_argument("browser")

    args = parser.parse_args(argv)
    if args.command == "resolve-browser":
        try:
            exe, _ = resolve_browser_app_binary(args.browser)
            print(exe)
            return 0
        except (ValueError, FileNotFoundError) as exc:
            print(str(exc), file=sys.stderr)
            return 1

    state_path = Path(args.state_file) if args.state_file else None
    if args.command == "preflight-start":
        ok, payload, errors = preflight_start(
            args.repo_root,
            web_port=args.web_port,
            proxy_port=args.proxy_port,
            debug_port=args.debug_port,
            skip_browser=args.skip_browser,
            state_path=state_path,
        )
        if args.json:
            print(json.dumps({"ok": ok, **payload, "errors": errors}, ensure_ascii=False))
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
