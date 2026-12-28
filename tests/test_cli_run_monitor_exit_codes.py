"""CLI exit codes for `run` and `monitor --once`.

Hard failures (browser unavailable, scoring produced no outcome,
monitor risk stop, every conversation failed) exit 1 so scripts can
tell them apart from success. User cancelling confirmation, all jobs
filtered out, no new replies, and outside-window deferral stay 0.
"""

from contextlib import nullcontext
from unittest.mock import patch

from click.testing import CliRunner

import bosshunter.main as main
import bosshunter.pipeline as pipeline

CONFIG = {"search": {"keywords": ["Python"]}, "monitor": {}}


def _invoke(tmp_path, args, patches):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("{}\n", encoding="utf-8")
    with (
        patch.object(main, "load_config", return_value=dict(CONFIG)),
        patch.object(main, "migrate_legacy_credentials"),
        patch("bosshunter.browser.configure"),
        patch(
            "bosshunter.browser.ownership.browser_execution",
            return_value=nullcontext(),
        ),
    ):
        for p in patches:
            p.start()
        try:
            return CliRunner().invoke(
                main.cli, ["--config", str(config_path)] + args
            )
        finally:
            for p in patches:
                p.stop()


def _pipeline_patches(scrape_count=1, scored=0, filtered=0, approved=False):
    return [
        patch.object(pipeline, "configure"),
        patch.object(pipeline, "check_chrome_connection", return_value={"ok": True}),
        patch.object(pipeline, "find_boss_tab", return_value={"id": "tab"}),
        patch("bosshunter.scraper.jobs.scrape_jobs", return_value=scrape_count),
        patch("bosshunter.ai.scorer.score_jobs", return_value=(scored, filtered)),
        patch("bosshunter.ui.confirm.show_confirmation", return_value=approved),
    ]


def test_run_browser_unavailable_exits_1(tmp_path):
    result = _invoke(
        tmp_path,
        ["run"],
        [
            patch.object(pipeline, "configure"),
            patch.object(pipeline, "check_chrome_connection", return_value=None),
        ],
    )
    assert result.exit_code == 1


def test_run_no_boss_tab_exits_1(tmp_path):
    result = _invoke(
        tmp_path,
        ["run"],
        [
            patch.object(pipeline, "configure"),
            patch.object(
                pipeline, "check_chrome_connection", return_value={"ok": True}
            ),
            patch.object(pipeline, "find_boss_tab", return_value=None),
        ],
    )
    assert result.exit_code == 1


def test_run_scoring_no_outcome_exits_1(tmp_path):
    # New jobs collected but scored=0 and filtered=0: scoring never
    # produced an outcome (unreadable resume / AI pause / all failed).
    result = _invoke(tmp_path, ["run"], _pipeline_patches(scored=0, filtered=0))
    assert result.exit_code == 1


def test_run_all_filtered_exits_0(tmp_path):
    result = _invoke(tmp_path, ["run"], _pipeline_patches(scored=0, filtered=3))
    assert result.exit_code == 0


def test_run_user_cancel_exits_0(tmp_path):
    result = _invoke(
        tmp_path, ["run"], _pipeline_patches(scored=2, filtered=1, approved=False)
    )
    assert result.exit_code == 0


def _monitor_patches(summary):
    return [
        patch(
            "bosshunter.executor.monitor.monitor_and_send_resumes",
            return_value=summary,
        ),
        patch(
            "bosshunter.executor.monitor.get_effective_monitor_interval_minutes",
            return_value=30,
        ),
    ]


def test_monitor_once_risk_stop_exits_1(tmp_path):
    summary = {"replied": 0, "skipped": 0, "failed": 0, "stop_reason": "captcha"}
    result = _invoke(tmp_path, ["monitor", "--once"], _monitor_patches(summary))
    assert result.exit_code == 1


def test_monitor_once_all_failed_exits_1(tmp_path):
    summary = {"replied": 0, "skipped": 0, "failed": 3}
    result = _invoke(tmp_path, ["monitor", "--once"], _monitor_patches(summary))
    assert result.exit_code == 1


def test_monitor_once_no_replies_exits_0(tmp_path):
    summary = {"replied": 0, "skipped": 0, "failed": 0}
    result = _invoke(tmp_path, ["monitor", "--once"], _monitor_patches(summary))
    assert result.exit_code == 0


def test_monitor_once_partial_failure_exits_0(tmp_path):
    summary = {"replied": 1, "skipped": 0, "failed": 2}
    result = _invoke(tmp_path, ["monitor", "--once"], _monitor_patches(summary))
    assert result.exit_code == 0
