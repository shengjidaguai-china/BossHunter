import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from bosshunter.web import server


class WebConfigApiTests(unittest.TestCase):
	def test_redacted_config_does_not_return_raw_api_key(self):
		config = {"ai": {"api_key": "test-api-key-12345678", "model": "claude"}}

		redacted = server._redact_config_for_response(config)

		self.assertNotIn("api_key", redacted["ai"])
		self.assertEqual(redacted["ai"]["api_key_masked"], "test***5678")
		self.assertEqual(config["ai"]["api_key"], "test-api-key-12345678")

	def test_config_download_payload_does_not_include_raw_credentials(self):
		payload = server._config_download_payload({
			"ai": {
				"api_key": "test-api-key-12345678",
				"auth_token": "auth-token-12345678",
				"model": "claude",
			}
		})

		self.assertNotIn("test-api-key-12345678", payload)
		self.assertNotIn("auth-token-12345678", payload)
		self.assertNotIn("api_key_masked", payload)
		self.assertNotIn("auth_token_masked", payload)

	def test_write_config_separates_credentials_without_leaving_temp_files(self):
		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			config_path.write_text("ai:\n  model: old\n", encoding="utf-8")
			api_key = "web-api-key-that-must-not-enter-config"

			with patch.object(server, "CONFIG_PATH", config_path):
				server._write_config({"ai": {"model": "new", "api_key": api_key}})

			public_text = config_path.read_text(encoding="utf-8")
			self.assertEqual(yaml.safe_load(public_text)["ai"]["model"], "new")
			self.assertNotIn(api_key, public_text)
			self.assertTrue((Path(tmp) / ".config.credentials.yaml").exists())
			self.assertEqual(list(Path(tmp).glob(".config.*.tmp")), [])

	def test_sanitize_config_strips_display_fields_and_preserves_blank_key(self):
		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			config_path.write_text(
				yaml.dump({"ai": {"api_key": "test-api-key-12345678", "model": "old"}}, sort_keys=False),
				encoding="utf-8",
			)

			with patch.object(server, "CONFIG_PATH", config_path):
				cleaned = server._sanitize_config_for_write({
					"ai": {
						"api_key": "",
						"api_key_masked": "test***5678",
						"model": "new",
					}
				})

		self.assertEqual(cleaned["ai"]["api_key"], "test-api-key-12345678")
		self.assertEqual(cleaned["ai"]["model"], "new")
		self.assertNotIn("api_key_masked", cleaned["ai"])

	def test_sanitize_config_discards_retired_collection_count_fields_without_ai_section(self):
		cleaned = server._sanitize_config_for_write({
			"search": {"target_count": 9},
			"collection": {"default_target_count": 8, "daily_new_jobs_limit": 100},
			"platforms": {
				"boss": {"search": {"target_count": 7}},
				"zhilian": {"search": {"target_count": 6}},
				"51job": {"search": {"target_count": 5}},
			},
		})

		self.assertEqual(cleaned["search"], {})
		self.assertEqual(cleaned["collection"], {})
		for platform in ("boss", "zhilian", "51job"):
			self.assertEqual(cleaned["platforms"][platform]["search"], {})

	def test_sanitize_config_preserves_omitted_api_key(self):
		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			config_path.write_text(
				yaml.dump({"ai": {"api_key": "test-api-key-12345678", "model": "old"}}, sort_keys=False),
				encoding="utf-8",
			)

			with patch.object(server, "CONFIG_PATH", config_path):
				cleaned = server._sanitize_config_for_write({
					"ai": {
						"api_key_masked": "test***5678",
						"model": "new",
					}
				})

		self.assertEqual(cleaned["ai"]["api_key"], "test-api-key-12345678")
		self.assertEqual(cleaned["ai"]["model"], "new")
		self.assertNotIn("api_key_masked", cleaned["ai"])

	def test_sanitize_config_accepts_new_api_key(self):
		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			config_path.write_text(
				yaml.dump({"ai": {"api_key": "test-api-key-old", "model": "old"}}, sort_keys=False),
				encoding="utf-8",
			)

			with patch.object(server, "CONFIG_PATH", config_path):
				cleaned = server._sanitize_config_for_write({
					"ai": {
						"api_key": "test-api-key-new",
						"api_key_masked": "test***-old",
					}
				})

		self.assertEqual(cleaned["ai"]["api_key"], "test-api-key-new")
		self.assertNotIn("api_key_masked", cleaned["ai"])

	def test_sanitize_config_forces_fixed_anthropic_provider(self):
		# Arrange
		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			config_path.write_text(yaml.dump({"ai": {"provider": "anthropic"}}, sort_keys=False), encoding="utf-8")

			# Act
			with patch.object(server, "CONFIG_PATH", config_path):
				cleaned = server._sanitize_config_for_write({"ai": {"provider": "openai", "model": "claude-sonnet-4-6"}})

		# Assert
		self.assertEqual(cleaned["ai"]["provider"], "anthropic")
		self.assertEqual(cleaned["ai"]["model"], "claude-sonnet-4-6")

	def test_sanitize_config_maps_deepseek_service_and_clears_old_credentials(self):
		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			config_path.write_text(
				yaml.dump(
					{
						"ai": {
							"service": "anthropic",
							"provider": "anthropic",
							"api_key": "old-secret",
						}
					},
					sort_keys=False,
				),
				encoding="utf-8",
			)

			with patch.object(server, "CONFIG_PATH", config_path):
				cleaned = server._sanitize_config_for_write({
					"ai": {
						"service": "deepseek",
						"provider": "anthropic",
						"clear_credentials": True,
						"model": "provider-current-model",
					}
				})

		self.assertEqual(cleaned["ai"]["service"], "deepseek")
		self.assertEqual(cleaned["ai"]["provider"], "openai_compatible")
		self.assertNotIn("api_key", cleaned["ai"])
		self.assertNotIn("clear_credentials", cleaned["ai"])

	def test_sanitize_config_keeps_new_key_while_clearing_old_auth_token(self):
		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			config_path.write_text(
				yaml.dump(
					{
						"ai": {
							"service": "anthropic",
							"provider": "anthropic",
							"api_key": "old-secret",
							"auth_token": "old-auth-token",
						}
					},
					sort_keys=False,
				),
				encoding="utf-8",
			)

			with patch.object(server, "CONFIG_PATH", config_path):
				cleaned = server._sanitize_config_for_write({
					"ai": {
						"service": "deepseek",
						"clear_credentials": True,
						"api_key": "new-deepseek-secret",
					}
				})

		self.assertEqual(cleaned["ai"]["api_key"], "new-deepseek-secret")
		self.assertNotIn("auth_token", cleaned["ai"])

	def test_redacted_config_does_not_return_raw_auth_token(self):
		config = {"ai": {"auth_token": "auth-token-12345678", "model": "claude"}}

		redacted = server._redact_config_for_response(config)

		self.assertNotIn("auth_token", redacted["ai"])
		self.assertEqual(redacted["ai"]["auth_token_masked"], "auth***5678")
		self.assertEqual(config["ai"]["auth_token"], "auth-token-12345678")

	def test_sanitize_config_strips_auth_token_display_fields_and_preserves_blank_token(self):
		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			config_path.write_text(
				yaml.dump({"ai": {"auth_token": "auth-token-12345678", "model": "old"}}, sort_keys=False),
				encoding="utf-8",
			)

			with patch.object(server, "CONFIG_PATH", config_path):
				cleaned = server._sanitize_config_for_write({
					"ai": {
						"auth_token": "",
						"auth_token_masked": "auth***5678",
						"has_auth_token": True,
						"model": "new",
					}
				})

		self.assertEqual(cleaned["ai"]["auth_token"], "auth-token-12345678")
		self.assertEqual(cleaned["ai"]["model"], "new")
		self.assertNotIn("auth_token_masked", cleaned["ai"])
		self.assertNotIn("has_auth_token", cleaned["ai"])

	def test_sanitize_config_rejects_non_string_ai_fields(self):
		for field in ("service", "provider", "auth_mode", "token_limit_field"):
			with self.subTest(field=field):
				with self.assertRaises(ValueError):
					server._sanitize_config_for_write({"ai": {field: ["x"]}})

	def test_sanitize_config_rejects_malformed_sections(self):
		for payload in (
			{"collection": "x"},
			{"search": "x"},
			{"platforms": ["boss"]},
			{"ai": "x"},
		):
			with self.subTest(payload=payload):
				with self.assertRaises(ValueError):
					server._sanitize_config_for_write(payload)

		# Unknown sections are left untouched for forward compatibility.
		self.assertEqual(server._sanitize_config_for_write({"future_section": "x"}), {"future_section": "x"})

	def test_config_post_malformed_types_return_400_not_500(self):
		def post(payload):
			encoded = json.dumps(payload).encode()
			result = {}
			environ = {
				"REQUEST_METHOD": "POST",
				"PATH_INFO": "/api/config",
				"QUERY_STRING": "",
				"SERVER_NAME": "127.0.0.1",
				"SERVER_PORT": "8686",
				"wsgi.version": (1, 0),
				"wsgi.url_scheme": "http",
				"wsgi.input": io.BytesIO(encoded),
				"wsgi.errors": io.StringIO(),
				"wsgi.multithread": False,
				"wsgi.multiprocess": False,
				"wsgi.run_once": False,
				"CONTENT_LENGTH": str(len(encoded)),
				"CONTENT_TYPE": "application/json",
				"REMOTE_ADDR": "127.0.0.1",
			}
			response = server.app(environ, lambda status, headers, exc_info=None: result.update(status=int(status.split()[0])))
			try:
				b"".join(value.encode() if isinstance(value, str) else value for value in response)
			finally:
				if hasattr(response, "close"):
					response.close()
			return result["status"]

		with tempfile.TemporaryDirectory() as tmp:
			config_path = Path(tmp) / "config.yaml"
			original = "collection:\n  daily_search_page_limit: 7\n"
			config_path.write_text(original, encoding="utf-8")
			with patch.object(server, "CONFIG_PATH", config_path):
				for payload in (
					{"ai": {"service": ["deepseek"]}},
					{"collection": "x", "profile": "x"},
					{"collection": "x"},
					{"search": "x"},
					{"platforms": ["boss"]},
					{"ai": "x"},
					{"profile": {"salary_min": "abc", "salary_max": 10}},
					{"profile": {"salary_min": [1], "salary_max": 10}},
				):
					with self.subTest(payload=payload):
						self.assertEqual(post(payload), 400)
						self.assertEqual(config_path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
	unittest.main()
