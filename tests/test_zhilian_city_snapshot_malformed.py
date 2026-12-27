"""Malformed Zhilian city snapshot values must degrade, not leak or crash."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bosshunter.collection.platforms import zhilian
from bosshunter.collection.platforms.zhilian import (
    get_zhilian_city_code,
    load_zhilian_city_snapshot,
)

DEEP_JSON = "[" * 10000 + "]" * 10000


class ZhilianCitySnapshotMalformedTest(unittest.TestCase):
    def _with_snapshot(self, content: str | bytes):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "zhilian_cities.json"
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        patcher = mock.patch.object(zhilian, "CITY_SNAPSHOT_PATH", path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_non_scalar_code_dropped_and_valid_entry_not_shadowed(self):
        self._with_snapshot(json.dumps({"cities": [
            {"name": "北京", "code": {"code": 530}},
            {"name": "北京", "code": "530"},
            {"name": "上海", "code": ["538"]},
            {"name": "广州", "code": True},
            {"name": "深圳", "code": 765.0},
            {"name": "杭州", "code": 653},
            {"name": {"x": 1}, "code": "801"},
            "成都",
            None,
        ]}))
        # The malformed first 北京 entry must not shadow the valid one with
        # a dict repr that would be interpolated into the search/API URL.
        self.assertEqual(get_zhilian_city_code("北京"), "530")
        self.assertIsNone(get_zhilian_city_code("上海"))
        self.assertIsNone(get_zhilian_city_code("广州"))
        self.assertIsNone(get_zhilian_city_code("深圳"))
        # Integer codes are normalized to text.
        self.assertEqual(get_zhilian_city_code("杭州"), "653")
        for item in load_zhilian_city_snapshot()["cities"]:
            self.assertIsInstance(item["name"], str)
            self.assertIsInstance(item["code"], str)
            self.assertTrue(item["code"].isascii() and item["code"].isdigit())

    def test_non_digit_code_string_dropped(self):
        self._with_snapshot(json.dumps({"cities": [
            {"name": "北京", "code": "530&count=100"},
            {"name": "上海", "code": "538';evil()//"},
            {"name": "广州", "code": " 763 "},
            {"name": "普洱", "code": "10163"},
        ]}))
        self.assertIsNone(get_zhilian_city_code("北京"))
        self.assertIsNone(get_zhilian_city_code("上海"))
        self.assertEqual(get_zhilian_city_code("广州"), "763")
        # Bundled snapshot contains a 5-digit code; it must keep working.
        self.assertEqual(get_zhilian_city_code("普洱"), "10163")

    def test_deep_nested_snapshot_degrades_to_empty(self):
        self._with_snapshot(DEEP_JSON)
        self.assertEqual(load_zhilian_city_snapshot()["cities"], [])
        self.assertIsNone(get_zhilian_city_code("北京"))

    def test_invalid_utf8_snapshot_degrades_to_empty(self):
        self._with_snapshot(b'{"cities": [{"name": "\xff", "code": "530"}]}')
        self.assertEqual(load_zhilian_city_snapshot()["cities"], [])
        self.assertIsNone(get_zhilian_city_code("北京"))

    def test_non_scalar_metadata_degrades_to_defaults(self):
        self._with_snapshot(json.dumps({
            "source": {"x": 1},
            "fetched_at": ["2026-09-01"],
            "note": ["note"],
            "cities": [{"name": "北京", "code": "530"}],
        }))
        snapshot = load_zhilian_city_snapshot()
        self.assertEqual(snapshot["source"], "manual_authorized_snapshot_required")
        self.assertIsNone(snapshot["fetched_at"])
        self.assertEqual(snapshot["note"], "智联城市编码需要人工核验")
        self.assertEqual(get_zhilian_city_code("北京市"), "530")


if __name__ == "__main__":
    unittest.main()
