"""Offline regression tests for the random day-off decision."""

from datetime import date, timedelta

from bosshunter.throttle import _daily_day_off_uniform, should_take_day_off


def test_day_off_decision_is_stable_within_a_day():
    # A day off is a property of the day, not of each invocation: retrying
    # the sender (or collecting on another platform) on the same day must
    # not re-roll until the rest day disappears.
    decisions = {should_take_day_off(0.5) for _ in range(50)}
    assert len(decisions) == 1


def test_day_off_probability_extremes_are_unchanged():
    assert should_take_day_off(0) is False
    assert should_take_day_off(0.0) is False
    assert should_take_day_off(1) is True
    assert should_take_day_off(1.0) is True


def test_daily_uniform_varies_by_day_and_stays_in_range():
    start = date(2026, 1, 1)
    values = [_daily_day_off_uniform(start + timedelta(days=offset)) for offset in range(365)]
    assert all(0.0 <= value < 1.0 for value in values)
    # Different days get effectively independent draws, so a 5% probability
    # still rests roughly 5% of days rather than never/always.
    assert len(set(values)) > 300
    rest_days = sum(value < 0.05 for value in values)
    assert 3 <= rest_days <= 45
