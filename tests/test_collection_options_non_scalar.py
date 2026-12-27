import unittest

from bosshunter.collection.orchestrator import validate_collection_options


class CollectionOptionsNonScalarTests(unittest.TestCase):
    def test_non_scalar_keywords_and_cities_are_dropped_not_repr(self):
        result = validate_collection_options({
            "platform_order": ["zhilian"],
            "platforms": {"zhilian": {
                "keywords": [{"x": 1}, ["Java"], " Python ", 123, True, None, float("inf")],
                "cities": [{"name": "成都"}, "成都"],
                "max_pages": 3,
            }},
        })
        platform = result["platforms"]["zhilian"]
        self.assertEqual(platform["keywords"], ["Python", "123"])
        self.assertEqual(platform["cities"], ["成都"])

    def test_only_non_scalar_keywords_fail_validation(self):
        with self.assertRaisesRegex(ValueError, "至少需要一个非空关键词"):
            validate_collection_options({
                "platform_order": ["zhilian"],
                "platforms": {"zhilian": {
                    "keywords": [{"x": 1}, ["Java"], True],
                    "cities": ["成都"],
                    "max_pages": 3,
                }},
            })

    def test_non_scalar_city_code_is_dropped_not_repr(self):
        result = validate_collection_options({
            "platform_order": ["boss"],
            "platforms": {"boss": {
                "keywords": ["Java"],
                "cities": ["成都"],
                "city_codes": {"成都": {"code": 1}},
                "max_pages": 3,
            }},
        })
        # 畸形编码降级为空后回退城市目录编码，而不是把 repr 当编码
        self.assertEqual(result["platforms"]["boss"]["city_codes"], {"成都": "101270100"})


if __name__ == "__main__":
    unittest.main()
