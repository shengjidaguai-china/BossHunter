"""Security regression tests for PII redaction, API CSRF/rebinding, and CDP proxy guards."""

from __future__ import annotations

import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from bosshunter.ai import greeter, pii_redactor, resume, scorer
from bosshunter.web import server

REPO_ROOT = Path(__file__).resolve().parents[1]
PROXY_SCRIPT = REPO_ROOT / "src" / "bosshunter" / "browser" / "runtime" / "cdp-proxy.mjs"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class PiiRedactorTests(unittest.TestCase):
    def test_should_redact_resume_pii_policy(self):
        self.assertTrue(
            pii_redactor.should_redact_resume_pii(
                {"ai": {"service": "deepseek", "provider": "openai_compatible"}}
            )
        )
        self.assertTrue(
            pii_redactor.should_redact_resume_pii(
                {"ai": {"service": "openai", "provider": "openai_compatible"}}
            )
        )
        self.assertTrue(
            pii_redactor.should_redact_resume_pii(
                {"ai": {"service": "anthropic", "provider": "anthropic"}}
            )
        )
        self.assertFalse(
            pii_redactor.should_redact_resume_pii(
                {"ai": {"service": "ollama", "provider": "openai_compatible", "base_url": "http://127.0.0.1:11434/v1"}}
            )
        )
        self.assertFalse(
            pii_redactor.should_redact_resume_pii(
                {"ai": {"service": "custom", "provider": "openai_compatible", "base_url": "http://localhost:1234/v1"}}
            )
        )
        self.assertFalse(
            pii_redactor.should_redact_resume_pii(
                {"ai": {"service": "codex_cli", "provider": "local_cli"}}
            )
        )
        self.assertFalse(
            pii_redactor.should_redact_resume_pii(
                {"ai": {"service": "deepseek", "provider": "openai_compatible", "redact_resume_pii": False}}
            )
        )

    def test_scorer_and_greeter_redact_pii_while_keeping_job_facts(self):
        raw_resume = (
            "# 张三\n\n"
            "手机：+86 13812345678\n"
            "邮箱：zhangsan@company.com\n"
            "身份证：11010119900101123X\n"
            "作品集：https://portfolio.example.org/zhangsan\n"
            "教育经历：2018.09 - 2022.06 示例大学 本科\n"
            "成果：转化率提升 35%\n"
        )
        cloud_cfg = {"ai": {"service": "deepseek", "provider": "openai_compatible"}}
        job = {
            "title": "后端工程师",
            "company": "示例科技",
            "city": "上海",
            "salary": "25-35K",
            "experience": "3-5年",
            "jd": "Python",
        }

        scoring_prompt = scorer._build_scoring_prompt(job, raw_resume, cloud_cfg)
        self.assertNotIn("13812345678", scoring_prompt)
        self.assertNotIn("zhangsan@company.com", scoring_prompt)
        self.assertNotIn("11010119900101123X", scoring_prompt)
        self.assertIn("[手机号已脱敏]", scoring_prompt)
        self.assertIn("[邮箱已脱敏]", scoring_prompt)
        self.assertIn("[身份证号已脱敏]", scoring_prompt)
        self.assertIn("https://portfolio.example.org/zhangsan", scoring_prompt)
        self.assertIn("2018.09 - 2022.06", scoring_prompt)
        self.assertIn("35%", scoring_prompt)

        with tempfile.TemporaryDirectory() as tmp:
            resume_path = Path(tmp) / "resume.md"
            resume_path.write_text(raw_resume, encoding="utf-8")
            cfg = {**cloud_cfg, "profile": {"resume_path": str(resume_path)}}
            summary = greeter._get_resume_summary(cfg)
            full_text = greeter._get_resume_text(cfg)

        self.assertNotIn("13812345678", summary)
        self.assertNotIn("zhangsan@company.com", summary)
        self.assertNotIn("11010119900101123X", summary)
        self.assertIn("https://portfolio.example.org/zhangsan", summary)
        self.assertIn("13812345678", full_text)

    def test_urls_with_11_digit_ids_or_at_handles_are_not_corrupted(self):
        sample = (
            "手机：13812345678\n"
            "邮箱：alice@company.com\n"
            "作品集：https://example.com/item/13812345678.html\n"
            "博客：https://medium.com/@alice.dev/post\n"
            "带参数网址：https://example.com/u@foo.com/view\n"
        )
        redacted, _ = pii_redactor.redact_resume_pii(sample, reversible=False)
        self.assertIn("[手机号已脱敏]", redacted)
        self.assertIn("[邮箱已脱敏]", redacted)
        self.assertIn("https://example.com/item/13812345678.html", redacted)
        self.assertIn("https://medium.com/@alice.dev/post", redacted)
        self.assertIn("https://example.com/u@foo.com/view", redacted)

        rev_redacted, mapping = pii_redactor.redact_resume_pii(sample, reversible=True)
        self.assertNotIn("alice@company.com", rev_redacted)
        self.assertIn("https://example.com/item/13812345678.html", rev_redacted)
        restored = pii_redactor.restore_resume_pii(rev_redacted, mapping)
        self.assertEqual(restored, sample)

        # URL followed by Chinese punctuation must not swallow following phone number.
        mixed = "主页：https://example.com/me，手机13812345678"
        redacted_mixed, mixed_map = pii_redactor.redact_resume_pii(mixed, reversible=True)
        self.assertIn("https://example.com/me", redacted_mixed)
        self.assertNotIn("13812345678", redacted_mixed)
        # Even if LLM formats the placeholder phone with dashes, restore still succeeds.
        phone_token = next(tok for tok, orig in mixed_map.items() if orig == "13812345678")
        dashed = redacted_mixed.replace(phone_token, f"{phone_token[:3]}-{phone_token[3:7]}-{phone_token[7:]}")
        self.assertEqual(pii_redactor.restore_resume_pii(dashed, mixed_map), mixed)

    @patch("bosshunter.ai.resume.new_tab", return_value=None)
    @patch("bosshunter.ai.resume._render_pdf", return_value=False)
    @patch("bosshunter.ai.resume._call_claude")
    @patch("bosshunter.ai.resume.get_db")
    def test_generate_tailored_resume_redacts_prompt_and_restores_locally(
        self, get_db, call_claude, render_pdf, _new_tab
    ):
        db = Mock()
        db.execute.return_value.fetchone.return_value = {
            "id": "job-pii",
            "company": "Acme",
            "title": "Python 工程师",
            "salary": "25-35K",
            "jd": "负责后端服务研发",
        }
        get_db.return_value = db

        captured_prompts: list[str] = []

        def _fake_model(prompt, config):
            captured_prompts.append(prompt)
            # Extract the redacted resume block from the tail of the prompt
            start = prompt.rindex("# 张三")
            end = prompt.index("\n\n", prompt.index("负责后端服务研发", start))
            tail = prompt[start:end].replace("负责后端服务研发", "主导 Python 后端服务研发")
            return f"{tail}\n{resume.RESUME_COMPLETION_MARKER}"

        call_claude.side_effect = _fake_model

        base_resume = (
            "# 张三\n\n"
            "## 基本信息\n\n"
            "手机：13812345678\n"
            "邮箱：zhangsan@company.com\n"
            "身份证：11010119900101123X\n\n"
            "## 工作经历\n\n"
            "### 示例公司 | 后端工程师\n\n"
            "负责后端服务研发\n"
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            resume_path = root / "resume.md"
            output_dir = root / "out"
            resume_path.write_text(base_resume, encoding="utf-8")

            result = resume.generate_tailored_resume(
                "job-pii",
                {
                    "ai": {"service": "deepseek", "provider": "openai_compatible"},
                    "profile": {
                        "resume_path": str(resume_path),
                        "resume_output_dir": str(output_dir),
                    },
                },
            )

            self.assertIsNotNone(result)
            written = result.read_text(encoding="utf-8")

        self.assertTrue(captured_prompts)
        for sent in captured_prompts:
            self.assertNotIn("13812345678", sent)
            self.assertNotIn("zhangsan@company.com", sent)
            self.assertNotIn("11010119900101123X", sent)
        self.assertIn("13812345678", written)
        self.assertIn("zhangsan@company.com", written)
        self.assertIn("11010119900101123X", written)
        self.assertEqual(resume._find_blocking_integrity_issues(written, base_resume), [])


class WebApiSameOriginGuardTests(unittest.TestCase):
    def _request(self, path: str, method: str = "GET", json_body: dict | None = None, environ_overrides=None):
        path_info, _, query_string = path.partition("?")
        status_headers = {}

        def start_response(status, headers, exc_info=None):
            status_headers["status"] = status
            status_headers["headers"] = dict(headers)

        request_body = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
        environ = {
            "REMOTE_ADDR": "127.0.0.1",
            "REQUEST_METHOD": method,
            "PATH_INFO": path_info,
            "QUERY_STRING": query_string,
            "SERVER_NAME": "127.0.0.1",
            "SERVER_PORT": "8686",
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(request_body),
            "wsgi.errors": io.StringIO(),
            "wsgi.multithread": False,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
        }
        if json_body is not None:
            environ["CONTENT_LENGTH"] = str(len(request_body))
            environ["CONTENT_TYPE"] = "application/json"
        environ.update(environ_overrides or {})
        response_iter = server.app(environ, start_response)
        try:
            body = b"".join(
                chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
                for chunk in response_iter
            ).decode("utf-8")
        finally:
            close = getattr(response_iter, "close", None)
            if close:
                close()
        return status_headers["status"], status_headers["headers"], body

    def test_api_routes_block_cross_site_and_dns_rebinding(self):
        denied = [
            {"HTTP_HOST": "evil.example:8686"},
            {"HTTP_HOST": "127.0.0.1:8686", "HTTP_ORIGIN": "https://evil.example"},
            {"HTTP_HOST": "127.0.0.1:8686", "HTTP_ORIGIN": "null"},
            {"HTTP_HOST": "127.0.0.1:8686", "HTTP_SEC_FETCH_SITE": "cross-site"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            server.set_base_dir(Path(tmp))
            for overrides in denied:
                for path, method, payload in (
                    ("/api/config", "GET", None),
                    ("/api/jobs", "GET", None),
                    ("/api/workbench/deliver", "POST", {"job_ids": []}),
                ):
                    with self.subTest(overrides=overrides, path=path):
                        status, _, body = self._request(path, method, payload, overrides)
                        self.assertTrue(status.startswith("403"), f"{status}: {body}")
                        self.assertEqual(json.loads(body)["code"], "api_same_origin_only")

            for overrides in (
                {"HTTP_HOST": "127.0.0.1:8686", "HTTP_ORIGIN": "http://127.0.0.1:8686", "HTTP_SEC_FETCH_SITE": "same-origin"},
                {"HTTP_HOST": "127.0.0.1:8686"},
                {"HTTP_HOST": "localhost:8686"},
            ):
                with self.subTest(allowed=overrides):
                    status, _, body = self._request("/api/health", "GET", None, overrides)
                    self.assertTrue(status.startswith("200"), f"{status}: {body}")


class CdpProxySecurityGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which("node")
        if not cls.node:
            candidate_root = Path.home() / "Library" / "Application Support" / "fnm" / "node-versions"
            matches = sorted(candidate_root.glob("*/installation/bin/node"), reverse=True)
            cls.node = str(matches[0]) if matches else None
        if not cls.node:
            raise unittest.SkipTest("Node.js 22+ is required")

    def setUp(self):
        self.port = _free_port()
        env = os.environ.copy()
        env["BOSSHUNTER_BROWSER_PROXY_PORT"] = str(self.port)
        self.proc = subprocess.Popen(
            [self.node, str(PROXY_SCRIPT)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                status, _ = self._raw_get("/health", {})
                if status == 200:
                    return
            except OSError:
                time.sleep(0.1)
        self.fail("cdp-proxy did not start in time")

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def _raw_get(self, path: str, headers: dict[str, str]) -> tuple[int, str]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8")
        finally:
            conn.close()

    def test_proxy_allows_local_and_blocks_cross_origin_or_bad_host(self):
        status, body = self._raw_get("/health", {})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["runtime"], "bosshunter")

        status, _ = self._raw_get("/health", {"Sec-Fetch-Site": "none"})
        self.assertEqual(status, 200)

        for headers, path in (
            ({"Origin": "https://evil.example"}, "/health"),
            ({"Origin": "https://evil.example"}, "/targets"),
            ({"Sec-Fetch-Site": "cross-site"}, "/health"),
            ({"Sec-Fetch-Site": "same-origin"}, "/targets"),
            ({"Host": f"evil.example:{self.port}"}, "/health"),
            ({"Host": f"evil.example:{self.port}"}, "/targets"),
            ({"Host": "127.0.0.1"}, "/health"),
            ({"Host": "localhost"}, "/targets"),
        ):
            with self.subTest(headers=headers, path=path):
                status, body = self._raw_get(path, headers)
                self.assertEqual(status, 403, f"{headers} {path} -> {status}: {body}")


if __name__ == "__main__":
    unittest.main()
