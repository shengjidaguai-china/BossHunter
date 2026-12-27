import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from bosshunter.portable_launcher import (
    EnsureResult,
    ensure_workbench,
    instance_id,
    main,
    probe_health,
)


class FakeProcess:
    def __init__(self, returncode=None):
        self.returncode = returncode
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        if self.returncode is None:
            self.returncode = -15

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed = True


def _free_port() -> int:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _serve_once(status: int, body: bytes):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


class InstanceIdTests(unittest.TestCase):
    def test_same_directory_has_stable_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.assertEqual(instance_id(base), instance_id(f"{base}{os.sep}"))
            other = Path(tmp) / "other"
            other.mkdir()
            self.assertNotEqual(instance_id(base), instance_id(other))

    def test_health_reports_runtime_directory_identity(self):
        from bosshunter.web import server

        original = server.BASE_DIR
        try:
            with tempfile.TemporaryDirectory() as tmp:
                server.set_base_dir(Path(tmp))
                payload = json.loads(server.health())
                self.assertEqual(payload["status"], "ok")
                self.assertEqual(payload["instance"], instance_id(tmp))
        finally:
            server.set_base_dir(original)


class ProbeHealthTests(unittest.TestCase):
    def test_healthy_payload(self):
        server, port = _serve_once(200, json.dumps({"status": "ok", "version": "2.4.0", "instance": "abc"}).encode())
        try:
            state, payload = probe_health(port, timeout=2)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(state, "healthy")
        self.assertEqual(payload["instance"], "abc")

    def test_http_error_is_unhealthy(self):
        server, port = _serve_once(500, b'{"error": "boom"}')
        try:
            self.assertEqual(probe_health(port, timeout=2), ("unhealthy", None))
        finally:
            server.shutdown()
            server.server_close()

    def test_non_workbench_json_is_unhealthy(self):
        server, port = _serve_once(200, b'{"status": "starting"}')
        try:
            self.assertEqual(probe_health(port, timeout=2), ("unhealthy", None))
        finally:
            server.shutdown()
            server.server_close()

    def test_non_json_body_is_unhealthy(self):
        server, port = _serve_once(200, b"<html>hello</html>")
        try:
            self.assertEqual(probe_health(port, timeout=2), ("unhealthy", None))
        finally:
            server.shutdown()
            server.server_close()

    def test_oversized_health_body_is_unhealthy(self):
        body = json.dumps({"status": "ok", "instance": "abc", "pad": "x" * (128 * 1024)}).encode()
        server, port = _serve_once(200, body)
        try:
            self.assertEqual(probe_health(port, timeout=2), ("unhealthy", None))
        finally:
            server.shutdown()
            server.server_close()

    def test_redirect_to_healthy_service_is_unhealthy_and_not_followed(self):
        # A foreign service on the workbench port must not be able to make
        # the identity probe report "healthy" by redirecting it to some
        # other service (another install, an internal endpoint, or a
        # remote URL echoing the expected instance id).
        target_hits = []

        class TargetHandler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                target_hits.append(self.path)
                body = json.dumps({"status": "ok", "instance": "abc"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        target = HTTPServer(("127.0.0.1", 0), TargetHandler)
        threading.Thread(target=target.serve_forever, daemon=True).start()
        target_port = target.server_address[1]

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{target_port}/api/health")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        redirector = HTTPServer(("127.0.0.1", 0), RedirectHandler)
        threading.Thread(target=redirector.serve_forever, daemon=True).start()
        try:
            state, payload = probe_health(redirector.server_address[1], timeout=2)
        finally:
            redirector.shutdown()
            redirector.server_close()
            target.shutdown()
            target.server_close()
        self.assertEqual(state, "unhealthy")
        self.assertIsNone(payload)
        self.assertEqual(target_hits, [])

    def test_closed_port_is_unreachable(self):
        self.assertEqual(probe_health(_free_port(), timeout=1), ("unreachable", None))


class EnsureWorkbenchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dist_root = Path(self._tmp.name)
        self.log_path = self.dist_root / "workbench.log"
        self.port = 8686
        self.python_exe = self.dist_root / "python" / "python.exe"
        self.expected = instance_id(self.dist_root)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, probe, spawn=None, timeout=2.0):
        spawn_calls = []

        def default_spawn(*args):
            spawn_calls.append(args)
            return FakeProcess()

        result = ensure_workbench(
            self.dist_root,
            self.port,
            self.python_exe,
            self.log_path,
            timeout=timeout,
            probe=probe,
            spawn=spawn or default_spawn,
            sleep=lambda _seconds: None,
            clock=iter(range(0, 100)).__next__,
        )
        return result, spawn_calls

    def test_reuses_own_instance_without_spawning(self):
        result, spawn_calls = self._run(
            lambda port, timeout: ("healthy", {"status": "ok", "version": "1", "instance": self.expected})
        )
        self.assertTrue(result.ok)
        self.assertTrue(result.reused)
        self.assertEqual(spawn_calls, [])

    def test_rejects_foreign_healthy_service(self):
        for payload in (
            {"status": "ok", "version": "1"},
            {"status": "ok", "version": "1", "instance": "another-install"},
        ):
            with self.subTest(payload=payload):
                result, spawn_calls = self._run(lambda port, timeout, payload=payload: ("healthy", payload))
                self.assertFalse(result.ok)
                self.assertFalse(result.reused)
                self.assertIn("占用", result.message)
                self.assertEqual(spawn_calls, [])

    def test_rejects_unhealthy_service(self):
        result, spawn_calls = self._run(lambda port, timeout: ("unhealthy", None))
        self.assertFalse(result.ok)
        self.assertIn("占用", result.message)
        self.assertEqual(spawn_calls, [])

    def test_normal_startup(self):
        states = iter([("unreachable", None), ("unreachable", None), ("healthy", {"status": "ok", "instance": self.expected})])
        result, spawn_calls = self._run(lambda port, timeout: next(states))
        self.assertTrue(result.ok)
        self.assertFalse(result.reused)
        self.assertEqual(len(spawn_calls), 1)
        self.assertIn("已启动", result.message)

    def test_startup_timeout_fails_closed_and_stops_process(self):
        process = FakeProcess()
        self.log_path.write_text("line 1\nline 2\n", encoding="utf-8")
        result, _ = self._run(lambda port, timeout: ("unreachable", None), spawn=lambda *a: process, timeout=2.0)
        self.assertFalse(result.ok)
        self.assertIn("未就绪", result.message)
        self.assertTrue(process.terminated)
        self.assertIn("line 2", result.log_tail)

    def test_process_exit_reports_failure_and_log_tail(self):
        process = FakeProcess(returncode=1)
        self.log_path.write_text("OSError: [WinError 10048] address in use\n", encoding="utf-8")
        result, _ = self._run(lambda port, timeout: ("unreachable", None), spawn=lambda *a: process)
        self.assertFalse(result.ok)
        self.assertIn("启动失败", result.message)
        self.assertIn("address in use", result.log_tail)

    def test_instance_mismatch_during_startup_fails_closed(self):
        process = FakeProcess()
        states = iter([("unreachable", None), ("healthy", {"status": "ok", "instance": "someone-else"})])
        result, _ = self._run(lambda port, timeout: next(states), spawn=lambda *a: process)
        self.assertFalse(result.ok)
        self.assertIn("不属于当前目录", result.message)
        self.assertTrue(process.terminated)


class LauncherCliTests(unittest.TestCase):
    def test_cli_success_prints_message(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("bosshunter.portable_launcher.ensure_workbench", return_value=EnsureResult(True, False, "本地工作台已启动")), \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(["--dist-root", tempfile.gettempdir(), "--port", "8686"])
        self.assertEqual(code, 0)
        self.assertIn("本地工作台已启动", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")

    def test_cli_failure_prints_diagnostics_to_stderr(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        failure = EnsureResult(False, False, "本地工作台启动失败", "Traceback: port in use")
        with patch("bosshunter.portable_launcher.ensure_workbench", return_value=failure), \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(["--dist-root", tempfile.gettempdir(), "--port", "8686"])
        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("本地工作台启动失败", stderr.getvalue())
        self.assertIn("port in use", stderr.getvalue())

    def test_cli_rejects_invalid_port(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(main(["--dist-root", tempfile.gettempdir(), "--port", "0"]), 2)
        self.assertIn("Invalid port", stderr.getvalue())

    def test_cli_rejects_non_positive_or_non_finite_timeout(self):
        for timeout in ("0", "-1", "nan", "inf", "-inf"):
            with self.subTest(timeout=timeout):
                stderr = io.StringIO()
                with patch("bosshunter.portable_launcher.ensure_workbench") as ensure, \
                     contextlib.redirect_stderr(stderr):
                    code = main(["--dist-root", tempfile.gettempdir(), f"--timeout={timeout}"])
                self.assertEqual(code, 2)
                self.assertIn("Invalid timeout", stderr.getvalue())
                ensure.assert_not_called()

    def test_cli_accepts_positive_timeout(self):
        with patch(
            "bosshunter.portable_launcher.ensure_workbench",
            return_value=EnsureResult(True, False, "ok"),
        ) as ensure, contextlib.redirect_stdout(io.StringIO()):
            code = main(["--dist-root", tempfile.gettempdir(), "--timeout", "0.5"])
        self.assertEqual(code, 0)
        self.assertEqual(ensure.call_args.kwargs["timeout"], 0.5)


if __name__ == "__main__":
    unittest.main()
