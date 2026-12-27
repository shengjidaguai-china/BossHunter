"""Regression test: ``/navigate`` must not report success when CDP navigation fails.

``Page.navigate`` does not raise for a failed navigation; it returns a result
carrying ``errorText`` (for example ``net::ERR_NAME_NOT_RESOLVED``), and a
protocol-level failure comes back as a top-level ``error`` object. The proxy
used to return HTTP 200 for both shapes, so ``RuntimeClient.navigate`` (which
only checks the status code) reported success and collectors went on to scrape
whatever page was previously loaded in the tab.

Requires Node.js 22+ (same floor as the runtime); skipped otherwise. No real
Chrome is needed: a tiny fake DevTools endpoint stands in for it.
"""

import base64
import contextlib
import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PROXY_SCRIPT = REPO_ROOT / "src" / "bosshunter" / "browser" / "runtime" / "cdp-proxy.mjs"
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _node_executable():
    node = shutil.which("node")
    if not node:
        return None
    try:
        result = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10, check=False)
        major = int((result.stdout or "").strip().lstrip("v").split(".")[0])
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return node if major >= 22 else None


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _read_ws_frame(conn, buffered=b""):
    buf = bytearray(buffered)

    def need(count):
        while len(buf) < count:
            chunk = conn.recv(4096)
            if not chunk:
                return False
            buf.extend(chunk)
        return True

    if not need(2):
        return None
    second = buf[1]
    length = second & 0x7F
    masked = bool(second & 0x80)
    offset = 2
    if length == 126:
        if not need(4):
            return None
        length = int.from_bytes(buf[2:4], "big")
        offset = 4
    elif length == 127:
        if not need(10):
            return None
        length = int.from_bytes(buf[2:10], "big")
        offset = 10
    mask = b""
    if masked:
        if not need(offset + 4):
            return None
        mask = bytes(buf[offset:offset + 4])
        offset += 4
    if not need(offset + length):
        return None
    payload = bytes(buf[offset:offset + length])
    if masked:
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return payload


def _text_frame(payload):
    header = bytearray([0x81])
    size = len(payload)
    if size < 126:
        header.append(size)
    elif size < 65536:
        header.append(126)
        header.extend(size.to_bytes(2, "big"))
    else:
        header.append(127)
        header.extend(size.to_bytes(8, "big"))
    return bytes(header) + payload


class _FakeCdp:
    """Minimal DevTools endpoint whose Page.navigate can fail like Chrome's."""

    def __init__(self):
        self.ws_path = "/devtools/browser/fake"
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(8)
        self.port = int(self._server.getsockname()[1])
        self._stop = threading.Event()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        with contextlib.suppress(OSError, ValueError, KeyError):
            conn.settimeout(15)
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            head, _, rest = data.partition(b"\r\n\r\n")
            parts = head.split(b"\r\n", 1)[0].decode("latin-1", "ignore").split(" ")
            target = parts[1] if len(parts) > 1 else "/"

            if target.startswith("/json/version"):
                body = json.dumps({
                    "Browser": "Chrome/124.0.0.0",
                    "Protocol-Version": "1.3",
                    "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}{self.ws_path}",
                }).encode()
                conn.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    b"Content-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body
                )
                return

            key = ""
            for line in head.split(b"\r\n"):
                if line.lower().startswith(b"sec-websocket-key:"):
                    key = line.split(b":", 1)[1].strip().decode("latin-1")
            accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode()).digest()).decode()
            conn.sendall(
                (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                ).encode()
            )
            payload = _read_ws_frame(conn, rest)
            while payload is not None:
                request = json.loads(payload.decode("utf-8"))
                method = request.get("method")
                if method == "Target.getTargets":
                    reply = {"id": request.get("id"), "result": {
                        "targetInfos": [{"targetId": "t1", "type": "page", "url": "https://example.test/"}]}}
                elif method == "Target.attachToTarget":
                    reply = {"id": request.get("id"), "result": {"sessionId": "s1"}}
                elif method == "Page.navigate":
                    url = (request.get("params") or {}).get("url", "")
                    if "unresolvable" in url:
                        reply = {"id": request.get("id"), "result": {
                            "frameId": "f1", "errorText": "net::ERR_NAME_NOT_RESOLVED"}}
                    elif "protocol-error" in url:
                        reply = {"id": request.get("id"), "error": {"code": -32602, "message": "Invalid url"}}
                    else:
                        reply = {"id": request.get("id"), "result": {"frameId": "f1"}}
                elif method == "Runtime.evaluate":
                    reply = {"id": request.get("id"), "result": {"result": {"type": "string", "value": "complete"}}}
                elif method == "Browser.getVersion":
                    reply = {"id": request.get("id"), "result": {"product": "Chrome/124.0.0.0"}}
                else:
                    reply = {"id": request.get("id"), "result": {}}
                conn.sendall(_text_frame(json.dumps(reply).encode()))
                payload = _read_ws_frame(conn)
        with contextlib.suppress(OSError):
            conn.close()

    def close(self):
        self._stop.set()
        with contextlib.suppress(OSError):
            self._server.close()


class CdpProxyNavigateErrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = _node_executable()
        if not cls.node:
            raise unittest.SkipTest("needs Node.js 22+ (same floor as the bundled runtime)")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = _FakeCdp()
        self.proxy_port = _free_port()
        env = os.environ.copy()
        env["HOME"] = self.tmp.name
        env["LOCALAPPDATA"] = self.tmp.name
        env["BOSSHUNTER_BROWSER_PROXY_PORT"] = str(self.proxy_port)
        env["BOSSHUNTER_CHROME_PORTS"] = str(self.fake.port)
        env["BOSSHUNTER_ENABLE_PORT_GUARD"] = "false"
        self.process = subprocess.Popen(
            [self.node, str(PROXY_SCRIPT)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        self.base = f"http://127.0.0.1:{self.proxy_port}"
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(self.base + "/targets", timeout=3) as response:
                    if response.status == 200:
                        break
            except (OSError, ValueError):
                time.sleep(0.3)
        else:
            self.fail("proxy never became ready")

    def tearDown(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.fake.close()
        self.tmp.cleanup()

    def _navigate(self, url):
        query = urllib.parse.urlencode({"target": "t1", "url": url})
        try:
            with urllib.request.urlopen(f"{self.base}/navigate?{query}", timeout=20) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_successful_navigation_still_returns_200(self):
        status, body = self._navigate("https://example.test/jobs")
        self.assertEqual(status, 200)
        self.assertEqual(body.get("frameId"), "f1")

    def test_navigate_error_text_is_not_reported_as_success(self):
        status, body = self._navigate("https://unresolvable.example.test/jobs")
        self.assertEqual(status, 502)
        self.assertIn("ERR_NAME_NOT_RESOLVED", str(body.get("error", "")))

    def test_navigate_protocol_error_is_not_reported_as_success(self):
        status, body = self._navigate("https://protocol-error.example.test/jobs")
        self.assertEqual(status, 502)
        self.assertIn("Invalid url", str(body.get("error", "")))


if __name__ == "__main__":
    unittest.main()
