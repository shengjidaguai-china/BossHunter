import unittest
from unittest.mock import patch

from bosshunter.executor import monitor


def _job() -> dict:
    return {
        "id": "job-1",
        "company": "示例公司",
        "title": "Python工程师",
        "url": "https://www.zhipin.com/job_detail/1.html",
        "hr_name": "HR",
    }


class MonitorTabCleanupTests(unittest.TestCase):
    def test_handle_conversation_closes_tab_when_evaluate_raises(self):
        with patch.object(monitor, "_open_scanned_conversation", return_value=None), \
                patch.object(monitor, "_open_conversation", return_value="tab-handle"), \
                patch.object(monitor, "_wait_or_stop", return_value=False), \
                patch.object(monitor, "evaluate", side_effect=RuntimeError("boom")), \
                patch.object(monitor, "close_tab") as close_tab:
            with self.assertRaises(RuntimeError):
                monitor._handle_conversation(_job(), {"monitor": {}})
        close_tab.assert_called_once_with("tab-handle")

    def test_handle_conversation_close_failure_does_not_mask_error(self):
        with patch.object(monitor, "_open_scanned_conversation", return_value=None), \
                patch.object(monitor, "_open_conversation", return_value="tab-handle"), \
                patch.object(monitor, "_wait_or_stop", return_value=False), \
                patch.object(monitor, "evaluate", side_effect=RuntimeError("boom")), \
                patch.object(monitor, "close_tab", side_effect=RuntimeError("close boom")):
            with self.assertRaisesRegex(RuntimeError, "^boom$"):
                monitor._handle_conversation(_job(), {"monitor": {}})

    def test_handle_conversation_normal_failure_closes_exactly_once(self):
        with patch.object(monitor, "_open_scanned_conversation", return_value=None), \
                patch.object(monitor, "_open_conversation", return_value="tab-handle"), \
                patch.object(monitor, "_wait_or_stop", return_value=False), \
                patch.object(monitor, "evaluate", return_value=None), \
                patch.object(monitor, "close_tab") as close_tab:
            action = monitor._handle_conversation(_job(), {"monitor": {}})
        self.assertEqual(action, "failed")
        close_tab.assert_called_once_with("tab-handle")

    def test_open_conversation_closes_job_tab_when_click_raises(self):
        with patch.object(monitor, "_open_monitor_tab", return_value="tab-open"), \
                patch.object(monitor, "_wait_or_stop", return_value=False), \
                patch.object(monitor, "_wait_for_page_or_stop", return_value=True), \
                patch.object(monitor, "_inspect_monitor_page"), \
                patch.object(monitor, "click", side_effect=RuntimeError("boom")), \
                patch.object(monitor, "close_tab") as close_tab:
            with self.assertRaises(RuntimeError):
                monitor._open_conversation(_job(), {})
        close_tab.assert_called_once_with("tab-open")

    def test_open_conversation_success_keeps_tab_open(self):
        with patch.object(monitor, "_open_monitor_tab", return_value="tab-open"), \
                patch.object(monitor, "_wait_or_stop", return_value=False), \
                patch.object(monitor, "_wait_for_page_or_stop", return_value=True), \
                patch.object(monitor, "_inspect_monitor_page"), \
                patch.object(monitor, "click", return_value=True), \
                patch.object(
                    monitor, "get_page_info",
                    return_value={"url": "https://www.zhipin.com/web/geek/chat"},
                ), \
                patch.object(monitor, "close_tab") as close_tab:
            target_id = monitor._open_conversation(_job(), {})
        self.assertEqual(target_id, "tab-open")
        close_tab.assert_not_called()

    def test_open_from_chat_list_closes_list_tab_when_evaluate_raises(self):
        with patch.object(monitor, "_open_monitor_tab", return_value="tab-list"), \
                patch.object(monitor, "_wait_or_stop", return_value=False), \
                patch.object(monitor, "_wait_for_page_or_stop", return_value=True), \
                patch.object(monitor, "_inspect_monitor_page"), \
                patch.object(monitor, "evaluate", side_effect=RuntimeError("boom")), \
                patch.object(monitor, "close_tab") as close_tab:
            with self.assertRaises(RuntimeError):
                monitor._open_conversation_from_chat_list(_job(), {})
        close_tab.assert_called_once_with("tab-list")


if __name__ == "__main__":
    unittest.main()
