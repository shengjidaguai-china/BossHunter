"""Simulation tests for macOS instance ownership verification and safe shutdown.

Covers the four required simulation scenarios plus script-level checks:
1. Port occupied by another service (startup refusal + shutdown refusal).
2. Active client connections to managed ports (clients are never targeted or killed).
3. PID reuse (both before SIGTERM and right before SIGKILL re-verification).
4. Normal shutdown (verified PID, launch_id, executable path, and start_time).
"""

from __future__ import annotations

import json
import os
import plistlib
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from bosshunter import macos_launcher

REPO_ROOT = Path(__file__).resolve().parents[1]
START_SCRIPT = REPO_ROOT / "scripts" / "macos" / "start_bosshunter.sh"
STOP_SCRIPT = REPO_ROOT / "scripts" / "macos" / "stop_bosshunter.sh"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class FakeMacOSSystem:
    """Deterministic POSIX/macOS adapter for simulating process and port races."""

    def __init__(self) -> None:
        self.processes: dict[int, macos_launcher.ProcessInfo] = {}
        self.listeners: dict[int, list[int]] = {}
        self.workbench_health: dict[int, tuple[str, dict | None]] = {}
        self.proxy_health: dict[int, tuple[str, dict | None]] = {}
        self.debug_health: dict[int, tuple[str, dict | None]] = {}
        self.sent_signals: list[tuple[int, int]] = []
        self.on_signal = None
        self.now = 0.0

    def inspect_process(self, pid: int) -> macos_launcher.ProcessInfo | None:
        return self.processes.get(pid)

    def listening_pids(self, port: int) -> list[int]:
        return list(self.listeners.get(port, []))

    def probe_workbench_health(self, port: int, timeout: float = 2.0):
        return self.workbench_health.get(port, ("unreachable", None))

    def probe_proxy_health(self, port: int, timeout: float = 2.0):
        return self.proxy_health.get(port, ("unreachable", None))

    def probe_debug_port(self, port: int, timeout: float = 2.0):
        return self.debug_health.get(port, ("unreachable", None))

    def send_signal(self, pid: int, sig: int) -> None:
        self.sent_signals.append((pid, sig))
        if self.on_signal is not None:
            self.on_signal(self, pid, sig)
            return
        if sig in (signal.SIGTERM, signal.SIGKILL):
            self.processes.pop(pid, None)
            for port, pids in list(self.listeners.items()):
                if pid in pids:
                    self.listeners[port] = [p for p in pids if p != pid]

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def monotonic(self) -> float:
        return self.now


def _write_sample_state(
    repo: Path,
    state_path: Path,
    *,
    launch_id: str = "launch-001",
    web_pid: int = 1001,
    proxy_pid: int = 1002,
    web_port: int = 8686,
    proxy_port: int = 3456,
) -> tuple[str, dict]:
    inst_id = macos_launcher.compute_instance_id(repo)
    state = {
        "version": 1,
        "instance_id": inst_id,
        "launch_id": launch_id,
        "repo_root": str(repo.resolve()),
        "processes": {
            "workbench": {
                "pid": web_pid,
                "launch_id": launch_id,
                "instance_id": inst_id,
                "executable": "/opt/venv/bin/python",
                "expected_executables": ["/opt/venv/bin/python", "/usr/local/bin/python3.12"],
                "start_time": "Wed Dec 30 10:00:00 2026",
                "cmd_markers": ["bosshunter.main", "web"],
                "port": web_port,
            },
            "cdp_proxy": {
                "pid": proxy_pid,
                "launch_id": launch_id,
                "instance_id": inst_id,
                "executable": "/usr/local/bin/node",
                "expected_executables": ["/usr/local/bin/node"],
                "start_time": "Wed Dec 30 09:59:58 2026",
                "cmd_markers": [str(repo.resolve() / "src" / "bosshunter" / "browser" / "runtime" / "cdp-proxy.mjs")],
                "port": proxy_port,
            },
        },
    }
    macos_launcher.save_instance_state(state_path, state)
    return inst_id, state


class MacOSInstanceOwnershipSimulationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name) / "BossHunter"
        self.repo.mkdir()
        self.state_path = self.repo / "data" / ".bosshunter-macos-instance.json"
        self.system = FakeMacOSSystem()

    def tearDown(self):
        self._tmp.cleanup()

    def test_1_port_occupied_by_other_service_fails_closed_for_start_and_stop(self):
        """Scenario 1: another service on 8686/3456 is never misidentified or killed."""
        inst_id = macos_launcher.compute_instance_id(self.repo)
        foreign_pid = 4201
        self.system.processes[foreign_pid] = macos_launcher.ProcessInfo(
            pid=foreign_pid,
            start_time="Wed Dec 30 09:00:00 2026",
            args="/usr/bin/python3 -m http.server 8686",
            executable="/usr/bin/python3",
        )
        self.system.listeners[8686] = [foreign_pid]
        # Even if a foreign server returns 200 JSON on /api/health with a different instance:
        self.system.workbench_health[8686] = (
            "healthy",
            {"status": "ok", "version": "2.5.0", "instance": "other-repo-instance"},
        )

        # Startup preflight must refuse to reuse or proceed.
        ok, _, errors = macos_launcher.preflight_start(
            self.repo, state_path=self.state_path, system=self.system
        )
        self.assertFalse(ok)
        self.assertTrue(any("8686" in err and "无法确认" in err for err in errors), errors)

        # Status check must report conflict=True and running=False.
        st = macos_launcher.instance_status(self.repo, state_path=self.state_path, system=self.system)
        self.assertFalse(st["running"])
        self.assertTrue(st["conflict"])

        # Stop without valid state must refuse and NEVER signal foreign_pid.
        code, messages = macos_launcher.stop_instance(
            self.repo, state_path=self.state_path, system=self.system
        )
        self.assertEqual(code, 1)
        self.assertEqual(self.system.sent_signals, [])
        self.assertIn(foreign_pid, self.system.processes)
        self.assertTrue(any("无法确认" in msg for msg in messages), messages)

        # Also test when state exists for old dead PID while foreign_pid holds 8686:
        _write_sample_state(self.repo, self.state_path, web_pid=9999, proxy_pid=9998)
        code2, messages2 = macos_launcher.stop_instance(
            self.repo, state_path=self.state_path, system=self.system
        )
        self.assertEqual(code2, 1)
        self.assertEqual(self.system.sent_signals, [])
        self.assertIn(foreign_pid, self.system.processes)
        self.assertTrue(any("未核验进程" in msg for msg in messages2), messages2)
        self.assertEqual(inst_id, macos_launcher.compute_instance_id(self.repo))

    def test_2_client_connections_to_ports_are_never_killed(self):
        """Scenario 2: real TCP client connected to 8686/3456 survives stop_bosshunter.sh."""
        web_port = _free_port()
        proxy_port = _free_port()
        state_path = self.repo / "data" / ".state.json"

        # Spin up a tiny real Python subprocess acting as our managed workbench listener,
        # plus an unrelated TCP client holding an ESTABLISHED connection to web_port.
        server_code = (
            "import http.server, json, os, signal, sys\n"
            "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
            "port = int(sys.argv[1])\n"
            "inst = sys.argv[2]\n"
            "class H(http.server.BaseHTTPRequestHandler):\n"
            "  def do_GET(self):\n"
            "    body = json.dumps({'status':'ok','instance':inst,'launch_id':'l-real','pid':os.getpid()}).encode()\n"
            "    self.send_response(200)\n"
            "    self.send_header('Content-Type','application/json')\n"
            "    self.end_headers()\n"
            "    self.wfile.write(body)\n"
            "  def log_message(self, *a): pass\n"
            "http.server.HTTPServer(('127.0.0.1', port), H).serve_forever()\n"
        )
        inst_id = macos_launcher.compute_instance_id(self.repo)
        web_proc = subprocess.Popen(
            [sys.executable, "-c", server_code, str(web_port), inst_id],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Wait until listening
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if web_proc.poll() is not None:
                self.fail(f"fake workbench exited early with {web_proc.returncode}")
            if macos_launcher.MacOSSystem().listening_pids(web_port):
                break
            time.sleep(0.05)

        # Spawn an unrelated client process that opens a TCP socket to web_port and sleeps
        client_code = (
            "import socket, sys, time\n"
            "s = socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=5)\n"
            "time.sleep(30)\n"
        )
        client_proc = subprocess.Popen(
            [sys.executable, "-c", client_code, str(web_port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            time.sleep(0.2)
            # Confirm real lsof `-sTCP:LISTEN` only returns web_proc.pid, NOT client_proc.pid
            listeners = macos_launcher.MacOSSystem().listening_pids(web_port)
            self.assertEqual(listeners, [web_proc.pid])
            self.assertNotIn(client_proc.pid, listeners)

            info = macos_launcher.MacOSSystem().inspect_process(web_proc.pid)
            self.assertIsNotNone(info)
            macos_launcher.save_instance_state(
                state_path,
                {
                    "version": 1,
                    "instance_id": inst_id,
                    "launch_id": "l-real",
                    "repo_root": str(self.repo.resolve()),
                    "processes": {
                        "workbench": {
                            "pid": web_proc.pid,
                            "launch_id": "l-real",
                            "instance_id": inst_id,
                            "executable": sys.executable,
                            "expected_executables": macos_launcher.expand_executable_candidates(sys.executable),
                            "start_time": info.start_time,
                            "cmd_markers": [str(web_port), inst_id],
                            "port": web_port,
                        }
                    },
                },
            )

            code, msgs = macos_launcher.stop_instance(
                self.repo, web_port=web_port, proxy_port=proxy_port, state_path=state_path
            )
            self.assertEqual(code, 0, msgs)
            self.assertIsNotNone(web_proc.poll())
            self.assertIsNone(client_proc.poll(), "Client process connected to port must NOT be killed!")
        finally:
            for p in (web_proc, client_proc):
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=5)

    def test_3a_pid_reuse_before_stop_refuses_to_signal(self):
        """Scenario 3a: PID was recycled to another process before stop runs."""
        inst_id, _ = _write_sample_state(self.repo, self.state_path, web_pid=2001, proxy_pid=2002)
        # Same PID 2001, even same Python binary, but DIFFERENT start_time (and different args)!
        self.system.processes[2001] = macos_launcher.ProcessInfo(
            pid=2001,
            start_time="Wed Dec 30 10:35:00 2026",
            args="/opt/venv/bin/python /Users/other/app.py",
            executable="/opt/venv/bin/python",
        )
        # Proxy 2002 has different executable
        self.system.processes[2002] = macos_launcher.ProcessInfo(
            pid=2002,
            start_time="Wed Dec 30 09:59:58 2026",
            args="/usr/bin/caffeinate -d",
            executable="/usr/bin/caffeinate",
        )

        code, messages = macos_launcher.stop_instance(
            self.repo, state_path=self.state_path, system=self.system
        )
        self.assertEqual(code, 1)
        self.assertEqual(self.system.sent_signals, [])
        self.assertIn(2001, self.system.processes)
        self.assertIn(2002, self.system.processes)
        self.assertTrue(any("PID 复用" in msg for msg in messages), messages)
        self.assertTrue(any("程序路径不匹配" in msg for msg in messages), messages)
        self.assertEqual(inst_id, macos_launcher.compute_instance_id(self.repo))

    def test_3b_pid_reuse_right_before_sigkill_aborts_force_kill(self):
        """Scenario 3b: original process stays alive past SIGTERM, then PID is reused before SIGKILL."""
        inst_id, _ = _write_sample_state(self.repo, self.state_path, web_pid=3001, proxy_pid=3002)
        proxy_script = str(self.repo.resolve() / "src" / "bosshunter" / "browser" / "runtime" / "cdp-proxy.mjs")

        self.system.processes[3001] = macos_launcher.ProcessInfo(
            pid=3001,
            start_time="Wed Dec 30 10:00:00 2026",
            args="/usr/local/bin/python3.12 -m bosshunter.main web --no-open",
            executable="/usr/local/bin/python3.12",
        )
        self.system.listeners[8686] = [3001]
        self.system.workbench_health[8686] = (
            "healthy",
            {"status": "ok", "instance": inst_id, "launch_id": "launch-001", "pid": 3001},
        )
        # Stub out proxy as already exited cleanly
        # Simulate a stubborn process 3001 that ignores SIGTERM during wait,
        # and right as graceful_timeout expires (before SIGKILL check), PID 3001 is reused!
        sigterm_count = {"n": 0}
        original_inspect = self.system.inspect_process

        def _on_signal(sys_obj, pid, sig):
            if pid == 3001 and sig == signal.SIGTERM:
                sigterm_count["n"] += 1
                # Keep alive during graceful wait!

        inspect_calls = {"n": 0}

        def _inspect_with_race(pid):
            if pid == 3001 and sigterm_count["n"] > 0:
                inspect_calls["n"] += 1
                # First 2 polls during wait return original process (timed out),
                # then on the pre-SIGKILL re-verification call, OS reused PID 3001!
                if inspect_calls["n"] >= 3:
                    return macos_launcher.ProcessInfo(
                        pid=3001,
                        start_time="Wed Dec 30 10:40:01 2026",
                        args="/bin/sleep 60",
                        executable="/bin/sleep",
                    )
            return original_inspect(pid)

        self.system.on_signal = _on_signal
        self.system.inspect_process = _inspect_with_race

        code, messages = macos_launcher.stop_instance(
            self.repo,
            state_path=self.state_path,
            graceful_timeout=0.05,
            force_timeout=0.05,
            system=self.system,
        )
        self.assertEqual(code, 1)
        # SIGTERM was sent once, SIGKILL must NEVER be sent!
        self.assertEqual(self.system.sent_signals, [(3001, signal.SIGTERM)])
        self.assertNotIn((3001, signal.SIGKILL), self.system.sent_signals)
        self.assertTrue(any("强制终止前再次核验失败" in msg for msg in messages), messages)
        _ = proxy_script

    def test_4_normal_shutdown_verifies_and_cleans_up_state(self):
        """Scenario 4: verified workbench + proxy + browser stop cleanly and remove state file."""
        inst_id, state = _write_sample_state(self.repo, self.state_path, web_pid=4001, proxy_pid=4002)
        proxy_script = str(self.repo.resolve() / "src" / "bosshunter" / "browser" / "runtime" / "cdp-proxy.mjs")
        profile_dir = str(self.repo / ".bosshunter-chrome")

        state["processes"]["browser"] = {
            "pid": 4003,
            "launch_id": "launch-001",
            "instance_id": inst_id,
            "executable": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "expected_executables": ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
            "start_time": "Wed Dec 30 09:59:55 2026",
            "cmd_markers": ["--remote-debugging-port=9222", f"--user-data-dir={profile_dir}"],
            "launch_arg": "--bosshunter-launch-id=launch-001",
            "port": 9222,
        }
        macos_launcher.save_instance_state(self.state_path, state)

        self.system.processes[4001] = macos_launcher.ProcessInfo(
            pid=4001,
            start_time="Wed Dec 30 10:00:00 2026",
            args="/usr/local/bin/python3.12 -m bosshunter.main web --no-open",
            executable="/usr/local/bin/python3.12",
        )
        self.system.processes[4002] = macos_launcher.ProcessInfo(
            pid=4002,
            start_time="Wed Dec 30 09:59:58 2026",
            args=f"/usr/local/bin/node {proxy_script}",
            executable="/usr/local/bin/node",
        )
        self.system.processes[4003] = macos_launcher.ProcessInfo(
            pid=4003,
            start_time="Wed Dec 30 09:59:55 2026",
            args=f"/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge --remote-debugging-port=9222 --user-data-dir={profile_dir} --bosshunter-launch-id=launch-001",
            executable="/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        )
        self.system.listeners[8686] = [4001]
        self.system.listeners[3456] = [4002]
        self.system.listeners[9222] = [4003]
        self.system.workbench_health[8686] = (
            "healthy",
            {"status": "ok", "instance": inst_id, "launch_id": "launch-001", "pid": 4001},
        )
        self.system.proxy_health[3456] = (
            "healthy",
            {"status": "ok", "runtime": "bosshunter", "instance": inst_id, "launchId": "launch-001", "pid": 4002},
        )

        # Also test that instance_status accurately reports running=True
        st = macos_launcher.instance_status(self.repo, state_path=self.state_path, system=self.system)
        self.assertTrue(st["running"])
        self.assertTrue(st["proxy_running"])
        self.assertTrue(st["browser_running"])
        self.assertFalse(st["conflict"])

        # Normal shutdown terminates all 3 verified PIDs cleanly via SIGTERM
        code, messages = macos_launcher.stop_instance(
            self.repo, state_path=self.state_path, system=self.system
        )
        self.assertEqual(code, 0, messages)
        self.assertEqual(
            self.system.sent_signals,
            [(4001, signal.SIGTERM), (4002, signal.SIGTERM), (4003, signal.SIGTERM)],
        )
        self.assertFalse(self.state_path.exists())
        self.assertTrue(any("已安全关闭" in msg for msg in messages), messages)

    def test_other_repo_instance_is_rejected_and_untouched(self):
        """An instance running from a different checkout must not be reused or stopped."""
        other_repo = Path(self._tmp.name) / "OtherCheckout"
        other_repo.mkdir()
        other_inst_id = macos_launcher.compute_instance_id(other_repo)

        self.system.processes[5001] = macos_launcher.ProcessInfo(
            pid=5001,
            start_time="Wed Dec 30 09:30:00 2026",
            args="/usr/local/bin/python3.12 -m bosshunter.main web --no-open",
            executable="/usr/local/bin/python3.12",
        )
        self.system.listeners[8686] = [5001]
        self.system.workbench_health[8686] = (
            "healthy",
            {"status": "ok", "instance": other_inst_id, "launch_id": "other-launch", "pid": 5001},
        )

        ok, _, errors = macos_launcher.preflight_start(self.repo, state_path=self.state_path, system=self.system)
        self.assertFalse(ok)
        self.assertTrue(errors)

        code, _ = macos_launcher.stop_instance(self.repo, state_path=self.state_path, system=self.system)
        self.assertEqual(code, 1)
        self.assertEqual(self.system.sent_signals, [])

    def test_shell_scripts_avoid_unsafe_pkill_and_unfiltered_lsof(self):
        stop_src = STOP_SCRIPT.read_text(encoding="utf-8")
        start_src = START_SCRIPT.read_text(encoding="utf-8")

        self.assertNotIn("pkill", stop_src)
        self.assertNotIn("lsof -ti :", stop_src)
        self.assertIn("macos_launcher.py", stop_src)
        self.assertIn("macos_launcher.py", start_src)
        self.assertIn("preflight-start", start_src)
        self.assertIn("api/health", start_src)

    def test_real_stop_script_refuses_foreign_http_service(self):
        """Run actual stop_bosshunter.sh against a real foreign HTTP server and verify it stays alive."""
        port = _free_port()
        proxy_port = _free_port()
        state_file = self.repo / "missing.json"

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"not bosshunter")

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            res = subprocess.run(
                [
                    "/bin/bash",
                    str(STOP_SCRIPT),
                    "--port",
                    str(port),
                    "--proxy-port",
                    str(proxy_port),
                    "--state-file",
                    str(state_file),
                    "--python-path",
                    sys.executable,
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("无法确认", res.stderr)
            # Confirm the foreign server is still listening after stop_bosshunter.sh exited.
            self.assertTrue(macos_launcher.MacOSSystem().listening_pids(port))
        finally:
            server.shutdown()
            server.server_close()

    def test_idle_stop_without_state_or_listeners_exits_cleanly(self):
        code, messages = macos_launcher.stop_instance(
            self.repo, state_path=self.state_path, system=self.system
        )
        self.assertEqual(code, 0, messages)
        self.assertEqual(self.system.sent_signals, [])

    def test_instance_status_requires_debug_listener_for_browser_running(self):
        inst_id, state = _write_sample_state(self.repo, self.state_path, web_pid=6001, proxy_pid=6002)
        state["processes"]["browser"] = {
            "pid": 6003,
            "launch_id": "launch-001",
            "instance_id": inst_id,
            "executable": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "expected_executables": ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
            "start_time": "Wed Dec 30 09:59:55 2026",
            "cmd_markers": ["--remote-debugging-port=9222"],
            "launch_arg": "--bosshunter-launch-id=launch-001",
            "port": 9222,
        }
        macos_launcher.save_instance_state(self.state_path, state)
        self.system.processes[6003] = macos_launcher.ProcessInfo(
            pid=6003,
            start_time="Wed Dec 30 09:59:55 2026",
            args="/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge --remote-debugging-port=9222 --bosshunter-launch-id=launch-001",
            executable="/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        )
        # No listener on 9222 -> browser_running must be False!
        st = macos_launcher.instance_status(self.repo, state_path=self.state_path, system=self.system)
        self.assertFalse(st["browser_running"])
        # Once 9222 is actively listened on -> browser_running becomes True.
        self.system.listeners[9222] = [6003]
        st2 = macos_launcher.instance_status(self.repo, state_path=self.state_path, system=self.system)
        self.assertTrue(st2["browser_running"])

    def test_preflight_start_checks_recorded_fallback_proxy_port(self):
        inst_id, _ = _write_sample_state(
            self.repo, self.state_path, web_pid=7001, proxy_pid=7002, proxy_port=3457
        )
        proxy_script = str(self.repo.resolve() / "src" / "bosshunter" / "browser" / "runtime" / "cdp-proxy.mjs")
        self.system.processes[7002] = macos_launcher.ProcessInfo(
            pid=7002,
            start_time="Wed Dec 30 09:59:58 2026",
            args=f"/usr/local/bin/node {proxy_script}",
            executable="/usr/local/bin/node",
        )
        self.system.listeners[3457] = [7002]
        self.system.proxy_health[3457] = (
            "healthy",
            {"status": "ok", "runtime": "bosshunter", "instance": inst_id, "launchId": "launch-001", "pid": 7002},
        )
        ok, payload, errors = macos_launcher.preflight_start(
            self.repo, proxy_port=3456, skip_browser=True, state_path=self.state_path, system=self.system
        )
        self.assertTrue(ok, errors)
        self.assertIn("cdp_proxy", payload["reusable"])
        self.assertEqual(payload["reusable"]["cdp_proxy"]["port"], 3457)


class DefaultChromiumSelectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.apps = Path(self._tmp.name) / "Applications"
        self.apps.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _make_app(
        self,
        name: str,
        bundle_id: str,
        exe_name: str,
        *,
        http_https: bool = True,
        framework_name: str = "",
        chromium_helpers: bool = False,
    ) -> Path:
        app = self.apps / f"{name}.app"
        (app / "Contents" / "MacOS").mkdir(parents=True)
        exe = app / "Contents" / "MacOS" / exe_name
        exe.write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(exe, 0o755)
        plist_data: dict = {
            "CFBundleIdentifier": bundle_id,
            "CFBundleDisplayName": name,
            "CFBundleExecutable": exe_name,
        }
        if http_https:
            plist_data["CFBundleURLTypes"] = [{"CFBundleURLSchemes": ["http", "https"]}]
        (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(plist_data))
        if framework_name:
            fw = app / "Contents" / "Frameworks" / framework_name
            fw.mkdir(parents=True)
            if chromium_helpers:
                helpers = fw / "Versions" / "Current" / "Helpers"
                (helpers / "App Helper (Renderer).app").mkdir(parents=True)
                (helpers / "App Helper (GPU).app").mkdir(parents=True)
        return app

    def test_prefers_system_default_when_chromium_based(self):
        ego = self._make_app("ego lite", "com.citrolabs.ego.lite", "ego lite")
        self._make_app("Microsoft Edge", "com.microsoft.edgemac", "Microsoft Edge")
        chosen = macos_launcher.select_chromium_browser(
            default_app_detector=lambda: ego,
            app_dirs=[self.apps],
        )
        self.assertEqual(chosen.source, "system_default")
        self.assertEqual(chosen.display_name, "ego lite")
        self.assertEqual(chosen.app_path, str(ego))

    def test_falls_back_when_system_default_is_non_chromium_or_arc(self):
        safari = self._make_app("Safari", "com.apple.Safari", "Safari")
        arc = self._make_app("Arc", "company.thebrowser.Browser", "Arc")
        edge = self._make_app("Microsoft Edge", "com.microsoft.edgemac", "Microsoft Edge")
        # Non-browser Electron app must never be mistaken for a browser
        self._make_app(
            "Visual Studio Code",
            "com.microsoft.VSCode",
            "Electron",
            http_https=False,
            framework_name="Electron Framework.framework",
        )

        for default_app in (safari, arc):
            with self.subTest(default_app=default_app.name):
                chosen = macos_launcher.select_chromium_browser(
                    default_app_detector=lambda app=default_app: app,
                    app_dirs=[self.apps],
                )
                self.assertEqual(chosen.source, "fallback")
                self.assertEqual(chosen.app_path, str(edge))

    def test_discovers_unlisted_chromium_browser_structurally(self):
        custom = self._make_app(
            "Dia",
            "company.custom.dia",
            "Dia",
            http_https=True,
            framework_name="DiaBrowser Framework.framework",
            chromium_helpers=True,
        )
        chosen = macos_launcher.select_chromium_browser(
            default_app_detector=lambda: custom,
            app_dirs=[self.apps],
        )
        self.assertTrue(chosen.is_chromium)
        self.assertEqual(chosen.source, "system_default")
        self.assertEqual(chosen.display_name, "Dia")

    def test_explicit_browser_overrides_system_default(self):
        ego = self._make_app("ego lite", "com.citrolabs.ego.lite", "ego lite")
        edge = self._make_app("Microsoft Edge", "com.microsoft.edgemac", "Microsoft Edge")
        chosen = macos_launcher.select_chromium_browser(
            explicit_spec=str(edge),
            default_app_detector=lambda: ego,
            app_dirs=[self.apps],
        )
        self.assertEqual(chosen.source, "explicit")
        self.assertEqual(chosen.app_path, str(edge))


if __name__ == "__main__":
    unittest.main()
