"""Portable distribution helper: start and verify the local workbench safely.

The portable launchers (``scripts/dist/start_windows.ps1`` and
``scripts/dist/start_macos.command``) call this module with the bundled Python.
It refuses to reuse an unrelated service on the workbench port and exits
non-zero when the workbench cannot be verified, so the launcher never reports
"ready" for a service that does not belong to this package directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

DEFAULT_PORT = 8686
DEFAULT_TIMEOUT = 15.0
MAX_TIMEOUT = 600.0
HEALTH_PATH = "/api/health"
LOG_TAIL_LINES = 20
MAX_HEALTH_RESPONSE_BYTES = 64 * 1024


def _sanitize_timeout(value: object) -> float:
    """Return a bounded positive startup timeout.

    Programmatic callers get the default for non-numeric, boolean,
    non-finite, or non-positive values; oversized finite values are clamped
    so a typo cannot turn the bounded startup wait into an endless one.
    """
    if isinstance(value, bool):
        return DEFAULT_TIMEOUT
    try:
        timeout = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_TIMEOUT
    if not math.isfinite(timeout) or timeout <= 0:
        return DEFAULT_TIMEOUT
    return min(timeout, MAX_TIMEOUT)


@dataclass
class EnsureResult:
    ok: bool
    reused: bool = False
    message: str = ""
    log_tail: str = ""


def instance_id(base_dir: Path | str) -> str:
    """Return the identity the workbench reports for its runtime directory."""
    normalized = os.path.normcase(str(Path(base_dir).resolve()))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def probe_health(port: int, timeout: float = 2.0) -> tuple[str, dict | None]:
    """Probe the workbench health endpoint.

    Returns ``(state, payload)`` where ``state`` is:
    - ``healthy``: HTTP 200 JSON with ``status == "ok"``;
    - ``unhealthy``: something answered but is not a healthy BossHunter workbench;
    - ``unreachable``: no HTTP answer (connection refused, timeout, reset).
    """
    url = f"http://127.0.0.1:{port}{HEALTH_PATH}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            # The health payload is a few dozen bytes; never let whatever
            # owns the port make the launcher buffer an unbounded body.
            raw = response.read(MAX_HEALTH_RESPONSE_BYTES + 1)
            if len(raw) > MAX_HEALTH_RESPONSE_BYTES:
                return "unhealthy", None
    except urllib.error.HTTPError:
        return "unhealthy", None
    except (urllib.error.URLError, OSError, TimeoutError):
        return "unreachable", None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return "unhealthy", None
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return "unhealthy", None
    return "healthy", payload


def _read_log_tail(log_path: Path, lines: int = LOG_TAIL_LINES) -> str:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def _spawn_workbench(dist_root: Path, python_exe: Path, port: int, log_path: Path) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        str(python_exe),
        "-m",
        "bosshunter.main",
        "web",
        "--no-open",
        "--port",
        str(port),
    ]
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    # The default log (reply previews included) is owner-only on POSIX.
    # A user-chosen --log path elsewhere keeps the user's permissions,
    # and a symlinked default log is never chmodded through the link.
    private_log = (
        os.name != "nt"
        and not log_path.is_symlink()
        and log_path.resolve() == (Path(dist_root).resolve() / "workbench.log")
    )
    if private_log:
        try:
            os.chmod(log_path, 0o600)
        except OSError:
            pass
        log_file = os.fdopen(
            os.open(log_path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "wb"
        )
    else:
        log_file = log_path.open("wb")
    with log_file:
        return subprocess.Popen(
            command,
            cwd=str(dist_root),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            **kwargs,
        )


def _terminate(process: subprocess.Popen) -> None:
    try:
        process.terminate()
    except OSError:
        return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass


def ensure_workbench(
    dist_root: Path,
    port: int,
    python_exe: Path,
    log_path: Path,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    probe: Callable[[int, float], tuple[str, dict | None]] = probe_health,
    spawn: Callable[[Path, Path, int, Path], subprocess.Popen] = _spawn_workbench,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> EnsureResult:
    """Reuse this directory's own workbench or start a new one, fail closed."""
    timeout = _sanitize_timeout(timeout)
    dist_root = Path(dist_root).resolve()
    url = f"http://127.0.0.1:{port}"
    expected = instance_id(dist_root)

    state, payload = probe(port, 2.0)
    if state == "healthy":
        if (payload or {}).get("instance") == expected:
            return EnsureResult(True, True, f"工作台已在运行（同一目录实例），复用：{url}")
        return EnsureResult(
            False,
            False,
            f"端口 {port} 已被其他 BossHunter 实例或其他服务占用，无法确认它属于当前目录；"
            f"请先关闭占用程序，或使用其他端口启动（如 --port {port + 1}）。",
        )
    if state == "unhealthy":
        return EnsureResult(
            False,
            False,
            f"端口 {port} 已被其他程序占用（健康检查返回异常），无法启动本地工作台；"
            f"请先关闭占用程序，或使用其他端口启动（如 --port {port + 1}）。",
        )

    process = spawn(dist_root, Path(python_exe), port, log_path)
    deadline = clock() + timeout
    while True:
        if process.poll() is not None:
            return EnsureResult(
                False,
                False,
                f"本地工作台启动失败（进程退出码 {process.returncode}），"
                f"端口 {port} 可能已被占用。日志：{log_path}",
                _read_log_tail(log_path),
            )
        state, payload = probe(port, 1.0)
        if state == "healthy":
            if (payload or {}).get("instance") == expected:
                return EnsureResult(True, False, f"本地工作台已启动：{url}")
            _terminate(process)
            return EnsureResult(
                False,
                False,
                f"端口 {port} 上的服务不属于当前目录，已停止本次启动；请检查端口占用后重试。",
            )
        if clock() >= deadline:
            _terminate(process)
            return EnsureResult(
                False,
                False,
                f"本地工作台在 {timeout:g} 秒内未就绪，已停止本次启动。日志：{log_path}",
                _read_log_tail(log_path),
            )
        sleep(0.5)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start or verify the BossHunter local workbench.")
    parser.add_argument("--dist-root", required=True, help="Portable package directory")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Workbench port (default 8686)")
    parser.add_argument("--python", dest="python_exe", default=sys.executable, help="Bundled Python executable")
    parser.add_argument("--log", dest="log_path", default=None, help="Workbench log file")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="Startup timeout in seconds")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        print(f"Invalid port: {args.port}", file=sys.stderr)
        return 2
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        print(f"Invalid timeout: {args.timeout}", file=sys.stderr)
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= MAX_TIMEOUT:
        print(f"Invalid timeout: {args.timeout:g} (expected 0 < timeout <= {MAX_TIMEOUT:g} seconds)", file=sys.stderr)
        return 2
    dist_root = Path(args.dist_root).resolve()
    log_path = Path(args.log_path).resolve() if args.log_path else dist_root / "workbench.log"
    result = ensure_workbench(dist_root, args.port, Path(args.python_exe), log_path, timeout=args.timeout)
    if result.ok:
        print(result.message)
        return 0
    print(result.message, file=sys.stderr)
    if result.log_tail:
        print(f"--- {log_path} (tail) ---", file=sys.stderr)
        print(result.log_tail, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
