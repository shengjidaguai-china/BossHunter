import tempfile
import unittest
from pathlib import Path

from bosshunter.config import load_config
from bosshunter.employment import internship_only


def _load(yaml_text: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(yaml_text, encoding="utf-8")
        return load_config(path)


class ConfigSearchFiltersTests(unittest.TestCase):
    def test_non_scalar_entries_dropped_and_guard_agrees(self):
        cfg = _load(
            """
search:
  filters:
    job_type: ["实习", {bad: 1}]
    experience: [{label: 应届生}, "应届生", true, null]
    industry: [123, {code: 456}, true, null, [789]]
platforms:
  boss:
    search:
      filters:
        job_type: ["实习", {bad: 1}]
"""
        )
        self.assertEqual(cfg["search"]["filters"]["job_type"], ["实习"])
        self.assertEqual(cfg["search"]["filters"]["experience"], ["应届生"])
        self.assertEqual(cfg["search"]["filters"]["industry"], ["123"])
        # Raw-config consumers must see the same internship-only search
        # the collector's whitelist normalization produces.
        self.assertTrue(internship_only(cfg))

    def test_scalar_and_malformed_mappings(self):
        cfg = _load(
            """
search:
  filters:
    job_type: "全职,兼职"
    industry: 123
    degree: {label: 本科}
    scale: true
platforms:
  boss:
    search:
      filters: "not-a-mapping"
  zhilian:
    search:
      filters:
        job_type: [["实习"], "实习"]
"""
        )
        self.assertEqual(cfg["search"]["filters"]["job_type"], ["全职", "兼职"])
        self.assertEqual(cfg["search"]["filters"]["industry"], ["123"])
        self.assertNotIn("degree", cfg["search"]["filters"])
        self.assertNotIn("scale", cfg["search"]["filters"])
        # A malformed platform mapping falls back to empty, which still
        # overrides the legacy search filters for the internship guard.
        self.assertEqual(cfg["platforms"]["boss"]["search"]["filters"], {})
        self.assertFalse(internship_only(cfg))
        self.assertEqual(
            cfg["platforms"]["zhilian"]["search"]["filters"], {"job_type": ["实习"]}
        )

    def test_valid_filters_and_defaults_unchanged(self):
        cfg = _load(
            """
platforms:
  boss:
    search:
      filters:
        job_type: ["全职"]
        industry: ["100020"]
"""
        )
        self.assertEqual(
            cfg["platforms"]["boss"]["search"]["filters"],
            {"job_type": ["全职"], "industry": ["100020"]},
        )
        self.assertEqual(cfg["search"]["filters"], {})
        self.assertFalse(internship_only(cfg))


if __name__ == "__main__":
    unittest.main()
