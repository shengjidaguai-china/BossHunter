"""RequestThrottle must survive hand-edited interval config values."""

from unittest import TestCase
from unittest.mock import patch

from bosshunter.throttle import RequestThrottle


class RequestThrottleConfigDefenseTests(TestCase):
    def test_numeric_string_intervals_are_coerced(self):
        # YAML quotes like interval_min: "60" used to crash wait() with
        # TypeError ("60" + 180) deep inside the send task.
        throttle = RequestThrottle(delay_min="0", delay_max="0")
        with patch("bosshunter.throttle.random.random", return_value=1.0):
            self.assertFalse(throttle.wait())

    def test_reversed_intervals_are_ordered_instead_of_crashing(self):
        # delay_min > delay_max made gauss() raise "sigma < 0" on first wait.
        throttle = RequestThrottle(delay_min=5, delay_max=1)
        with patch("bosshunter.throttle.random.random", return_value=1.0), \
                patch("bosshunter.throttle.time.sleep") as sleep:
            self.assertFalse(throttle.wait())
        sleep.assert_not_called()

    def test_negative_intervals_clamp_to_zero(self):
        throttle = RequestThrottle(delay_min=-10, delay_max=-5)
        with patch("bosshunter.throttle.random.random", return_value=1.0), \
                patch("bosshunter.throttle.time.sleep") as sleep:
            self.assertFalse(throttle.wait())
        sleep.assert_not_called()

    def test_normal_intervals_keep_gaussian_behavior(self):
        throttle = RequestThrottle(delay_min=60, delay_max=180)
        throttle.mark()  # a recent request: elapsed≈0 so the delay survives
        with patch("bosshunter.throttle.random.gauss", return_value=90.0), \
                patch("bosshunter.throttle.random.random", return_value=1.0), \
                patch("bosshunter.throttle.time.sleep") as sleep:
            self.assertFalse(throttle.wait())
        sleep.assert_called_once()
        delay = sleep.call_args.args[0]
        self.assertGreater(delay, 0)
        self.assertLessEqual(delay, 90.0)

    def test_non_numeric_interval_still_fails_visibly(self):
        # Garbage that is not a number keeps raising: config errors stay loud
        # instead of silently disabling the throttle.
        with self.assertRaises((TypeError, ValueError)):
            RequestThrottle(delay_min="abc", delay_max=180)
