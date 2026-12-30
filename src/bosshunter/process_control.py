"""Locate and stop the BossHunter background processes.

The workbench is launched as a hidden ``python -m bosshunter.main web --no-open``
process (with a Werkzeug reloader parent/child pair), and the browser runtime is a
``node cdp-proxy.mjs`` process. This module finds those processes by name and
command line (never by port) and stops them, without requiring psutil.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass

WEB_COMMAND_MARKER = "bosshunter.main web"
CDP_PROXY_MARKER = "cdp-proxy.mjs"
CHROME_PROFILE_MARKER = "BossHunterChrome"
_WEB_WORD = re.compile(r"\bweb\b")
_PYTHON_NAMES = {"python.exe", "python", "python3", "python3.exe", "pythonw.exe", "py", "py.exe"}
_NODE_NAMES = {"node.exe", "node"}


@dataclass(frozen=True)
class BackgroundProcess:
    pid: int
    ppid: int
    name: str
    cmd: str


def _list_windows_processes() -> list[BackgroundProcess]:
    script = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine } | "
        "ForEach-Object { \"{0}`t{1}`t{2}`t{3}\" -f "
        "$_.ProcessId,$_.ParentProcessId,$_.Name,$_.CommandLine }"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    processes: list[BackgroundProcess] = []
    for line in completed.stdout.splitlines():
        parts = line.split("\t", 3)
        if len(parts) != 4:
            continue
        pid, ppid, name, cmd = parts
        try:
            processes.append(BackgroundProcess(int(pid), int(ppid), name, cmd))
        except ValueError:
            continue
    return processes


def _list_posix_processes() -> list[BackgroundProcess]:
    completed = subprocess.run(
        ["ps", "-eo", "pid=,ppid=,comm=,args="],
        capture_output=True,
        text=True,
        timeout=30,
    )
    processes: list[BackgroundProcess] = []
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 3)
        if len(parts) < 3:
            continue
        cmd = parts[3] if len(parts) > 3 else parts[2]
        try:
            processes.append(BackgroundProcess(int(parts[0]), int(parts[1]), parts[2], cmd))
        except ValueError:
            continue
    return processes


def list_processes() -> list[BackgroundProcess]:
    return _list_windows_processes() if os.name == "nt" else _list_posix_processes()


def _matches_web(proc: BackgroundProcess) -> bool:
    if proc.pid == os.getpid():
        return False
    name = proc.name.lower()
    # Only interpreter / console-script processes can be the web server. Matching
    # by command line alone would also hit shells whose arguments merely mention
    # the marker (for example a grep or a verification command).
    if name in _PYTHON_NAMES and WEB_COMMAND_MARKER in proc.cmd:
        return True
    return name.startswith("bosshunter") and _WEB_WORD.search(proc.cmd) is not None


def _matches_cdp_proxy(proc: BackgroundProcess) -> bool:
    if proc.pid == os.getpid():
        return False
    return proc.name.lower() in _NODE_NAMES and CDP_PROXY_MARKER in proc.cmd


def _matches_chrome(proc: BackgroundProcess) -> bool:
    return (
        os.name == "nt"
        and proc.pid != os.getpid()
        and proc.name.lower() == "chrome.exe"
        and CHROME_PROFILE_MARKER in proc.cmd
    )


def _collect(include_chrome: bool) -> list[BackgroundProcess]:
    selected: list[BackgroundProcess] = []
    seen: set[int] = set()
    for proc in list_processes():
        if proc.pid in seen:
            continue
        if _matches_web(proc) or _matches_cdp_proxy(proc) or (include_chrome and _matches_chrome(proc)):
            seen.add(proc.pid)
            selected.append(proc)
    return selected


def _kill(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/F", "/T"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return


def stop_background(*, include_chrome: bool = False, dry_run: bool = False) -> dict:
    """Stop the workbench and browser runtime.

    Returns a dict with the collected ``targets``, the ``stopped`` pids, and any
    ``remaining`` processes. Parent processes are killed before children so the
    Werkzeug reloader cannot respawn the web server.
    """
    if dry_run:
        return {"targets": _collect(include_chrome), "stopped": [], "remaining": [], "dry_run": True}

    stopped: set[int] = set()
    for _ in range(2):
        targets = _collect(include_chrome)
        if not targets:
            break
        target_pids = {proc.pid for proc in targets}
        parent_pids = {proc.ppid for proc in targets} & target_pids
        ordered = [proc for proc in targets if proc.pid in parent_pids]
        ordered += [proc for proc in targets if proc.pid not in parent_pids]
        for proc in ordered:
            _kill(proc.pid)
            stopped.add(proc.pid)
        time.sleep(0.5)

    return {
        "targets": [BackgroundProcess(pid, 0, "", "") for pid in sorted(stopped)],
        "stopped": sorted(stopped),
        "remaining": _collect(include_chrome),
        "dry_run": False,
    }
