import tempfile
import unittest
from pathlib import Path

from bosshunter.config import load_config


class ConfigAiBaseUrlTests(unittest.TestCase):
    def _load(self, ai_yaml: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.yaml"
            config_path.write_text(f"ai:\n{ai_yaml}", encoding="utf-8")
            return load_config(config_path)

    def test_non_string_base_url_fails_with_readable_error(self):
        for ai_yaml in (
            "  service: custom\n  base_url:\n    url: https://example.com/v1\n",
            "  service: custom\n  base_url: [https://example.com/v1]\n",
            "  service: custom\n  base_url: 12345\n",
        ):
            with self.subTest(ai_yaml=ai_yaml):
                with self.assertRaisesRegex(ValueError, "ai.base_url"):
                    self._load(ai_yaml)

    def test_string_empty_and_null_base_url_still_load(self):
        cfg = self._load("  service: custom\n  base_url: https://example.com/v1\n")
        self.assertEqual(cfg["ai"]["base_url"], "https://example.com/v1")

        cfg = self._load("  service: custom\n  base_url: ''\n")
        self.assertEqual(cfg["ai"]["base_url"], "")

        cfg = self._load("  service: custom\n  base_url:\n")
        self.assertIsNone(cfg["ai"]["base_url"])


if __name__ == "__main__":
    unittest.main()
