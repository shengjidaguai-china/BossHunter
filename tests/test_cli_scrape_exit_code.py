"""CLI scrape exit code: hard failure with zero new jobs exits 1.

Healthy empty results (no matching jobs, all duplicates/filtered), user
stops, safety deferrals (daily limits / risk lock) and partial success
must stay 0 so scripts do not treat them as failures.
"""

from contextlib import contextmanager
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from bosshunter.main import cli


@contextmanager
def _fake_browser_execution():
    yield


def _run_scrape(report, count=0):
    def fake_scrape(config, keywords, limit=None, **kwargs):
        if report is not None:
            config["_workbench_collect_report"] = dict(report)
        return count

    config = {"search": {"keywords": ["AI"]}}
    with patch("bosshunter.main.load_config", return_value=config), \
            patch("bosshunter.browser.configure"), \
            patch("bosshunter.browser.ownership.browser_execution", _fake_browser_execution), \
            patch("bosshunter.scraper.jobs.scrape_jobs", side_effect=fake_scrape), \
            patch("bosshunter.main._hint_star_support"), \
            patch("bosshunter.main._hint_web"):
        return CliRunner().invoke(cli, ["scrape"])


@pytest.mark.parametrize("reason", [
    "login_required",
    "captcha",
    "blocked",
    "rate_limit",
    "consecutive_page_failures",
    "cdp_empty_shell",
    "no_jobs_extracted",
    "internship_config_conflict",
    "list_parse_failed",
])
def test_scrape_hard_failure_zero_new_exits_1(reason):
    result = _run_scrape({"stop_reason": reason, "new_count": 0, "seen_count": 0})
    assert result.exit_code == 1, result.output
    assert "采集失败" in result.output


def test_scrape_all_save_or_parse_failed_exits_1():
    result = _run_scrape({
        "stop_reason": "search_exhausted",
        "new_count": 0,
        "seen_count": 3,
        "save_failed_count": 3,
    })
    assert result.exit_code == 1, result.output

    result = _run_scrape({
        "stop_reason": "incomplete_search",
        "new_count": 0,
        "seen_count": 0,
        "parse_failed_count": 2,
    })
    assert result.exit_code == 1, result.output


def test_scrape_healthy_empty_and_deferral_exit_0():
    cases = [
        # No matching jobs for the search conditions.
        {"stop_reason": "no_jobs_for_search", "new_count": 0, "seen_count": 0},
        # Everything seen was a duplicate / filtered out.
        {"stop_reason": "search_exhausted", "new_count": 0, "seen_count": 5,
         "duplicate_count": 3, "filtered_count": 2},
        # Safety deferrals: daily cap / risk cooldown lock.
        {"stop_reason": "daily_search_page_limit", "new_count": 0, "seen_count": 0},
        {"stop_reason": "persistent_risk_lock", "new_count": 0, "seen_count": 0},
        # User stopped the collection.
        {"stop_reason": "user_stopped", "new_count": 0, "seen_count": 0},
        # Partial parse failures but duplicates prove the search worked.
        {"stop_reason": "search_exhausted", "new_count": 0, "seen_count": 4,
         "duplicate_count": 4, "parse_failed_count": 1},
        # No report at all (e.g. limit=0 early return).
        None,
    ]
    for report in cases:
        result = _run_scrape(report)
        assert result.exit_code == 0, (report, result.output)
        assert "采集完成" in result.output


def test_scrape_partial_success_exits_0():
    result = _run_scrape(
        {"stop_reason": "captcha", "new_count": 2, "seen_count": 3},
        count=2,
    )
    assert result.exit_code == 0, result.output
    assert "共获取 2 个新岗位" in result.output
