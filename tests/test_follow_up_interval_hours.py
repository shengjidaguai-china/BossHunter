"""Malformed follow_up.interval_hours must not crash or follow up instantly."""

from datetime import datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from bosshunter.executor import monitor


def _run_check(interval_hours, job_age_hours):
    config = {
        "follow_up": {
            "enabled": True,
            "skip_weekends": False,
            "interval_hours": interval_hours,
        }
    }
    updated = (datetime.now() - timedelta(hours=job_age_hours)).strftime("%Y-%m-%d %H:%M:%S")
    job = {"id": "job-1", "company": "示例公司", "title": "工程师", "updated_at": updated}
    with (
        patch.object(monitor, "get_db", return_value=Mock()),
        patch.object(monitor, "get_jobs_by_status", return_value=[job]),
        patch.object(monitor, "_has_follow_up_history", return_value=True) as history,
    ):
        result = monitor._check_follow_ups(config, Mock())
    return result, history.called


@pytest.mark.parametrize(
    "bad_value",
    ["abc", None, {"hours": 48}, [48], float("inf"), float("-inf"), float("nan"), 10**400, True],
)
def test_malformed_interval_falls_back_to_48h(bad_value):
    # A 24h-old job is not stale under the 48h default; a 72h-old job is.
    assert _run_check(bad_value, 24) == (0, False)
    assert _run_check(bad_value, 72) == (0, True)


@pytest.mark.parametrize("bad_value", [0, -5, -0.5])
def test_non_positive_interval_does_not_follow_up_immediately(bad_value):
    assert _run_check(bad_value, 24) == (0, False)


def test_numeric_string_and_valid_values_keep_working():
    assert _run_check("12", 24) == (0, True)
    assert _run_check(12, 24) == (0, True)
    assert _run_check(168, 24) == (0, False)


def test_huge_interval_is_capped_not_crashing():
    assert _run_check(10**6, 24) == (0, False)
    assert monitor._follow_up_interval_hours({"follow_up": {"interval_hours": 10**6}}) == 720.0
