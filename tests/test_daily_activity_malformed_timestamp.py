from bosshunter import db as job_db
from bosshunter.tracker.status import _build_daily_panel


def _seed(conn):
    conn.execute(
        "INSERT INTO jobs (id, title, company, status) VALUES ('j1', 'Dev', 'Example', 'sent')"
    )
    # Valid row for today.
    conn.execute(
        "INSERT INTO history (job_id, action, created_at) "
        "VALUES ('j1', 'sent', datetime('now'))"
    )
    # Malformed timestamps that still fall inside the lexicographic
    # 7-day window but make SQLite date() return NULL
    # (manual DB edits / imported or legacy rows).
    for expr in (
        "date('now') || 'junk'",
        "date('now', '-1 day') || 'T99:99'",
        "date('now', '-2 days') || ' 25:00:00'",
    ):
        conn.execute(
            f"INSERT INTO history (job_id, action, created_at) VALUES ('j1', 'sent', {expr})"
        )
    conn.commit()


def test_daily_activity_excludes_malformed_timestamps(tmp_path):
    conn = job_db.get_db(tmp_path / "jobs.db")
    try:
        _seed(conn)
        rows = job_db.get_daily_activity(conn, days=7)
    finally:
        conn.close()

    assert rows, "valid activity should still be reported"
    assert all(row["day"] for row in rows)
    assert sum(row["cnt"] for row in rows) == 1


def test_daily_panel_renders_with_malformed_timestamps(tmp_path):
    conn = job_db.get_db(tmp_path / "jobs.db")
    try:
        _seed(conn)
        rows = job_db.get_daily_activity(conn, days=7)
    finally:
        conn.close()

    panel = _build_daily_panel(rows)  # must not raise TypeError
    assert "1条" in str(panel.renderable)
