import json
import unittest
from unittest.mock import patch

from bosshunter.executor import monitor


class ScannedConversationUrlTypeTests(unittest.TestCase):
    def _open_with_url(self, url):
        job = {"company": "示例公司", "title": "工程师", "hr_name": "HR"}
        conversation = {
            "_chat_target_id": "chat-target",
            "element_index": 0,
            "hr_name": "HR",
            "company": "示例公司",
        }
        monitor._SHARED_MONITOR_TARGETS.add("chat-target")
        try:
            with patch.object(
                monitor, "get_page_info", return_value={"url": url}
            ), patch.object(
                monitor,
                "evaluate",
                return_value=json.dumps({"success": True}),
            ) as evaluate, patch.object(monitor, "_inspect_monitor_page"):
                result = monitor._open_scanned_conversation(job, {}, conversation)
        finally:
            monitor._SHARED_MONITOR_TARGETS.discard("chat-target")
        return result, evaluate

    def test_non_string_url_is_not_treated_as_chat_page(self):
        for url in (
            ["chat"],
            {"chat": True},
            ["https://www.zhipin.com/web/geek/chat"],
            123,
            True,
            None,
        ):
            with self.subTest(url=url):
                result, evaluate = self._open_with_url(url)
                self.assertIsNone(result)
                evaluate.assert_not_called()

    def test_chat_url_string_still_opens_scanned_row(self):
        result, evaluate = self._open_with_url(
            "https://www.zhipin.com/web/geek/chat"
        )
        self.assertEqual(result, "chat-target")
        evaluate.assert_called_once()

    def test_non_chat_url_string_still_rejected(self):
        result, evaluate = self._open_with_url(
            "https://www.zhipin.com/job_detail/abc.html"
        )
        self.assertIsNone(result)
        evaluate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
