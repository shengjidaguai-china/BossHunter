"""Terminal 7-day trend must count manual sends as sends.

Jobs marked sent on an external platform record a ``manual_sent`` history
action (db.mark_jobs_manual_sent), and both the funnel's today count and the
web trend chart already treat it as a send. The terminal daily panel only
counted ``sent``, so a day with only manual sends showed 发送0.
"""

from bosshunter.tracker.status import _build_daily_panel


def test_daily_panel_counts_manual_sent_as_sent():
    panel = _build_daily_panel(
        [
            {"day": "2026-12-27", "action": "sent", "cnt": 2},
            {"day": "2026-12-27", "action": "manual_sent", "cnt": 3},
            {"day": "2026-12-27", "action": "scored", "cnt": 1},
            {"day": "2026-12-26", "action": "manual_sent", "cnt": 4},
        ]
    )
    text = str(panel.renderable)
    assert "(6条, 发送5)" in text
    assert "(4条, 发送4)" in text
