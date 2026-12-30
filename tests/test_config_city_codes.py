"""city_codes mapping values must be scalar city codes after load_config."""

import tempfile
import unittest
from pathlib import Path

from bosshunter.config import load_config
from bosshunter.scraper.jobs import _legacy_request, _resolve_city_code


def _load(yaml_text: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(yaml_text, encoding="utf-8")
        return load_config(path)


class ConfigCityCodesTest(unittest.TestCase):
    def test_non_scalar_values_are_dropped_not_stringified(self):
        config = _load(
            """
search:
  cities: [成都, 杭州, 上海, 北京, 深圳]
  city_codes:
    成都: {code: 101270100}
    杭州: [101210100]
    上海: true
    北京: null
    深圳: 101280600
"""
        )
        self.assertEqual(config["search"]["city_codes"], {"深圳": "101280600"})
        # Dropped entries fall back to the catalog code instead of a repr.
        self.assertEqual(_resolve_city_code("成都", config), "101270100")
        self.assertEqual(
            _legacy_request(config, ["AI"]).city_codes, {"深圳": "101280600"}
        )

    def test_keys_and_numeric_codes_are_normalized(self):
        config = _load(
            """
search:
  city_codes:
    " 成都 ": " 101270100 "
    123: "101000000"
    true: "101010100"
    广州: 101280100.0
    武汉: .inf
    南京: 1.5
    "": "101190100"
    西安: ""
"""
        )
        self.assertEqual(
            config["search"]["city_codes"],
            {"成都": "101270100", "123": "101000000", "广州": "101280100"},
        )

    def test_whole_non_mapping_falls_back_to_default(self):
        config = _load(
            """
search:
  city_codes: "101270100"
platforms:
  boss:
    search:
      city_codes: [成都]
  51job:
    search:
      city_codes: hello
"""
        )
        self.assertEqual(config["search"]["city_codes"], {})
        self.assertEqual(config["platforms"]["boss"]["search"]["city_codes"], {})
        self.assertEqual(
            config["platforms"]["51job"]["search"]["city_codes"], {"上海": "020000"}
        )

    def test_nested_platform_values_and_valid_codes_preserved(self):
        config = _load(
            """
platforms:
  zhilian:
    search:
      city_codes:
        北京: {code: 530}
        上海: "538"
  51job:
    search:
      city_codes:
        上海: "020000"
        北京: 10000
search:
  city_codes:
    北京: custom-code
"""
        )
        self.assertEqual(
            config["platforms"]["zhilian"]["search"]["city_codes"], {"上海": "538"}
        )
        # Leading zeros in quoted codes and custom string codes stay intact;
        # an unquoted integer code is kept as its decimal text.
        self.assertEqual(
            config["platforms"]["51job"]["search"]["city_codes"],
            {"上海": "020000", "北京": "10000"},
        )
        self.assertEqual(config["search"]["city_codes"], {"北京": "custom-code"})


if __name__ == "__main__":
    unittest.main()
