import math
import unittest
from unittest.mock import patch


class EvaluateTimeoutSanitizeTests(unittest.TestCase):
    def _evaluate_timeout_kwarg(self, timeout):
        from bosshunter.browser.client import RuntimeClient

        with patch("bosshunter.browser.client.httpx.post") as post:
            post.return_value.status_code = 200
            post.return_value.content = b'{"value": 1}'
            post.return_value.json.return_value = {"value": 1}
            result = RuntimeClient({}).evaluate("target-1", "1", timeout=timeout)
        self.assertEqual(result, 1)
        return post.call_args.kwargs["timeout"]

    def test_malformed_timeouts_fall_back_to_default(self):
        for bad in ("abc", None, math.nan, math.inf, -math.inf, -1, 0, True, False, {}, [], 10**400):
            with self.subTest(timeout=repr(bad)):
                self.assertEqual(self._evaluate_timeout_kwarg(bad), 30.0)

    def test_numeric_string_and_legit_timeouts_preserved(self):
        self.assertEqual(self._evaluate_timeout_kwarg("12"), 12.0)
        self.assertEqual(self._evaluate_timeout_kwarg(5), 5.0)
        self.assertEqual(self._evaluate_timeout_kwarg(2.5), 2.5)

    def test_huge_finite_timeout_capped(self):
        self.assertEqual(self._evaluate_timeout_kwarg(10**9), 600.0)

    def test_wait_for_load_malformed_timeout_does_not_raise(self):
        import bosshunter.browser as browser

        with patch.object(browser, "get_page_info", return_value={"ready": "complete"}):
            for bad in ("abc", None, {}, [], 10**400):
                with self.subTest(timeout=repr(bad)):
                    self.assertTrue(browser.wait_for_load("target-1", timeout=bad))

    def test_wait_for_load_infinite_timeout_is_bounded(self):
        import bosshunter.browser as browser

        # monotonic jumps past the sanitized 10s deadline on the first check,
        # so an infinite timeout must not keep polling.
        with patch.object(browser.time, "monotonic", side_effect=[0.0, 10000.0]), patch.object(
            browser, "get_page_info", return_value={"ready": "loading"}
        ) as info:
            self.assertFalse(browser.wait_for_load("target-1", timeout=math.inf))
            info.assert_not_called()


if __name__ == "__main__":
    unittest.main()
