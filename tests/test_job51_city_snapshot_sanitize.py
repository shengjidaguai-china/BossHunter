import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bosshunter.collection.platforms import job51
from bosshunter.collection.platforms.job51 import (
    get_51job_city_code,
    load_51job_city_snapshot,
)


class Job51CitySnapshotSanitizeTests(TestCase):
    def _snapshot_with(self, cities):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "51job_cities.json"
        path.write_text(
            json.dumps({"cities": cities}, ensure_ascii=False), encoding="utf-8"
        )
        patcher = patch.object(job51, "CITY_SNAPSHOT_PATH", path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_non_mapping_elements_skipped_not_crash(self):
        self._snapshot_with(
            ["北京", 123, None, ["上海"], {"name": "上海", "code": "020000"}]
        )
        self.assertEqual(get_51job_city_code("上海"), "020000")
        self.assertIsNone(get_51job_city_code("北京"))
        self.assertEqual(
            load_51job_city_snapshot()["cities"],
            [{"name": "上海", "code": "020000"}],
        )

    def test_non_scalar_name_or_code_dropped(self):
        self._snapshot_with(
            [
                {"name": ["北京"], "code": "010000"},
                {"name": "上海", "code": ["020000"]},
                {"name": "广州", "code": {"code": "030200"}},
                {"name": "深圳", "code": True},
                {"name": "成都", "code": None},
                {"name": "杭州", "code": "070200"},
            ]
        )
        self.assertIsNone(get_51job_city_code("北京"))
        self.assertIsNone(get_51job_city_code("上海"))
        self.assertIsNone(get_51job_city_code("广州"))
        self.assertIsNone(get_51job_city_code("深圳"))
        self.assertIsNone(get_51job_city_code("成都"))
        self.assertEqual(get_51job_city_code("杭州"), "070200")

    def test_integer_code_kept_as_text_and_whitespace_trimmed(self):
        self._snapshot_with(
            [
                {"name": " 北京市 ", "code": 10000},
                {"name": "上海", "code": " 020000 "},
            ]
        )
        self.assertEqual(get_51job_city_code("北京"), "10000")
        self.assertEqual(get_51job_city_code("上海市"), "020000")

    def test_all_malformed_falls_back_to_builtin_snapshot(self):
        self._snapshot_with(["北京", {"name": ["上海"], "code": ["020000"]}])
        self.assertEqual(get_51job_city_code("北京"), "010000")
        self.assertEqual(get_51job_city_code("上海"), "020000")

    def test_valid_snapshot_unchanged(self):
        cities = [
            {"name": "北京", "code": "010000"},
            {"name": "广州", "code": "030200"},
        ]
        self._snapshot_with(cities)
        self.assertEqual(load_51job_city_snapshot()["cities"], cities)
        self.assertEqual(get_51job_city_code("广州市"), "030200")
        self.assertIsNone(get_51job_city_code(""))
        self.assertIsNone(get_51job_city_code("不存在的城市"))
