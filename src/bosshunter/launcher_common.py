"""Pure-stdlib shared helpers for BossHunter launchers, health probes, and private state I/O.

Intentionally uses only the Python standard library so both system Python 3
(used by macOS/portable launcher wrappers) and the project virtualenv can
import it without third-party dependencies.
"""

from __future__ import annotations

import hashlib
from ipaddress import ip_address
import json
import os
from pathlib import Path
import stat
import tempfile
from typing import Any
import urllib.error
from urllib.parse import urlsplit
import urllib.request

MAX_HEALTH_RESPONSE_BYTES = 64 * 1024
WORKBENCH_HEALTH_PATH = "/api/health"


def instance_id(base_dir: Path | str) -> str:
    """Return the stable 16-char runtime directory identity."""
    normalized = os.path.normcase(str(Path(base_dir).resolve()))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def is_loopback_ip(value: str | None) -> bool:
    """Return True only when ``value`` parses as an IPv4/IPv6/mapped loopback IP."""
    host = str(value or "").strip()
    if not host:
        return False
    try:
        address = ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or bool(
        getattr(address, "ipv4_mapped", None) and address.ipv4_mapped.is_loopback
    )


def is_loopback_host(value: str | None) -> bool:
    """Return True when ``value`` is localhost or an IPv4/IPv6/mapped loopback IP."""
    host = str(value or "").strip()
    if not host:
        return False
    return host.lower() == "localhost" or is_loopback_ip(host)


def is_loopback_url(url: str | None) -> bool:
    """Return True when a URL targets a loopback address."""
    if not url:
        return False
    try:
        hostname = urlsplit(str(url).strip()).hostname
    except ValueError:
        return False
    return is_loopback_host(hostname)


def http_probe_json(
    url: str,
    timeout: float = 2.0,
    *,
    max_bytes: int = MAX_HEALTH_RESPONSE_BYTES,
    bypass_proxy: bool = True,
) -> tuple[str, dict[str, Any] | None]:
    """Fetch a bounded local JSON endpoint.

    Returns ``(state, payload)`` where ``state`` is:
    - ``healthy``: HTTP 200 JSON object within ``max_bytes``;
    - ``unhealthy``: responded with HTTP error, oversized body, or non-object JSON;
    - ``unreachable``: connection refused, timeout, or network error.
    """
    try:
        if bypass_proxy:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            ctx = opener.open(url, timeout=timeout)
        else:
            ctx = urllib.request.urlopen(url, timeout=timeout)
        with ctx as response:
            raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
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


def probe_workbench_health(
    port: int,
    timeout: float = 2.0,
    *,
    host: str = "127.0.0.1",
) -> tuple[str, dict[str, Any] | None]:
    """Probe the BossHunter local workbench ``/api/health`` endpoint."""
    state, payload = http_probe_json(f"http://{host}:{port}{WORKBENCH_HEALTH_PATH}", timeout=timeout)
    if state == "healthy" and (payload or {}).get("status") != "ok":
        return "unhealthy", None
    return state, payload


def probe_proxy_health(
    port: int,
    timeout: float = 2.0,
    *,
    host: str = "127.0.0.1",
) -> tuple[str, dict[str, Any] | None]:
    """Probe the BossHunter local CDP proxy ``/health`` endpoint."""
    state, payload = http_probe_json(f"http://{host}:{port}/health", timeout=timeout)
    if state == "healthy" and (payload or {}).get("runtime") != "bosshunter":
        return "unhealthy", None
    return state, payload


def probe_debug_port(
    port: int,
    timeout: float = 2.0,
    *,
    host: str = "127.0.0.1",
) -> tuple[str, dict[str, Any] | None]:
    """Probe a Chromium remote debugging ``/json/version`` endpoint."""
    state, payload = http_probe_json(f"http://{host}:{port}/json/version", timeout=timeout)
    if state == "healthy" and not (payload or {}).get("webSocketDebuggerUrl"):
        return "unhealthy", None
    return state, payload


def ensure_private_dir(parent: Path) -> None:
    """Create or verify an owner-only non-symlink directory (0700 on POSIX)."""
    if parent.is_symlink():
        raise PermissionError(f"状态目录不能是符号链接：{parent}")
    parent.mkdir(parents=True, exist_ok=True)
    info = os.lstat(parent)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise PermissionError(f"状态目录异常：{parent}")
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise PermissionError(f"状态目录属主不是当前用户：{parent}")
    if os.name != "nt":
        os.chmod(parent, 0o700)


def write_json_atomic_private(path: Path, data: dict[str, Any]) -> None:
    """Atomically write JSON with owner-only permissions and symlink protection."""
    ensure_private_dir(path.parent)
    if path.is_symlink():
        raise PermissionError(f"拒绝写入符号链接文件：{path}")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except FileNotFoundError:
                pass


def read_json_private(path: Path) -> tuple[str, Any, str]:
    """Read JSON from an owner-owned regular file without following symlinks.

    Returns ``(status, payload, reason)`` where ``status`` is
    ``"ok"``, ``"missing"``, or ``"invalid"``.
    """
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return "missing", None, f"未找到状态文件：{path}"
    except OSError as exc:
        return "invalid", None, f"无法读取状态文件 {path}：{exc}"

    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return "invalid", None, f"状态文件不是普通文件或为符号链接：{path}"
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        return "invalid", None, f"状态文件属主不是当前用户：{path}"

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            return "ok", json.load(handle), ""
    except (OSError, ValueError) as exc:
        return "invalid", None, f"状态文件格式损坏或不可读：{exc}"


def remove_private_file(path: Path) -> None:
    """Safely remove an owner-owned regular file without following symlinks."""
    try:
        info = os.lstat(path)
    except OSError:
        return
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass
