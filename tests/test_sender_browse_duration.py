"""Offline regression tests for pre-greeting browse duration sanitizing."""

from unittest.mock import patch

import pytest

from bosshunter.executor import sender


@pytest.mark.parametrize("config", [
    {"browse_duration_min": "abc"},
    {"browse_duration_min": None, "browse_duration_max": {}},
    {"browse_duration_min": float("inf"), "browse_duration_max": float("inf")},
    {"browse_duration_min": float("nan"), "browse_duration_max": float("nan")},
    {"browse_duration_min": -30, "browse_duration_max": -10},
    {"browse_duration_min": True, "browse_duration_max": False},
    {"browse_duration_min": 10**400},
])
def test_malformed_browse_duration_falls_back_to_defaults(config):
    for _ in range(20):
        assert 15.0 <= sender._browse_seconds(config) <= 30.0


def test_valid_browse_duration_is_respected_and_capped():
    assert sender._browse_seconds(
        {"browse_duration_min": 5, "browse_duration_max": 5}
    ) == 5.0
    assert sender._browse_seconds(
        {"browse_duration_min": 99999, "browse_duration_max": 99999}
    ) == 3600.0


def test_malformed_browse_duration_does_not_leak_the_job_tab():
    job = {"company": "C", "title": "T", "url": "https://example.invalid/job"}
    with patch.object(sender, "get_page_targets", return_value=[]), \
         patch.object(sender, "new_tab", return_value="t1"), \
         patch.object(sender, "close_tab", return_value=True) as close_tab, \
         patch.object(sender, "_sleep_or_stop", return_value=False) as sleep, \
         patch.object(
             sender, "evaluate",
             return_value='{"success": false, "error": "job_page_unavailable"}',
         ):
        result, target_id = sender._send_greeting_once(
            job, "hi", {"browse_duration_min": "abc", "browse_duration_max": -1}
        )
    assert result["error"] == "job_page_unavailable"
    assert target_id is None
    close_tab.assert_called_once_with("t1")
    # The pause actually slept is a sanitized default-range value.
    assert 15.0 <= sleep.call_args.args[0] <= 30.0
