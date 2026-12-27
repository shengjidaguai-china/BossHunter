"""Fallback Liepin city codes must match the verified snapshot codes.

When the bundled snapshot is missing/corrupt, ``load_liepin_city_snapshot``
falls back to ``CITY_SNAPSHOT_FALLBACK``. Those codes feed the ``dqs``
search parameter, so a stale/wrong fallback code silently searches a
different city (or province) instead of failing closed.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bosshunter.collection.platforms import liepin
from bosshunter.collection.platforms.liepin import get_liepin_city_code

# Authoritative codes from src/bosshunter/data/liepin_cities.json
# (dqCode extracted from Liepin city pages; municipalities are 3-digit,
# other cities are 6-digit province+city codes).
EXPECTED = {
    "北京": "010",
    "上海": "020",
    "广州": "050020",
    "深圳": "050090",
    "杭州": "070020",
    "成都": "280020",
    "南京": "060020",
    "苏州": "060080",
    "武汉": "170020",
    "天津": "030",
    "西安": "270020",
    "重庆": "040",
    "长沙": "180020",
    "郑州": "150020",
    "青岛": "250070",
    "厦门": "090040",
    "合肥": "080020",
    "大连": "210040",
}


class LiepinFallbackCityCodesTest(unittest.TestCase):
    def _with_missing_snapshot(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        missing = Path(tmp.name) / "liepin_cities.json"
        patcher = mock.patch.object(liepin, "CITY_SNAPSHOT_PATH", missing)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_fallback_codes_match_verified_snapshot(self):
        self._with_missing_snapshot()
        for city, code in EXPECTED.items():
            with self.subTest(city=city):
                self.assertEqual(get_liepin_city_code(city), code)

    def test_fallback_unknown_city_still_fail_closed(self):
        self._with_missing_snapshot()
        self.assertIsNone(get_liepin_city_code("未知城市"))


if __name__ == "__main__":
    unittest.main()
