import tempfile
import unittest
from pathlib import Path

from bosshunter.config import load_config


def _load(yaml_text: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(yaml_text, encoding="utf-8")
        return load_config(path)


class PlatformEnabledConfigTests(unittest.TestCase):
    def test_quoted_false_does_not_enable_platforms(self):
        cfg = _load(
            """
platforms:
  boss:
    enabled: "false"
  zhilian:
    enabled: "off"
  51job:
    enabled: " No "
  yupao:
    enabled: "0"
"""
        )
        for name in ("boss", "zhilian", "51job", "yupao"):
            with self.subTest(platform=name):
                self.assertIs(cfg["platforms"][name]["enabled"], False)

    def test_quoted_true_and_numbers_enable_platforms(self):
        cfg = _load(
            """
platforms:
  zhilian:
    enabled: "true"
  51job:
    enabled: "ON"
  yupao:
    enabled: 1
  liepin:
    enabled: 0
"""
        )
        self.assertIs(cfg["platforms"]["zhilian"]["enabled"], True)
        self.assertIs(cfg["platforms"]["51job"]["enabled"], True)
        self.assertIs(cfg["platforms"]["yupao"]["enabled"], True)
        self.assertIs(cfg["platforms"]["liepin"]["enabled"], False)

    def test_malformed_values_fall_back_to_platform_defaults(self):
        cfg = _load(
            """
platforms:
  boss:
    enabled: "maybe"
  zhilian:
    enabled: [true]
  51job:
    enabled: null
  yupao:
    enabled: 2
  unknown_platform:
    enabled: "junk"
"""
        )
        self.assertIs(cfg["platforms"]["boss"]["enabled"], True)
        self.assertIs(cfg["platforms"]["zhilian"]["enabled"], False)
        self.assertIs(cfg["platforms"]["51job"]["enabled"], False)
        self.assertIs(cfg["platforms"]["yupao"]["enabled"], False)
        self.assertIs(cfg["platforms"]["unknown_platform"]["enabled"], False)

    def test_real_booleans_and_defaults_unchanged(self):
        cfg = _load(
            """
platforms:
  boss:
    enabled: false
  zhilian:
    enabled: true
"""
        )
        self.assertIs(cfg["platforms"]["boss"]["enabled"], False)
        self.assertIs(cfg["platforms"]["zhilian"]["enabled"], True)
        self.assertIs(cfg["platforms"]["51job"]["enabled"], False)


if __name__ == "__main__":
    unittest.main()
