"""Legacy top-level ``search`` settings must survive platform defaults."""

import tempfile
import unittest
from pathlib import Path

import yaml

from bosshunter.collection.orchestrator import normalize_collection_options
from bosshunter.config import load_config


class LegacySearchDefaultsTests(unittest.TestCase):
    def _load(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(yaml.safe_dump(data), encoding="utf-8")
            return load_config(path)

    def test_legacy_max_pages_and_sort_are_not_shadowed_by_platform_defaults(self):
        config = self._load({
            "search": {
                "keywords": ["后端"],
                "cities": ["上海"],
                "max_pages": 7,
                "sort": "newest",
            },
        })

        boss_search = config["platforms"]["boss"]["search"]
        self.assertEqual(boss_search["max_pages"], 7)
        self.assertEqual(boss_search["sort"], "newest")
        normalized = normalize_collection_options(config)["platforms"]["boss"]
        self.assertEqual(normalized["max_pages"], 7)
        self.assertEqual(normalized["sort"], "newest")

    def test_explicit_platform_values_still_win_over_legacy_search(self):
        config = self._load({
            "search": {"keywords": ["后端"], "cities": ["上海"], "max_pages": 7, "sort": "newest"},
            "platforms": {"boss": {"search": {"max_pages": 2}}},
        })

        boss_search = config["platforms"]["boss"]["search"]
        # The explicitly configured platform field wins; the missing one
        # still inherits the legacy value instead of the built-in default.
        self.assertEqual(boss_search["max_pages"], 2)
        self.assertEqual(boss_search["sort"], "newest")

    def test_empty_legacy_values_keep_platform_defaults(self):
        config = self._load({
            "search": {"keywords": ["后端"], "cities": ["上海"], "max_pages": None, "sort": ""},
        })

        boss_search = config["platforms"]["boss"]["search"]
        self.assertEqual(boss_search["max_pages"], 3)
        self.assertEqual(boss_search["sort"], "default")


if __name__ == "__main__":
    unittest.main()
