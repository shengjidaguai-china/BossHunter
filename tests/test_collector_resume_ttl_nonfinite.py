"""resume_ttl_hours 写成 .inf 时三平台采集器回退默认 24h，不再 OverflowError。"""

import math
from unittest import TestCase

from bosshunter.collection.platforms.job51 import Job51Collector
from bosshunter.collection.platforms.liepin import LiepinCollector
from bosshunter.collection.platforms.zhilian import ZhilianCollector

COLLECTORS = [
    (Job51Collector, "51job"),
    (LiepinCollector, "liepin"),
    (ZhilianCollector, "zhilian"),
]


def _ttl(cls, platform, raw):
    collector = cls.__new__(cls)
    collector.config = {"platforms": {platform: {"search": {"resume_ttl_hours": raw}}}}
    return collector._resume_ttl_hours()


class ResumeTtlNonfiniteTests(TestCase):
    def test_infinite_ttl_falls_back_to_default(self):
        for cls, platform in COLLECTORS:
            for raw in (math.inf, -math.inf):
                with self.subTest(collector=cls.__name__, raw=raw):
                    self.assertEqual(_ttl(cls, platform, raw), 24)

    def test_other_malformed_and_valid_ttl_unchanged(self):
        for cls, platform in COLLECTORS:
            with self.subTest(collector=cls.__name__):
                self.assertEqual(_ttl(cls, platform, math.nan), 24)
                self.assertEqual(_ttl(cls, platform, "abc"), 24)
                self.assertEqual(_ttl(cls, platform, 48), 48)
                self.assertEqual(_ttl(cls, platform, 10000), 720)
