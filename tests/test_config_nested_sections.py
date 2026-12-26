import tempfile
import unittest
from pathlib import Path

from bosshunter.config import DEFAULTS, load_config


class ConfigNestedSectionTests(unittest.TestCase):
    def _load(self, text: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(text, encoding="utf-8")
            return load_config(path)

    def test_scalar_platform_section_falls_back_to_defaults(self):
        cfg = self._load("platforms:\n  boss: hello\n")
        self.assertEqual(cfg["platforms"]["boss"], DEFAULTS["platforms"]["boss"])

    def test_scalar_nested_search_and_filters_fall_back(self):
        cfg = self._load(
            "platforms:\n  boss:\n    search: hello\n"
            "search:\n  filters: hello\n  city_codes: [1, 2]\n"
        )
        self.assertEqual(
            cfg["platforms"]["boss"]["search"],
            DEFAULTS["platforms"]["boss"]["search"],
        )
        self.assertEqual(cfg["search"]["filters"], {})
        self.assertEqual(cfg["search"]["city_codes"], {})

    def test_valid_nested_values_are_preserved(self):
        cfg = self._load(
            "platforms:\n  boss:\n    enabled: false\n    search:\n      max_pages: 7\n"
        )
        self.assertIs(cfg["platforms"]["boss"]["enabled"], False)
        self.assertEqual(cfg["platforms"]["boss"]["search"]["max_pages"], 7)


if __name__ == "__main__":
    unittest.main()
