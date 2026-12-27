import unittest

from bosshunter.ai.credentials import _coerce_timeout


class CoerceTimeoutTests(unittest.TestCase):
    def test_huge_integer_timeout_falls_back_to_default(self):
        # A huge YAML integer literal parses to an int too large for float();
        # float() raises OverflowError, which used to escape _coerce_timeout
        # and crash every AI call path (anthropic/openai-compatible/local).
        for value in (10**400, -(10**400)):
            with self.subTest(sign=1 if value > 0 else -1):
                self.assertEqual(_coerce_timeout(value), 60.0)
                self.assertEqual(_coerce_timeout(value, default=180.0), 180.0)

    def test_coerce_timeout_keeps_clamping_and_fallbacks(self):
        self.assertEqual(_coerce_timeout(120), 120.0)
        self.assertEqual(_coerce_timeout("120"), 120.0)
        self.assertEqual(_coerce_timeout(99999), 600.0)
        self.assertEqual(_coerce_timeout(1), 5.0)
        self.assertEqual(_coerce_timeout(float("inf")), 600.0)
        self.assertEqual(_coerce_timeout(float("-inf")), 5.0)
        self.assertEqual(_coerce_timeout("bad"), 60.0)
        self.assertEqual(_coerce_timeout(None), 60.0)


if __name__ == "__main__":
    unittest.main()
