import unittest

from bosshunter.scraper.jobs import _legacy_request


class LegacyRequestDuplicateTests(unittest.TestCase):
    def test_duplicate_keywords_and_cities_are_searched_once(self):
        # Copy-pasted config entries (including whitespace variants) must not
        # build identical city+keyword combos: each repeat re-reads the same
        # search pages and burns the daily search-page guardrail quota.
        request = _legacy_request(
            {"search": {"cities": ["北京", " 北京 ", "上海", "北京"]}},
            ["AI", " AI ", "Python", "AI"],
        )
        self.assertEqual(request.keywords, ["AI", "Python"])
        self.assertEqual(request.cities, ["北京", "上海"])

    def test_distinct_entries_keep_order(self):
        request = _legacy_request(
            {"search": {"cities": ["上海", "北京"]}},
            ["Python", "AI", "Go"],
        )
        self.assertEqual(request.keywords, ["Python", "AI", "Go"])
        self.assertEqual(request.cities, ["上海", "北京"])


if __name__ == "__main__":
    unittest.main()
