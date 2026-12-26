from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from bosshunter.executor import monitor


def test_check_follow_ups_compares_iso_z_and_sqlite_utc_timestamps_without_type_error():
    old_iso = (datetime.now(timezone.utc) - timedelta(hours=50)).isoformat().replace("+00:00", "Z")
    recent_sqlite = (datetime.now(timezone.utc) - timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S")
    jobs = [
        {"id": "old", "company": "OldCo", "title": "Dev", "updated_at": old_iso},
        {"id": "recent", "company": "NewCo", "title": "Dev", "updated_at": recent_sqlite},
    ]
    db = Mock()
    sent_ids = []
    with (
        patch.object(monitor, "get_db", return_value=db),
        patch.object(monitor, "get_jobs_by_status", return_value=jobs),
        patch.object(monitor, "_has_follow_up_history", return_value=False),
        patch.object(monitor, "_generate_follow_up", side_effect=lambda job, *_args: sent_ids.append(job["id"]) or "hi"),
        patch.object(monitor, "_open_conversation", return_value="tab-1"),
        patch.object(monitor, "_wait_or_stop", return_value=False),
        patch.object(monitor, "_send_message_in_chat", return_value=True),
        patch.object(monitor, "update_job_status"),
        patch.object(monitor, "add_history"),
        patch.object(monitor, "close_tab"),
    ):
        count = monitor._check_follow_ups({"follow_up": {"enabled": True, "interval_hours": 48, "skip_weekends": False}}, Mock())

    assert count == 1
    assert sent_ids == ["old"]
