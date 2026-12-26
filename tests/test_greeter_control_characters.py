"""Model greeting/review text must not carry terminal or bidi controls."""

import json
import unittest

from bosshunter.ai.greeter import (
    _normalize_greeting_response,
    _parse_review_response,
)


class GreeterControlCharacterTests(unittest.TestCase):
    def test_greeting_strips_ansi_nul_and_bidi_controls(self):
        greeting = _normalize_greeting_response(
            "您好\x1b[31m红色\x1b[0m\x00\x07，\u202e倒置\u202c我做过RAG项目。"
        )
        self.assertEqual(greeting, "您好红色，倒置我做过RAG项目。")

    def test_json_wrapped_greeting_strips_controls(self):
        response = json.dumps(
            {"greeting": "您好\u202eabc\u202c\x1b[31m，我做过RAG。"}
        )
        self.assertEqual(
            _normalize_greeting_response(response),
            "您好abc，我做过RAG。",
        )

    def test_greeting_of_only_controls_is_invalid(self):
        self.assertIsNone(
            _normalize_greeting_response("\x1b[31m\x00\u202e\x07")
        )

    def test_legitimate_text_and_whitespace_preserved(self):
        greeting = "您好👨‍💻，我做过RAG。\n期待沟通！"
        self.assertEqual(_normalize_greeting_response(greeting), greeting)

    def test_review_critique_strips_controls(self):
        response = json.dumps(
            {"avg": 5, "critique": "太长\x1b[31m\u202e建议精简\x00"}
        )
        review = _parse_review_response(response)
        self.assertEqual(review["critique"], "太长建议精简")

    def test_review_critique_of_only_controls_becomes_empty(self):
        response = json.dumps({"avg": 5, "critique": "\x1b[31m\u202e\x00"})
        review = _parse_review_response(response)
        self.assertEqual(review["critique"], "")


if __name__ == "__main__":
    unittest.main()
