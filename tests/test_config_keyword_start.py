import tempfile
import unittest
from pathlib import Path

from bosshunter.collection.orchestrator import normalize_collection_options
from bosshunter.config import load_config


def _load(text: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(text, encoding="utf-8")
        return load_config(path)


class ConfigKeywordStartTests(unittest.TestCase):
    def test_malformed_entries_dropped_and_numeric_forms_kept(self) -> None:
        cfg = _load(
            """
platforms:
  boss:
    search:
      keywords: [Java, Python, Go]
      cities: [成都]
      keyword_start: {成都: "1", 上海: 2.0, 北京: true, 杭州: -1, 深圳: {x: 1}, 广州: null, 南京: 1.5}
"""
        )
        self.assertEqual(
            cfg["platforms"]["boss"]["search"]["keyword_start"],
            {"成都": 1, "上海": 2},
        )
        # The cleaned config no longer aborts collection option building.
        options = normalize_collection_options(cfg)
        self.assertEqual(options["platforms"]["boss"]["keyword_start"], {"成都": 1, "上海": 2})

    def test_out_of_range_cursor_dropped_after_keywords_shrink(self) -> None:
        cfg = _load(
            """
platforms:
  boss:
    search:
      keywords: [Java, Python]
      cities: [成都]
      keyword_start: {成都: 5, 上海: 1}
"""
        )
        self.assertEqual(cfg["platforms"]["boss"]["search"]["keyword_start"], {"上海": 1})
        options = normalize_collection_options(cfg)
        self.assertEqual(options["platforms"]["boss"]["keyword_start"], {"上海": 1})

    def test_non_mapping_cursor_becomes_empty_and_legacy_search_cleaned(self) -> None:
        cfg = _load(
            """
search:
  keywords: [Java]
  keyword_start: [1]
platforms:
  boss:
    search:
      keywords: [Java]
      cities: [成都]
      keyword_start: "1"
"""
        )
        self.assertEqual(cfg["search"]["keyword_start"], {})
        self.assertEqual(cfg["platforms"]["boss"]["search"]["keyword_start"], {})

    def test_valid_cursor_and_absent_key_unchanged(self) -> None:
        cfg = _load(
            """
platforms:
  boss:
    search:
      keywords: [Java, Python]
      cities: [成都]
      keyword_start: {成都: 1}
"""
        )
        self.assertEqual(cfg["platforms"]["boss"]["search"]["keyword_start"], {"成都": 1})
        # No keyword_start is injected where the user never wrote one.
        self.assertNotIn("keyword_start", cfg["search"])
        self.assertNotIn("keyword_start", cfg["platforms"]["zhilian"]["search"])


if __name__ == "__main__":
    unittest.main()
