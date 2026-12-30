import time

import pytest

from bosshunter import pipeline


def _run_with_cooldown(monkeypatch, raw_cooldown):
    sleeps = []
    monkeypatch.setattr(pipeline, "configure", lambda config: None)
    monkeypatch.setattr(pipeline, "check_chrome_connection", lambda: {"ok": True})
    monkeypatch.setattr(pipeline, "find_boss_tab", lambda: {"id": "tab"})
    monkeypatch.setattr(
        "bosshunter.scraper.jobs.scrape_jobs",
        lambda config, keywords, collected_job_ids=None: 1,
    )
    monkeypatch.setattr("bosshunter.ai.scorer.score_jobs", lambda config: (1, 0))
    monkeypatch.setattr(
        "bosshunter.ui.confirm.show_confirmation", lambda config: True
    )
    monkeypatch.setattr(
        "bosshunter.ai.greeter.generate_greetings", lambda config: 1
    )
    monkeypatch.setattr(
        "bosshunter.executor.sender.send_greetings", lambda config: 1
    )
    monkeypatch.setattr(
        "bosshunter.executor.monitor.get_effective_monitor_interval_minutes",
        lambda config: 30,
    )
    monkeypatch.setattr(
        "bosshunter.executor.monitor.monitor_and_send_resumes",
        lambda config: {"stop_reason": "test"},
    )
    monkeypatch.setattr(time, "sleep", sleeps.append)

    config = {
        "search": {"keywords": ["Python"]},
        "monitor": {"initial_cooldown_minutes": raw_cooldown},
    }
    pipeline.run_pipeline(config)
    return sleeps


@pytest.mark.parametrize(
    "raw_cooldown",
    [10**400, -(10**400), 1e308, True, False, float("inf"), float("nan"), "abc", None, [10]],
)
def test_malformed_cooldown_falls_back_to_default(monkeypatch, raw_cooldown):
    assert _run_with_cooldown(monkeypatch, raw_cooldown) == [600]


@pytest.mark.parametrize(
    ("raw_cooldown", "expected"),
    [(2, [120]), ("2.5", [150.0]), (0, []), (-5, [])],
)
def test_valid_cooldown_unchanged(monkeypatch, raw_cooldown, expected):
    assert _run_with_cooldown(monkeypatch, raw_cooldown) == expected
