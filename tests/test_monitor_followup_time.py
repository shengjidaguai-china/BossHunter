from unittest.mock import patch

from bosshunter.executor import monitor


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
