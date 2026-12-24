"""Offline smoke verification for the portable launcher scripts.

Runs the packaged launcher against real local processes and fake services:
normal startup, reuse of the same directory's instance, a foreign healthy
service, an HTTP error service, and a non-HTTP port conflict. Never starts
Chrome, publishes releases, or touches recruiting platforms.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def _run_launcher(platform: str, dist_root: Path, port: int) -> subprocess.CompletedProcess:
    scripts = dist_root / "scripts"
    if platform == "windows":
        command = [
            "pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(scripts / "start_windows.ps1"),
            "-SkipChrome", "-Port", str(port),
        ]
    else:
        command = ["bash", str(scripts / "start_macos.command"), "--skip-chrome", "--port", str(port)]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        command,
        cwd=str(dist_root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def _expected_instance(platform: str, dist_root: Path) -> str:
    python = dist_root / ("python/python.exe" if platform == "windows" else "python/bin/python3")
    code = (
        "import sys; from bosshunter.portable_launcher import instance_id; "
        "print(instance_id(sys.argv[1]))"
    )
    return subprocess.check_output([str(python), "-c", code, str(dist_root)], text=True).strip()


def _get_health(port: int, timeout: float = 2.0) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def _listener_pid(platform: str, port: int) -> int | None:
    if platform == "windows":
        output = subprocess.check_output(["netstat", "-ano", "-p", "tcp"], text=True, errors="replace")
        for line in output.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[1].endswith(f":{port}") and parts[3].upper() == "LISTENING":
                return int(parts[4])
        return None
    try:
        output = subprocess.check_output(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], text=True)
        return int(output.strip().splitlines()[0])
    except Exception:
        return None


def _stop_listener(platform: str, port: int) -> None:
    pid = _listener_pid(platform, port)
    if pid is None:
        return
    if platform == "windows":
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if _get_health(port, 1.0) is None:
            return
        time.sleep(0.2)


def _make_handler(status: int, payload: bytes):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    return Handler


def _start_fake_service(port: int, status: int, payload: bytes) -> HTTPServer:
    server = HTTPServer(("127.0.0.1", port), _make_handler(status, payload))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _bind_conflict_socket(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(1)
    return sock


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--platform", choices=["windows", "macos"], required=True)
    parser.add_argument("--dist-root", required=True)
    parser.add_argument("--port", type=int, default=8798)
    args = parser.parse_args()
    dist_root = Path(args.dist_root).resolve()
    port = args.port
    platform = args.platform
    expected = _expected_instance(platform, dist_root)
    log_file = dist_root / "workbench.log"

    def combined(result: subprocess.CompletedProcess) -> str:
        return f"{result.stdout}\n{result.stderr}"

    # 1) Normal startup of this package's own workbench.
    first = _run_launcher(platform, dist_root, port)
    assert first.returncode == 0, f"launcher failed to start workbench:\n{combined(first)}"
    health = _get_health(port)
    assert health and health.get("status") == "ok", f"health check failed: {health!r}"
    assert health.get("instance") == expected, f"instance mismatch: {health.get('instance')!r} != {expected!r}"
    assert log_file.exists(), "workbench.log was not created"
    first_pid = _listener_pid(platform, port)
    assert first_pid is not None, "could not find the workbench listener process"
    print("PASS: normal startup verified")

    # 2) Second launch reuses this directory's verified instance (same process).
    second = _run_launcher(platform, dist_root, port)
    assert second.returncode == 0, f"launcher failed to reuse own instance:\n{combined(second)}"
    assert _listener_pid(platform, port) == first_pid, "launcher restarted the workbench instead of reusing it"
    print("PASS: reuse of same-directory instance verified")
    _stop_listener(platform, port)
    assert _get_health(port, 1.0) is None, "workbench did not stop"

    # 3) A foreign healthy service on the port must not be reused.
    fake_payload = json.dumps({"status": "ok", "version": "0.0.0"}).encode()
    fake_ok = _start_fake_service(port, 200, fake_payload)
    try:
        foreign = _run_launcher(platform, dist_root, port)
        assert foreign.returncode != 0, f"launcher reused a foreign healthy service:\n{combined(foreign)}"
        assert _get_health(port) == {"status": "ok", "version": "0.0.0"}, "launcher stopped the foreign service"
    finally:
        fake_ok.shutdown()
        fake_ok.server_close()
    print("PASS: foreign healthy service rejected")

    # 4) A service answering with an HTTP error is rejected as occupied.
    fake_error = _start_fake_service(port, 500, b'{"error": "boom"}')
    try:
        broken = _run_launcher(platform, dist_root, port)
        assert broken.returncode != 0, f"launcher accepted an HTTP error service:\n{combined(broken)}"
    finally:
        fake_error.shutdown()
        fake_error.server_close()
    print("PASS: HTTP error service rejected")

    # 5) A non-HTTP listener occupying the port makes startup fail closed.
    conflict = _bind_conflict_socket(port)
    try:
        blocked = _run_launcher(platform, dist_root, port)
        assert blocked.returncode != 0, f"launcher reported success while port was occupied:\n{combined(blocked)}"
        assert log_file.exists(), "startup failure did not keep a workbench log"
    finally:
        conflict.close()
    print("PASS: port conflict fails closed")

    print("ALL PORTABLE LAUNCHER CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
