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
        patch.object(monitor, "_record_monitor_status"),
        patch.object(monitor, "add_history"),
        patch.object(monitor, "close_tab"),
    ):
        count = monitor._check_follow_ups({"follow_up": {"enabled": True, "interval_hours": 48, "skip_weekends": False}}, Mock())

    assert count == 1
    assert sent_ids == ["old"]


def test_open_conversation_does_not_treat_job_detail_url_as_chat_page():
    with (
        patch.object(monitor, "_open_monitor_tab", return_value="tab-1"),
        patch.object(monitor, "_wait_or_stop", return_value=False),
        patch.object(monitor, "_wait_for_page_or_stop", return_value=True),
        patch.object(monitor, "_inspect_monitor_page"),
        patch.object(monitor, "_record_page_failure_unless_stopped"),
        patch.object(monitor, "evaluate", return_value='{"opened":true}'),
        patch.object(monitor, "click", return_value=True),
        patch.object(monitor, "get_page_info", return_value={"url": "https://www.zhipin.com/job_detail/abc.html"}),
        patch.object(monitor, "close_tab") as close_tab,
        patch.object(monitor, "_open_conversation_from_chat_list", return_value=None),
    ):
        result = monitor._open_conversation({"url": "https://www.zhipin.com/job_detail/abc.html"}, {})

    assert result is None
    assert close_tab.call_count >= 1
