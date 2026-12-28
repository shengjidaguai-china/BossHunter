"""Deeply nested AI responses degrade to typed errors, not RecursionError."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bosshunter.ai import credentials


def _deep_list(depth=10000):
    value = "hello"
    for _ in range(depth):
        value = [value]
    return value


def _deep_dict(depth=10000):
    value = {"type": "text", "text": "hi"}
    for _ in range(depth):
        value = {"type": "text", "content": value}
    return value


class ExtractTextContentDepthTest(unittest.TestCase):
    def test_deeply_nested_list_content_returns_none(self):
        self.assertIsNone(credentials._extract_text_content(_deep_list()))

    def test_deeply_nested_dict_content_returns_none(self):
        self.assertIsNone(credentials._extract_text_content(_deep_dict()))

    def test_deeply_nested_object_content_returns_none(self):
        value = SimpleNamespace(type="text", text="hi")
        for _ in range(10000):
            value = SimpleNamespace(type="text", content=value)
        self.assertIsNone(credentials._extract_text_content(value))

    def test_normally_nested_content_still_extracted(self):
        value = [
            {"type": "thinking", "thinking": "reasoning"},
            {"type": "text", "content": [{"type": "text", "text": "answer"}]},
        ]
        self.assertEqual(credentials._extract_text_content(value), "answer")
        # Moderate nesting within the limit keeps working.
        self.assertEqual(credentials._extract_text_content(_deep_list(10)), "hello")


class OpenAICompatibleDeepNestingTest(unittest.TestCase):
    config = {
        "ai": {
            "service": "deepseek",
            "provider": "openai_compatible",
            "model": "deepseek-chat",
        }
    }

    def _call_with_response(self, response):
        with (
            patch.dict("os.environ", {"DEEPSEEK_API_KEY": "placeholder-key"}, clear=True),
            patch("bosshunter.ai.credentials.httpx.post", return_value=response),
        ):
            return credentials.call_openai_compatible_text("prompt", self.config, 256)

    def test_deeply_nested_json_body_raises_invalid_response(self):
        body = "[" * 10000 + "]" * 10000

        class Response:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return json.loads(body)

        with self.assertRaises(credentials.AIRequestError) as raised:
            self._call_with_response(Response())
        self.assertEqual(raised.exception.kind, "invalid_response")

    def test_deeply_nested_content_raises_empty_response(self):
        payload = {"choices": [{"message": {"content": _deep_list()}}]}

        class Response:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return payload

        with self.assertRaises(credentials.AIRequestError) as raised:
            self._call_with_response(Response())
        self.assertEqual(raised.exception.kind, "empty_response")


if __name__ == "__main__":
    unittest.main()
