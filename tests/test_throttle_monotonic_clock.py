"""RequestThrottle must measure intervals on a monotonic clock.

Wall-clock adjustments (NTP sync, manual change, VM resume) must neither
stretch a send interval by the size of the jump nor erase it entirely.
"""

import unittest
from unittest.mock import patch


class RequestThrottleClockTests(unittest.TestCase):
    def _throttle(self):
        from bosshunter.throttle import RequestThrottle

        return RequestThrottle(delay_min=60, delay_max=60)

    def test_wall_clock_rollback_does_not_stretch_interval(self):
        throttle = self._throttle()
        with patch("bosshunter.throttle.time.time", return_value=10_000.0) as wall, \
             patch("bosshunter.throttle.time.monotonic", return_value=500.0), \
             patch("bosshunter.throttle.random.gauss", return_value=60.0), \
             patch("bosshunter.throttle.random.random", return_value=1.0), \
             patch("bosshunter.throttle.time.sleep") as sleep:
            throttle.mark()
            wall.return_value = 10_000.0 - 3600.0  # clock set back one hour
            stopped = throttle.wait()

        self.assertFalse(stopped)
        sleep.assert_called_once_with(60.0)

    def test_wall_clock_forward_jump_does_not_erase_interval(self):
        throttle = self._throttle()
        with patch("bosshunter.throttle.time.time", return_value=10_000.0) as wall, \
             patch("bosshunter.throttle.time.monotonic", return_value=500.0), \
             patch("bosshunter.throttle.random.gauss", return_value=60.0), \
             patch("bosshunter.throttle.random.random", return_value=1.0), \
             patch("bosshunter.throttle.time.sleep") as sleep:
            throttle.mark()
            wall.return_value = 10_000.0 + 86_400.0  # clock jumps a day ahead
            stopped = throttle.wait()

        self.assertFalse(stopped)
        sleep.assert_called_once_with(60.0)

    def test_burst_penalty_survives_wall_clock_forward_jump(self):
        from bosshunter.throttle import RequestThrottle

        throttle = RequestThrottle(delay_min=0, delay_max=0)
        with patch("bosshunter.throttle.time.time", return_value=10_000.0) as wall, \
             patch("bosshunter.throttle.time.monotonic", return_value=500.0), \
             patch("bosshunter.throttle.random.gauss", return_value=0.0), \
             patch("bosshunter.throttle.random.random", return_value=1.0), \
             patch("bosshunter.throttle.random.uniform", return_value=2.0), \
             patch("bosshunter.throttle.time.sleep") as sleep:
            for _ in range(3):
                throttle.mark()
            wall.return_value = 10_000.0 + 86_400.0
            throttle.wait()

        sleep.assert_called_once_with(2.0)

    def test_first_wait_without_mark_does_not_sleep_full_interval(self):
        # Sender waits before the first greeting too; with no recorded
        # request there is no interval to enforce, even shortly after boot
        # when the monotonic clock is still small.
        throttle = self._throttle()
        with patch("bosshunter.throttle.time.monotonic", return_value=10.0), \
             patch("bosshunter.throttle.random.gauss", return_value=60.0), \
             patch("bosshunter.throttle.random.random", return_value=1.0), \
             patch("bosshunter.throttle.time.sleep") as sleep:
            self.assertFalse(throttle.has_marked_request)
            stopped = throttle.wait()

        self.assertFalse(stopped)
        sleep.assert_not_called()

    def test_mark_at_monotonic_zero_still_counts(self):
        throttle = self._throttle()
        with patch("bosshunter.throttle.time.monotonic", return_value=0.0), \
             patch("bosshunter.throttle.random.gauss", return_value=60.0), \
             patch("bosshunter.throttle.random.random", return_value=1.0), \
             patch("bosshunter.throttle.time.sleep") as sleep:
            throttle.mark()
            self.assertTrue(throttle.has_marked_request)
            throttle.wait()

        sleep.assert_called_once_with(60.0)


if __name__ == "__main__":
    unittest.main()
