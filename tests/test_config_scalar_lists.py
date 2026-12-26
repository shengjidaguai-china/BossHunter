import tempfile
import unittest
from pathlib import Path

from bosshunter.config import load_config


def _load(yaml_text: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(yaml_text, encoding="utf-8")
        return load_config(path)


class ScalarListSettingsTests(unittest.TestCase):
    def test_scalar_string_list_fields_become_single_entry(self):
        cfg = _load(
            "profile:\n"
            "  target_cities: 北京\n"
            "collection:\n"
            "  default_order: zhilian\n"
            "search:\n"
            "  keywords: Python\n"
            "platforms:\n"
            "  boss:\n"
            "    search:\n"
            "      cities: 上海\n"
        )
        self.assertEqual(cfg["profile"]["target_cities"], ["北京"])
        self.assertEqual(cfg["collection"]["default_order"], ["zhilian"])
        self.assertEqual(cfg["search"]["keywords"], ["Python"])
        self.assertEqual(cfg["platforms"]["boss"]["search"]["cities"], ["上海"])

    def test_scalar_chrome_ports_and_send_window(self):
        cfg = _load(
            "browser:\n"
            "  chrome_ports: '9222'\n"
            "throttle:\n"
            "  send_windows: '9:00-16:00'\n"
        )
        self.assertEqual(cfg["browser"]["chrome_ports"], ["9222"])
        self.assertEqual(
            ",".join(str(port) for port in cfg["browser"]["chrome_ports"]), "9222"
        )
        # Wrapped before legacy window normalization and validation.
        self.assertEqual(cfg["throttle"]["send_windows"], ["09:00-16:00"])

        cfg = _load("browser:\n  chrome_ports: 9222\n")
        self.assertEqual(cfg["browser"]["chrome_ports"], [9222])

    def test_malformed_list_fields_fall_back_to_defaults(self):
        cfg = _load(
            "profile:\n"
            "  target_cities:\n"
            "collection:\n"
            "  default_order: {boss: true}\n"
            "browser:\n"
            "  chrome_ports: true\n"
        )
        self.assertEqual(cfg["profile"]["target_cities"], ["北京"])
        self.assertEqual(cfg["collection"]["default_order"], ["boss"])
        self.assertEqual(cfg["browser"]["chrome_ports"], [9222, 9229, 9333])

    def test_valid_lists_are_kept(self):
        cfg = _load(
            "profile:\n"
            "  target_cities: [杭州, 南京]\n"
            "browser:\n"
            "  chrome_ports: [9222, 9333]\n"
        )
        self.assertEqual(cfg["profile"]["target_cities"], ["杭州", "南京"])
        self.assertEqual(cfg["browser"]["chrome_ports"], [9222, 9333])


if __name__ == "__main__":
    unittest.main()
