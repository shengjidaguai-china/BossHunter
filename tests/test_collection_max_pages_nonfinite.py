import math
from unittest import TestCase

from bosshunter.collection.orchestrator import validate_collection_options


def _options(max_pages):
    return {
        "platform_order": ["boss"],
        "platforms": {"boss": {"keywords": ["AI"], "cities": ["杭州"], "max_pages": max_pages}},
    }


class CollectionMaxPagesNonFiniteTests(TestCase):
    def test_non_finite_and_bool_max_pages_raise_readable_value_error(self):
        # YAML `.inf` in config or JSON Infinity in raw options decode to
        # float infinity; int(inf) raises OverflowError, which must surface
        # as the same readable validation error as other malformed values
        # instead of escaping as an uncaught crash / HTTP 500.
        for value in (math.inf, -math.inf, math.nan, True, False):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "最大页数必须是整数"):
                    validate_collection_options(_options(value))

    def test_valid_max_pages_unchanged(self):
        for value, expected in ((1, 1), (3, 3), (10, 10), ("3", 3)):
            with self.subTest(value=value):
                result = validate_collection_options(_options(value))
                self.assertEqual(result["platforms"]["boss"]["max_pages"], expected)
