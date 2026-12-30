import sqlite3

import pytest

from bosshunter import db as job_db
from bosshunter.tracker.status import _build_history_panel


def _row(created_at):
    return {
        "created_at": created_at,
        "action": "sent",
        "company": "Example",
        "title": "Developer",
    }


@pytest.mark.parametrize(
    "created_at",
    [
        1767225600,  # integer epoch from a manually edited/imported row
        1767225600.5,  # float epoch
        sqlite3.Binary(b"2026-12-26 12:34:56"),  # blob
        None,
        "",
        "2026-12-26junk12:34",  # malformed string: slice is not HH:MM
        "2026-12-26 99:99:00",  # out-of-range time
    ],
)
def test_history_panel_malformed_created_at_shows_placeholder(created_at):
    panel = _build_history_panel([_row(created_at)])
    assert "[dim]??:??[/dim]" in panel.renderable
    assert "Example" in panel.renderable


def test_history_panel_valid_created_at_shows_time():
    panel = _build_history_panel([_row("2026-12-26 12:34:56")])
    assert "[dim]12:34[/dim]" in panel.renderable


def test_history_panel_integer_epoch_row_from_database(tmp_path):
    conn = job_db.get_db(tmp_path / "jobs.db")
    try:
        conn.execute(
            "INSERT INTO jobs (id, title, company, status) "
            "VALUES ('job-1', 'Developer', 'Example', 'sent')"
        )
        conn.execute(
            "INSERT INTO history (job_id, action, created_at) VALUES ('job-1', 'sent', ?)",
            (1767225600,),
        )
        conn.commit()
        history = job_db.get_recent_history(conn, limit=10)
    finally:
        conn.close()

    assert history[0]["created_at"] == 1767225600
    panel = _build_history_panel(history)
    assert "[dim]??:??[/dim]" in panel.renderable
