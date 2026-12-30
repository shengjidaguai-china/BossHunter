import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import httpx

from bosshunter.web.preflight import check_ai_connection, check_browser_connection, collect_preflight_checks


class AiPreflightTests(unittest.TestCase):
	# Contributor machines may export real Anthropic credentials (they are a
	# documented fallback in ai.credentials); blank them so this assertion is
	# deterministic regardless of the ambient environment.
	@patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": ""})
	def test_missing_api_key_returns_actionable_error(self):
		checks = check_ai_connection({"ai": {"model": "claude-sonnet-4-6"}}, required=True)

		self.assertEqual(checks[0]["id"], "ai_credentials")
		self.assertEqual(checks[0]["status"], "error")
		self.assertIn("填写 API Key", checks[0]["detail"])

	@patch("bosshunter.web.preflight.httpx.get")
	def test_rejected_api_key_is_reported_without_exposing_key(self, http_get):
		http_get.return_value = Mock(status_code=401)
		config = {"ai": {"api_key": "secret-key", "model": "claude-sonnet-4-6"}}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "error")
		self.assertIn("API Key 验证失败", checks[0]["message"])
		self.assertNotIn("secret-key", str(checks))

	@patch("bosshunter.web.preflight.httpx.get")
	def test_valid_api_connection_returns_pass(self, http_get):
		http_get.return_value = Mock(status_code=200)
		config = {"ai": {"api_key": "secret-key", "model": "claude-sonnet-4-6"}}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "pass")
		self.assertIn("连接正常", checks[0]["message"])
		self.assertIn("仅检测模型列表接口", checks[0]["detail"])
		self.assertIn("未发送生成请求", checks[0]["detail"])
		http_get.assert_called_once()
		self.assertFalse(http_get.call_args.kwargs["trust_env"])
		self.assertFalse(http_get.call_args.kwargs["follow_redirects"])

	@patch("bosshunter.web.preflight.httpx.get")
	def test_redirect_response_is_rejected_without_following(self, http_get):
		http_get.return_value = Mock(status_code=307)
		config = {"ai": {"api_key": "secret-key", "model": "claude-sonnet-4-6"}}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "error")
		self.assertIn("重定向", checks[0]["message"])
		self.assertFalse(http_get.call_args.kwargs["follow_redirects"])
		self.assertNotIn("secret-key", str(checks))

	@patch("bosshunter.web.preflight.check_ai_connection")
	@patch("bosshunter.web.preflight.check_browser_connection")
	def test_monitor_checks_ai_as_optional_warning(self, browser_check, ai_check):
		ai_check.return_value = [{"id": "ai_credentials", "title": "AI", "status": "warning", "message": "未填", "detail": "", "action": "config"}]
		browser_check.return_value = []

		checks = collect_preflight_checks("monitor", {"profile": {}})

		ai_check.assert_called_once()
		self.assertFalse(ai_check.call_args.args[1])
		browser_check.assert_called_once()
		self.assertFalse(any("纯采集" in check["message"] for check in checks))

	@patch("bosshunter.web.preflight.check_ai_connection")
	@patch("bosshunter.web.preflight.check_browser_connection")
	def test_rescore_skips_browser_connection_check(self, browser_check, ai_check):
		ai_check.return_value = []
		browser_check.return_value = []

		collect_preflight_checks("rescore", {"profile": {}})

		ai_check.assert_called_once()
		self.assertTrue(ai_check.call_args.args[1])
		browser_check.assert_not_called()

	@patch("bosshunter.web.preflight.check_ai_connection")
	@patch("bosshunter.web.preflight.check_browser_connection")
	def test_invalid_collect_options_returns_without_fake_ai_pass_or_browser_check(self, browser_check, ai_check):
		checks = collect_preflight_checks(
			"collect",
			{"platforms": {"zhilian": {"enabled": True}}},
			{"platform_order": ["zhilian"], "platforms": {"zhilian": {"keywords": [], "cities": []}}, "auto_score": True},
		)

		self.assertEqual([check["id"] for check in checks], ["collection_options"])
		self.assertEqual(checks[0]["status"], "error")
		ai_check.assert_not_called()
		browser_check.assert_not_called()

	def test_openai_compatible_provider_requires_base_url(self):
		config = {
			"ai": {
				"provider": "openai_compatible",
				"api_key": "secret-key",
				"model": "deepseek-chat",
			}
		}

		with patch.dict("os.environ", {}, clear=True):
			checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["id"], "ai_base_url")
		self.assertEqual(checks[0]["status"], "error")

	@patch("bosshunter.web.preflight.httpx.get")
	def test_ai_client_initialization_error_is_reported_as_runtime_failure(self, http_get):
		"""客户端初始化失败发生在请求前，应提示本地环境且不得泄露配置。"""
		api_key = "secret-key-that-must-not-leak"
		base_url = "https://private-api.example/v1"
		http_get.side_effect = TypeError(f"failed with {api_key} at {base_url}")
		config = {
			"ai": {
				"provider": "openai_compatible",
				"service": "custom",
				"base_url": base_url,
				"api_key": api_key,
				"model": "private-model",
			}
		}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["id"], "ai_runtime")
		self.assertEqual(checks[0]["status"], "error")
		self.assertIn("运行环境", checks[0]["message"])
		self.assertIn("Python", checks[0]["detail"])
		self.assertIn("HTTPX", checks[0]["detail"])
		self.assertIn("BossHunter", checks[0]["detail"])
		self.assertNotIn(api_key, str(checks))
		self.assertNotIn(base_url, str(checks))

	@patch("bosshunter.web.preflight.sys.version", "3.13.0a5 (test build)")
	@patch("bosshunter.web.preflight.sys.version_info", Mock(releaselevel="alpha"))
	@patch("bosshunter.web.preflight.httpx.get")
	def test_prerelease_python_adds_runtime_warning(self, http_get):
		"""预发布 Python 可能存在依赖兼容风险，连接成功时也应明确警告。"""
		http_get.return_value = Mock(status_code=200)
		config = {"ai": {"api_key": "secret-key", "model": "claude-sonnet-4-6"}}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "pass")
		warning = next(check for check in checks if check["id"] == "python_runtime")
		self.assertEqual(warning["status"], "warning")
		self.assertIn("预发布", warning["message"])
		self.assertIn("3.13.0a5", warning["detail"])
		self.assertNotIn("secret-key", str(checks))

	@patch("bosshunter.web.preflight.httpx.get")
	def test_ai_timeout_has_specific_feedback(self, http_get):
		http_get.side_effect = httpx.ReadTimeout("timed out")
		config = {"ai": {"api_key": "secret-key", "model": "claude-sonnet-4-6"}}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "error")
		self.assertIn("连接超时", checks[0]["message"])

	@patch("bosshunter.web.preflight.httpx.get")
	def test_invalid_ai_base_url_has_specific_feedback(self, http_get):
		http_get.side_effect = httpx.InvalidURL("Invalid port: ':1'")
		config = {
			"ai": {
				"provider": "openai_compatible",
				"service": "custom",
				"base_url": "http://::1:8000",
				"api_key": "secret-key",
				"model": "local-model",
			}
		}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "error")
		self.assertIn("地址无效", checks[0]["message"])
		self.assertIn("[::1]", checks[0]["detail"])

	@patch("bosshunter.web.preflight.check_ai_connection", return_value=[])
	def test_resume_directory_is_not_a_valid_resume(self, _ai_check):
		with tempfile.TemporaryDirectory() as tmp:
			resume_dir = Path(tmp) / "resume.md"
			resume_dir.mkdir()

			checks = collect_preflight_checks(
				"rescore", {"profile": {"resume_path": str(resume_dir)}}
			)

		resume_checks = [check for check in checks if check["id"] == "resume"]
		self.assertEqual(len(resume_checks), 1)
		self.assertEqual(resume_checks[0]["status"], "error")
	@patch("bosshunter.web.preflight.httpx.get")
	def test_openai_preflight_sends_scoped_extra_headers_without_shadowing_auth(self, http_get):
		http_get.return_value = Mock(status_code=200)
		base = "https://gateway.example/v1"
		config = {
			"ai": {
				"provider": "openai_compatible",
				"service": "custom",
				"base_url": base,
				"api_key": "secret-key",
				"model": "private-model",
				"extra_headers_for": {"service": "custom", "base_url": base},
				"extra_headers": {
					"X-Tenant-Id": "team-1",
					"Authorization": "Bearer attacker",
					"x-api-key": "attacker",
				},
			}
		}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "pass")
		headers = http_get.call_args.kwargs["headers"]
		self.assertEqual(headers["x-tenant-id"], "team-1")
		self.assertEqual(headers["Authorization"], "Bearer secret-key")
		self.assertNotIn("x-api-key", headers)
		self.assertNotIn("attacker", str(headers))

	@patch("bosshunter.web.preflight.httpx.get")
	def test_anthropic_preflight_sends_scoped_extra_headers(self, http_get):
		http_get.return_value = Mock(status_code=200)
		base = "https://anthropic-gateway.example"
		config = {
			"ai": {
				"provider": "anthropic",
				"service": "custom",
				"base_url": base,
				"api_key": "secret-key",
				"model": "claude-test",
				"extra_headers_for": {"service": "custom", "base_url": base},
				"extra_headers": {"X-Tenant-Id": "team-1"},
			}
		}
	@patch("bosshunter.web.preflight.httpx.get")
	def test_credential_with_illegal_header_chars_returns_readable_error(self, http_get):
		for bad_key in ("你的API密钥", "sk-abc def", "sk-abc\ndef", "sk-abc\tdef"):
			with self.subTest(bad_key=repr(bad_key)):
				config = {"ai": {"api_key": bad_key, "model": "claude-sonnet-4-6"}}

				checks = check_ai_connection(config, required=True)

				self.assertEqual(checks[0]["id"], "ai_credentials")
				self.assertEqual(checks[0]["status"], "error")
				self.assertIn("非法字符", checks[0]["message"])
				self.assertNotIn(bad_key, str(checks))
		http_get.assert_not_called()

	@patch("bosshunter.web.preflight.httpx.get")
	def test_credential_surrounding_whitespace_is_stripped(self, http_get):
		http_get.return_value = Mock(status_code=200)
		config = {"ai": {"api_key": "  secret-key\n", "model": "claude-sonnet-4-6"}}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "pass")
		headers = http_get.call_args.kwargs["headers"]
		self.assertEqual(headers["x-api-key"], "secret-key")
		self.assertEqual(headers["anthropic-version"], "2023-06-01")

	@patch("bosshunter.web.preflight.httpx.get")
	def test_preflight_does_not_leak_extra_headers_to_other_endpoints(self, http_get):
		http_get.return_value = Mock(status_code=200)
		config = {
			"ai": {
				"provider": "openai_compatible",
				"service": "custom",
				"base_url": "https://gateway-a.example/v1",
				"api_key": "secret-key",
				"model": "private-model",
				"extra_headers_for": {"service": "custom", "base_url": "https://gateway-b.example/v1"},
				"extra_headers": {"X-Tenant-Id": "team-1"},
			}
		}

		checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["status"], "pass")
		self.assertNotIn("x-tenant-id", http_get.call_args.kwargs["headers"])
		self.assertEqual(http_get.call_args.kwargs["headers"]["Authorization"], "Bearer secret-key")

	@patch("bosshunter.web.preflight.httpx.get")
	def test_auth_token_with_illegal_header_chars_returns_readable_error(self, http_get):
		config = {"ai": {"auth_token": "你的令牌", "model": "claude-sonnet-4-6"}}

		with patch.dict("os.environ", {}, clear=True):
			checks = check_ai_connection(config, required=True)

		self.assertEqual(checks[0]["id"], "ai_credentials")
		self.assertIn("非法字符", checks[0]["message"])
		self.assertNotIn("你的令牌", str(checks))
		http_get.assert_not_called()


class BrowserPreflightTests(unittest.TestCase):
	@patch("bosshunter.web.preflight.run_browser_diagnostics")
	def test_unselected_platform_tabs_are_not_reported(self, diagnostics):
		diagnostics.return_value = {
			"node": {"available": True, "version": "v22"},
			"runtime": True,
			"chrome": True,
			"browser_name": "Google Chrome",
			"browser_product": "Chrome/138.0",
			"boss_tab": {"targetId": "1", "url": "https://www.zhipin.com/web/geek/job"},
			"zhilian_tab": None,
			"errors": [],
			"runtime_url": "http://127.0.0.1:3456",
		}

		checks = check_browser_connection({}, {"platform_order": ["boss"]})

		self.assertFalse(any(check["id"].startswith("zhilian") for check in checks))

	@patch("bosshunter.web.preflight.run_browser_diagnostics")
	def test_zhilian_only_collection_does_not_report_missing_boss_tab(self, diagnostics):
		diagnostics.return_value = {
			"node": {"available": True, "version": "v22"},
			"runtime": True,
			"chrome": True,
			"browser_name": "Google Chrome",
			"browser_product": "Chrome/138.0",
			"boss_tab": None,
			"zhilian_tab": {"targetId": "2"},
			"zhilian_page": {"status": "ready"},
			"errors": [],
			"runtime_url": "http://127.0.0.1:3456",
		}

		checks = check_browser_connection({}, {"platform_order": ["zhilian"]})

		self.assertFalse(any(check["id"].startswith("boss") for check in checks))
		self.assertEqual(next(check for check in checks if check["id"] == "zhilian_tab")["status"], "pass")

	@patch("bosshunter.web.preflight.check_ai_connection")
	@patch("bosshunter.web.preflight.check_browser_connection")
	def test_full_flow_uses_only_explicit_full_flow_platform_order(self, browser_check, ai_check):
		ai_check.return_value = []
		browser_check.return_value = []
		config = {
			"search": {"keywords": ["人力"]},
			"platforms": {
				"boss": {"enabled": True},
				"zhilian": {"enabled": True},
			},
		}

		checks = collect_preflight_checks("full", config)

		platform_check = next(check for check in checks if check["id"] == "full_flow_platform")
		self.assertEqual(platform_check["status"], "pass")
		self.assertIn("执行顺序：boss", platform_check["detail"])
		self.assertIn("只有支持投递的平台", platform_check["detail"])

	@patch("bosshunter.web.preflight.run_browser_diagnostics")
	def test_running_runtime_is_reused_when_node_is_not_on_path(self, diagnostics):
		diagnostics.return_value = {
			"node": {"available": False, "version": None},
			"runtime": True,
			"chrome": True,
			"browser_name": "Google Chrome",
			"browser_product": "Chrome/138.0",
			"boss_tab": {"targetId": "1"},
			"errors": [],
			"runtime_url": "http://127.0.0.1:3456",
		}

		checks = check_browser_connection({})

		runtime_check = next(check for check in checks if check["id"] == "browser_runtime")
		self.assertEqual(runtime_check["status"], "pass")
		self.assertNotIn("Node.js", str(checks))

	@patch("bosshunter.web.preflight.run_browser_diagnostics")
	def test_missing_remote_debugging_is_reported(self, diagnostics):
		diagnostics.return_value = {
			"node": {"available": True, "version": "v22"},
			"runtime": True,
			"chrome": False,
			"errors": ["Chrome is not connected to Browser Runtime."],
			"runtime_url": "http://127.0.0.1:3456",
		}

		checks = check_browser_connection({})

		chrome_check = next(check for check in checks if check["id"] == "chrome_connection")
		self.assertEqual(chrome_check["status"], "error")
		self.assertIn("chrome://inspect/#remote-debugging", chrome_check["detail"])

	@patch("bosshunter.web.preflight.run_browser_diagnostics")
	def test_non_google_browser_is_reported(self, diagnostics):
		diagnostics.return_value = {
			"node": {"available": True, "version": "v22"},
			"runtime": True,
			"chrome": True,
			"browser_product": "Edg/138.0",
			"boss_tab": None,
			"errors": [],
			"runtime_url": "http://127.0.0.1:3456",
		}

		checks = check_browser_connection({})

		product_check = next(check for check in checks if check["id"] == "chrome_product")
		self.assertEqual(product_check["status"], "error")
		self.assertIn("不是 Google Chrome", product_check["message"])

	@patch("bosshunter.web.preflight.run_browser_diagnostics")
	def test_chromium_name_is_rejected_even_when_product_looks_like_chrome(self, diagnostics):
		diagnostics.return_value = {
			"node": {"available": True, "version": "v22"},
			"runtime": True,
			"chrome": True,
			"browser_name": "Chromium",
			"browser_product": "Chrome/138.0",
			"boss_tab": None,
			"errors": [],
			"runtime_url": "http://127.0.0.1:3456",
		}

		checks = check_browser_connection({})

		product_check = next(check for check in checks if check["id"] == "chrome_product")
		self.assertEqual(product_check["status"], "error")
		self.assertIn("Chromium", product_check["message"])

	@patch("bosshunter.web.preflight.run_browser_diagnostics")
	def test_selected_zhilian_requires_real_search_page_state(self, diagnostics):
		diagnostics.return_value = {
			"node": {"available": True, "version": "v22"},
			"runtime": True,
			"chrome": True,
			"browser_name": "Google Chrome",
			"browser_product": "Chrome/138.0",
			"boss_tab": None,
			"zhilian_tab": {"targetId": "2"},
			"zhilian_page": {"status": "login_required", "message": "智联页面要求登录"},
			"errors": [],
			"runtime_url": "http://127.0.0.1:3456",
		}

		checks = check_browser_connection({}, {"platform_order": ["zhilian"]})

		login_check = next(check for check in checks if check["id"] == "zhilian_login")
		self.assertEqual(login_check["status"], "error")
		self.assertIn("要求登录", login_check["message"])


if __name__ == "__main__":
	unittest.main()
