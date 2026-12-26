import unittest
from unittest.mock import patch

from bosshunter.ai import credentials

MALFORMED = ({"key": "placeholder"}, ["placeholder"], 12345, True)


class NonStringCredentialConfigTests(unittest.TestCase):
    def setUp(self):
        credentials._MODEL_RESOLVE_CACHE.clear()

    def test_malformed_api_key_falls_back_to_env(self):
        for bad in MALFORMED:
            with self.subTest(bad=type(bad).__name__):
                with patch.dict(
                    "os.environ", {"ANTHROPIC_API_KEY": "env-placeholder"}, clear=True
                ):
                    config = {"ai": {"api_key": bad}}
                    self.assertEqual(
                        credentials.get_anthropic_api_key(config), "env-placeholder"
                    )
                    self.assertEqual(
                        credentials.get_ai_key_source(config), "ANTHROPIC_API_KEY"
                    )

    def test_malformed_api_key_does_not_block_valid_auth_token(self):
        with patch.dict("os.environ", {}, clear=True):
            config = {"ai": {"api_key": {"key": "x"}, "auth_token": "token-placeholder"}}
            self.assertEqual(credentials.get_anthropic_api_key(config), "token-placeholder")
            self.assertEqual(
                credentials.get_ai_key_source(config), "本地配置（Auth Token）"
            )

    def test_client_kwargs_skip_malformed_credentials(self):
        with patch.dict(
            "os.environ",
            {
                "ANTHROPIC_API_KEY": "env-key-placeholder",
                "ANTHROPIC_AUTH_TOKEN": "env-token-placeholder",
            },
            clear=True,
        ):
            kwargs = credentials.build_anthropic_client_kwargs(
                {"ai": {"api_key": ["x"], "auth_token": 12345}}
            )
            self.assertEqual(kwargs["api_key"], "env-key-placeholder")
            self.assertEqual(kwargs["auth_token"], "env-token-placeholder")

        with patch.dict("os.environ", {}, clear=True):
            kwargs = credentials.build_anthropic_client_kwargs(
                {"ai": {"api_key": "key-placeholder", "auth_token": {"token": "x"}}}
            )
            self.assertEqual(kwargs["api_key"], "key-placeholder")
            self.assertNotIn("auth_token", kwargs)

    def test_resolve_model_does_not_crash_on_malformed_credential(self):
        config = {
            "ai": {
                "api_key": {"key": "x"},
                "base_url": "https://example.com/v1",
            }
        }
        with patch.dict("os.environ", {}, clear=True), patch.object(
            credentials.httpx, "get", side_effect=RuntimeError("offline")
        ):
            self.assertEqual(
                credentials.resolve_anthropic_model("some-model", config), "some-model"
            )

    def test_openai_compatible_malformed_key_falls_back_to_env(self):
        with patch.dict(
            "os.environ", {"OPENAI_API_KEY": "env-placeholder"}, clear=True
        ):
            config = {"ai": {"provider": "openai_compatible", "api_key": ["x"]}}
            self.assertEqual(credentials.get_ai_api_key(config), "env-placeholder")


if __name__ == "__main__":
    unittest.main()
