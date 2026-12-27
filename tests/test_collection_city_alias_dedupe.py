from unittest import TestCase

from bosshunter.collection.orchestrator import validate_collection_options


def _options(platform, cities):
    return {
        "platform_order": [platform],
        "platforms": {
            platform: {
                "keywords": ["AI"],
                "cities": cities,
                "max_pages": 1,
                "sort": "default",
            }
        },
    }


class CollectionCityAliasDedupeTests(TestCase):
    def test_non_boss_alias_cities_with_same_code_are_searched_once(self):
        # 北京 / 北京市 resolve to the same platform code on every non-BOSS
        # platform; keeping both makes collectors repeat the identical
        # city x keyword search and burn platform quota / rate-limit budget.
        for platform in ("zhilian", "51job", "liepin", "yupao"):
            with self.subTest(platform=platform):
                result = validate_collection_options(_options(platform, ["北京", "北京市"]))
                settings = result["platforms"][platform]
                self.assertEqual(settings["cities"], ["北京"])
                self.assertEqual(list(settings["city_codes"]), ["北京"])

    def test_distinct_cities_are_preserved_in_order(self):
        result = validate_collection_options(_options("zhilian", ["北京市", "上海", "北京"]))
        settings = result["platforms"]["zhilian"]
        self.assertEqual(settings["cities"], ["北京市", "上海"])
        self.assertEqual(set(settings["city_codes"]), {"北京市", "上海"})

    def test_boss_dropped_alias_not_left_in_city_codes(self):
        result = validate_collection_options(_options("boss", ["北京", "北京市"]))
        settings = result["platforms"]["boss"]
        self.assertEqual(settings["cities"], ["北京"])
        self.assertEqual(list(settings["city_codes"]), ["北京"])
