"""Malformed Liepin payload / city snapshot JSON must degrade, not crash."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bosshunter.collection.platforms import liepin
from bosshunter.collection.platforms.liepin import (
    _payload,
    get_liepin_city_code,
    load_liepin_city_snapshot,
)

DEEP_JSON = "[" * 10000 + "]" * 10000


class PayloadMalformedTest(unittest.TestCase):
    def test_deep_nested_payload_degrades_to_empty(self):
        self.assertEqual(_payload(DEEP_JSON), {})
        self.assertEqual(_payload('{"a":' * 10000 + "1" + "}" * 10000), {})

    def test_normal_payload_unchanged(self):
        self.assertEqual(_payload('{"status": "ready"}'), {"status": "ready"})
        self.assertEqual(_payload("not json"), {})


class CitySnapshotMalformedTest(unittest.TestCase):
    def _with_snapshot(self, content: str):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "liepin_cities.json"
        path.write_text(content, encoding="utf-8")
        patcher = mock.patch.object(liepin, "CITY_SNAPSHOT_PATH", path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_deep_nested_snapshot_falls_back_to_bundled(self):
        self._with_snapshot(DEEP_JSON)
        self.assertEqual(get_liepin_city_code("北京"), "010")

    def test_non_mapping_elements_skipped(self):
        self._with_snapshot(json.dumps({"cities": ["北京", {"name": "上海", "code": "020"}]}))
        self.assertEqual(get_liepin_city_code("上海"), "020")
        self.assertIsNone(get_liepin_city_code("北京"))

    def test_non_scalar_name_or_code_dropped(self):
        self._with_snapshot(json.dumps({"cities": [
            {"name": {"x": 1}, "code": "010"},
            {"name": "上海", "code": ["020"]},
            {"name": "广州", "code": True},
            {"name": "深圳", "code": 60},
        ]}))
        self.assertIsNone(get_liepin_city_code("上海"))
        self.assertIsNone(get_liepin_city_code("广州"))
        # Integer codes are normalized to text instead of leaking through.
        self.assertEqual(get_liepin_city_code("深圳"), "60")
        for item in load_liepin_city_snapshot()["cities"]:
            self.assertIsInstance(item["name"], str)
            self.assertIsInstance(item["code"], str)

    def test_all_malformed_entries_fall_back_to_bundled(self):
        self._with_snapshot(json.dumps({"cities": ["北京", {"name": None, "code": None}]}))
        self.assertEqual(get_liepin_city_code("北京"), "010")


if __name__ == "__main__":
    unittest.main()
