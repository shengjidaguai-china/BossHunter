"""API rate limiters must escalate tiers as requests accumulate."""

import time
from unittest.mock import patch

import pytest

from bosshunter.collection.platforms import job51, zhilian

MODULES = [job51, zhilian]


def _drive(module, limiter, count):
    clock = [1_000_000.0]

    def fake_wait(_stop, seconds):
        clock[0] += seconds
        return False

    with patch.object(module.time, "time", lambda: clock[0]), \
            patch.object(module, "_wait_or_stop", fake_wait), \
            patch.object(module.random, "uniform", lambda a, b: a), \
            patch.object(module.random, "randint", lambda a, b: 10**9):
        for _ in range(count):
            clock[0] += 10.0  # keep gaps/windows satisfied
            assert limiter.wait_before_request(None) is True


@pytest.mark.parametrize("module", MODULES)
def test_medium_start_escalates_to_heavy_after_130(module):
    limiter = module._ApiRateLimiter(total_requests=module.API_ADAPTIVE_MEDIUM)
    assert limiter.per_min_limit == 20
    _drive(module, limiter, 131)
    assert limiter.per_min_limit == 12
    assert limiter.gap_range == (5.0, 8.0)


@pytest.mark.parametrize("module", MODULES)
def test_small_run_does_not_speed_up(module):
    limiter = module._ApiRateLimiter(total_requests=module.API_ADAPTIVE_MEDIUM)
    _drive(module, limiter, 130)
    assert limiter.per_min_limit == 20
    assert limiter.gap_range == (3.0, 5.0)


def test_job51_slow_down_survives_escalation():
    limiter = job51._ApiRateLimiter(total_requests=job51.API_ADAPTIVE_MEDIUM)
    limiter.slow_down()
    assert limiter.per_min_limit == 10
    assert limiter.gap_range == (6.0, 10.0)
    _drive(job51, limiter, 131)
    # Heavy tier (12/min, 5-8s) with the slow_down factor still applied.
    assert limiter.per_min_limit == 6
    assert limiter.gap_range == (10.0, 16.0)
