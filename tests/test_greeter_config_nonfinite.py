"""Greeter config values written as YAML .inf/-.inf must fall back to defaults.

``int(float('inf'))`` raises OverflowError, which the config conversions in
greeter.py did not catch (only TypeError/ValueError), so a hand-edited
``greeting_max_tokens: .inf`` crashed greeting generation outright.
"""

import math
import unittest
from unittest.mock import patch

from bosshunter.ai import greeter
from bosshunter.ai.credentials import AIRequestError

JOB = {"company": "示例公司", "title": "工程师"}


class GreeterConfigNonfiniteTests(unittest.TestCase):
    def test_call_claude_nonfinite_token_limit_falls_back_to_default(self):
        cases = (
            ("greeting", "greeting_max_tokens", 8192),
            ("greeting_review", "greeting_review_max_tokens", 4096),
        )
        for purpose, key, default in cases:
            for value in (math.inf, -math.inf):
                with self.subTest(purpose=purpose, value=value), patch.object(
                    greeter, "call_anthropic_text", return_value="ok"
                ) as call_text, patch.object(
                    greeter, "run_cancellable", side_effect=lambda fn, config: fn()
                ):
                    result = greeter._call_claude(
                        "prompt", {"ai": {key: value}}, purpose=purpose
                    )
                self.assertEqual(result, "ok")
                self.assertEqual(call_text.call_args.args[2], default)

    def test_nonfinite_max_attempts_falls_back_to_default_retries(self):
        for value in (math.inf, -math.inf):
            with self.subTest(value=value), patch.object(
                greeter,
                "_generate_greeting_once",
                side_effect=[None, "重试招呼语"],
            ) as generate_once:
                result = greeter._generate_with_token_retry(
                    JOB,
                    "简历摘要",
                    {"ai": {"greeting_max_attempts": value}},
                )
            self.assertEqual(result, "重试招呼语")
            self.assertEqual(generate_once.call_count, 2)

    def test_truncation_retry_nonfinite_tokens_fall_back_to_default(self):
        for value in (math.inf, -math.inf):
            with self.subTest(value=value), patch.object(
                greeter,
                "_generate_greeting_once",
                side_effect=[
                    AIRequestError("output_truncated", "回答被截断"),
                    "完整招呼语",
                ],
            ) as generate_once:
                result = greeter._generate_with_token_retry(
                    JOB,
                    "简历摘要",
                    {"ai": {"greeting_max_tokens": value}},
                )
            self.assertEqual(result, "完整招呼语")
            # Default 8192 doubled for the truncation retry.
            self.assertEqual(generate_once.call_args.kwargs["max_tokens"], 16384)


if __name__ == "__main__":
    unittest.main()
