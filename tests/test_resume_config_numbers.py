"""Malformed resume numeric config values fall back to defaults."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from bosshunter.ai import resume


class ResumeConfigNumberTests(unittest.TestCase):
    def test_nonfinite_pages_and_chars_fall_back_to_defaults(self):
        for value in (float("inf"), float("-inf"), float("nan"), True, "abc", None):
            with self.subTest(value=value):
                config = {"ai": {"resume_max_pages": value, "resume_max_chars": value}}
                pages = resume._resume_max_pages_from_config(config)
                self.assertEqual(pages, resume.DEFAULT_RESUME_MAX_PAGES)
                self.assertEqual(
                    resume._resume_max_chars_from_config(config, pages),
                    resume.DEFAULT_RESUME_MAX_PAGES * resume.DEFAULT_RESUME_CHARS_PER_PAGE,
                )

    def test_valid_pages_and_chars_are_kept(self):
        config = {"ai": {"resume_max_pages": 2, "resume_max_chars": "3000"}}
        self.assertEqual(resume._resume_max_pages_from_config(config), 2)
        self.assertEqual(resume._resume_max_chars_from_config(config, 2), 3000)

    def test_malformed_max_tokens_falls_back_instead_of_failing_call(self):
        seen = {}

        def fake_call(prompt, config, max_tokens):
            seen["max_tokens"] = max_tokens
            return "ok"

        for value in (float("inf"), float("-inf"), "abc", 0, -5, True):
            with self.subTest(value=value):
                with patch.object(resume, "call_anthropic_text", fake_call):
                    self.assertEqual(
                        resume._call_claude("prompt", {"ai": {"resume_max_tokens": value}}),
                        "ok",
                    )
                self.assertEqual(seen["max_tokens"], 8000)

    def test_valid_max_tokens_is_kept(self):
        with patch.object(
            resume, "call_anthropic_text", lambda prompt, config, max_tokens: str(max_tokens)
        ):
            self.assertEqual(
                resume._call_claude("prompt", {"ai": {"resume_max_tokens": 4096}}),
                "4096",
            )


if __name__ == "__main__":
    unittest.main()
