from bosshunter import db as job_db


def test_daily_activity_window_uses_utc_day_of_offset_timestamps(tmp_path):
    """Offset timestamps must be windowed by the same UTC day they group into.

    ``date(created_at)`` converts an offset timestamp to its UTC day, but the
    window filter compared the raw string, so e.g. tomorrow 01:00+08:00
    (today 17:00 UTC) was dropped from today's activity while a timestamp
    whose UTC day fell before the window could still leak in.
    """
    conn = job_db.get_db(tmp_path / "jobs.db")
    try:
        conn.execute(
            "INSERT INTO jobs (id, title, company, status) VALUES ('j1', 'Dev', 'Example', 'sent')"
        )
        # UTC today 17:00, written with a +08:00 offset (local date = tomorrow).
        conn.execute(
            "INSERT INTO history (job_id, action, created_at) VALUES "
            "('j1', 'manual_sent', date('now', '+1 day') || 'T01:00:00+08:00')"
        )
        # UTC day 6 days ago 01:00 (oldest day of a 7-day window), written
        # with a -05:00 offset (local date = 7 days ago).
        conn.execute(
            "INSERT INTO history (job_id, action, created_at) VALUES "
            "('j1', 'sent', date('now', '-7 days') || 'T20:00:00-05:00')"
        )
        # UTC day 7 days ago 17:00: outside the window, but its local date
        # string (6 days ago) used to pass the raw-string window filter.
        conn.execute(
            "INSERT INTO history (job_id, action, created_at) VALUES "
            "('j1', 'replied', date('now', '-6 days') || 'T01:00:00+08:00')"
        )
        # Control: a plain naive UTC timestamp for today.
        conn.execute(
            "INSERT INTO history (job_id, action, created_at) VALUES "
            "('j1', 'follow_up_sent', datetime('now'))"
        )
        conn.commit()
        today = conn.execute("SELECT date('now')").fetchone()[0]
        oldest = conn.execute("SELECT date('now', '-6 days')").fetchone()[0]
        rows = job_db.get_daily_activity(conn, days=7)
    finally:
        conn.close()

    assert {(row["day"], row["action"], row["cnt"]) for row in rows} == {
        (today, "manual_sent", 1),
        (oldest, "sent", 1),
        (today, "follow_up_sent", 1),
    }
