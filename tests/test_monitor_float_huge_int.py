"""Huge-integer interval config values must fall back to defaults.

YAML parses a 400-digit integer literal as ``int``; ``float()`` on it raises
``OverflowError`` (not ``ValueError``), which the three interval conversions
in ``executor/monitor.py`` did not catch.
"""

from bosshunter.executor.monitor import (
    _positive_interval_seconds,
    get_boss_operation_interval_multiplier,
    get_effective_monitor_interval_minutes,
)

HUGE = 10**400


def test_multiplier_huge_int_falls_back_to_default():
    config = {"collection": {"collection_delay_multiplier": HUGE}}
    assert get_boss_operation_interval_multiplier(config) == 1.5
    config = {"collection": {"collection_delay_multiplier": -HUGE}}
    assert get_boss_operation_interval_multiplier(config) == 1.5


def test_positive_interval_seconds_huge_int_falls_back_to_default():
    assert _positive_interval_seconds(HUGE, 7.0) == 7.0
    assert _positive_interval_seconds(-HUGE, 7.0) == 7.0


def test_monitor_interval_huge_int_falls_back_to_default():
    # Default interval 30 minutes times the default multiplier 1.5.
    config = {"monitor": {"interval": HUGE}}
    assert get_effective_monitor_interval_minutes(config) == 45.0
    assert get_effective_monitor_interval_minutes({}, HUGE) == 45.0


def test_legitimate_values_unchanged():
    config = {"collection": {"collection_delay_multiplier": 2.0}}
    assert get_boss_operation_interval_multiplier(config) == 2.0
    assert _positive_interval_seconds(3.5, 7.0) == 3.5
    config = {"monitor": {"interval": 10}}
    assert get_effective_monitor_interval_minutes(config) == 15.0
