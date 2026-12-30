import unittest

from bosshunter.scraper.jobs import _legacy_request


def _max_pages(value):
    config = {"search": {"max_pages": value, "cities": ["北京"]}}
    return _legacy_request(config, ["Python"]).max_pages


class ScraperMaxPagesConfigTests(unittest.TestCase):
    def test_nonfinite_max_pages_falls_back_to_default(self):
        for value in (float("inf"), float("-inf"), float("nan")):
            with self.subTest(value=value):
                self.assertEqual(_max_pages(value), 3)

    def test_bool_max_pages_falls_back_to_default(self):
        self.assertEqual(_max_pages(True), 3)

    def test_valid_max_pages_kept_and_clamped(self):
        self.assertEqual(_max_pages(5), 5)
        self.assertEqual(_max_pages("4"), 4)
        self.assertEqual(_max_pages(99), 10)
        self.assertEqual(_max_pages(0), 1)


if __name__ == "__main__":
    unittest.main()
