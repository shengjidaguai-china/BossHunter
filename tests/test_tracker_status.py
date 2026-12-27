"""Tracker panels must render platform text literally, not as Rich markup."""

import io

from rich.console import Console

from bosshunter.tracker import status as tracker


def _render(renderable) -> str:
    output = io.StringIO()
    Console(file=output, width=120).print(renderable)
    return output.getvalue()


def test_company_panel_escapes_markup_in_company_name():
    panel = tracker._build_company_panel(
        [{"company": "[/]科技[bold]", "avg_score": 80, "job_count": 2}]
    )
    assert "[/]科技[bold]" in _render(panel)


def test_history_panel_escapes_markup_in_company_title_and_action():
    panel = tracker._build_history_panel(
        [
            {
                "created_at": "2026-12-25 10:00:00",
                "action": "[/]custom",
                "company": "[/]科技",
                "title": "[bold]工程师[/]",
            }
        ]
    )
    rendered = _render(panel)
    assert "[/]custom" in rendered
    assert "[/]科技" in rendered
    assert "[bold]工程师[/]" in rendered


def test_show_status_renders_unknown_status_without_markup_error(monkeypatch):
    class _Db:
        def close(self):
            pass

    monkeypatch.setattr(tracker, "get_db", lambda: _Db())
    monkeypatch.setattr(tracker, "get_stats", lambda db: {"[/]custom": 3, "sent": 1})
    output = io.StringIO()
    monkeypatch.setattr(tracker, "console", Console(file=output, width=120))

    tracker.show_status()

    assert "[/]custom" in output.getvalue()


def test_status_panel_reply_rate_counts_jobs_that_left_sent_status():
    # Statuses are mutually exclusive: replied jobs no longer count as
    # "sent", so 1 sent + 9 replied is a 90% reply rate, not 900%.
    rendered = _render(tracker._build_status_panel({"sent": 1, "replied": 9}))
    assert "回复率: 90.0%" in rendered
    assert "900" not in rendered


def test_status_panel_reply_rate_shown_when_no_job_remains_in_sent():
    rendered = _render(
        tracker._build_status_panel({"replied": 3, "resume_sent": 2, "follow_up_sent": 5})
    )
    # Denominator: all 10 ever-sent jobs; numerator: 3 replied + 2 resume sent.
    assert "回复率: 50.0%" in rendered


def test_show_status_reply_rate_uses_ever_sent_denominator(monkeypatch):
    class _Db:
        def close(self):
            pass

    monkeypatch.setattr(tracker, "get_db", lambda: _Db())
    monkeypatch.setattr(tracker, "get_stats", lambda db: {"sent": 1, "replied": 9})
    output = io.StringIO()
    monkeypatch.setattr(tracker, "console", Console(file=output, width=120))

    tracker.show_status()

    assert "回复率: 90.0%" in output.getvalue()
    assert "(9/10)" in output.getvalue()
