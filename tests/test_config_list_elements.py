import tempfile
import unittest
from pathlib import Path

from bosshunter.config import load_config


def _load(yaml_text: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(yaml_text, encoding="utf-8")
        return load_config(path)


class ConfigListElementTests(unittest.TestCase):
    def test_non_scalar_elements_dropped_numbers_kept_as_text(self):
        cfg = _load(
            "profile:\n"
            "  target_cities: [123, {name: 成都}, true, null, ' 上海 ', '']\n"
            "search:\n"
            "  keywords: [{text: Java}, Python, [Go], false]\n"
        )
        self.assertEqual(cfg["profile"]["target_cities"], ["123", "上海"])
        self.assertEqual(cfg["search"]["keywords"], ["Python"])

    def test_nested_platform_search_lists_cleaned(self):
        cfg = _load(
            "platforms:\n"
            "  boss:\n"
            "    search:\n"
            "      cities: [{name: 成都}, 成都]\n"
            "      keywords: [null, Java]\n"
        )
        search = cfg["platforms"]["boss"]["search"]
        self.assertEqual(search["cities"], ["成都"])
        self.assertEqual(search["keywords"], ["Java"])

    def test_chrome_ports_elements_validated(self):
        cfg = _load("browser:\n  chrome_ports: ['9222', {p: 1}, 99999, true, 9333.0]\n")
        self.assertEqual(cfg["browser"]["chrome_ports"], [9222, 9333])

    def test_chrome_ports_all_malformed_falls_back_to_default(self):
        cfg = _load("browser:\n  chrome_ports: [{p: 1}, abc, -1]\n")
        self.assertEqual(cfg["browser"]["chrome_ports"], [9222, 9229, 9333])

    def test_valid_lists_unchanged_and_send_windows_still_strict(self):
        cfg = _load(
            "profile:\n"
            "  target_cities: [北京, 上海]\n"
            "  deal_breakers: [外包]\n"
            "throttle:\n"
            "  send_windows: ['9:00-16:00']\n"
        )
        self.assertEqual(cfg["profile"]["target_cities"], ["北京", "上海"])
        self.assertEqual(cfg["profile"]["deal_breakers"], ["外包"])
        self.assertEqual(cfg["throttle"]["send_windows"], ["09:00-16:00"])
        # A malformed window must keep failing strict validation instead of
        # being silently dropped (which would remove a sending restriction).
        with self.assertRaises(ValueError):
            _load("throttle:\n  send_windows: [{start: '09:00'}]\n")


if __name__ == "__main__":
    unittest.main()
