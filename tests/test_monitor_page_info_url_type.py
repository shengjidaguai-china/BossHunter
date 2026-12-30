import unittest
from unittest.mock import patch

from bosshunter.executor import monitor


def _open_with_page_url(url):
    with (
        patch.object(monitor, "_open_monitor_tab", return_value="target-1"),
        patch.object(monitor, "_wait_or_stop", return_value=False),
        patch.object(monitor, "_wait_for_page_or_stop", return_value=True),
        patch.object(monitor, "_inspect_monitor_page"),
        patch.object(monitor, "click", return_value=True),
        patch.object(monitor, "get_page_info", return_value={"url": url}),
        patch.object(monitor, "close_tab"),
        patch.object(monitor, "_record_page_failure_unless_stopped"),
        patch.object(
            monitor, "_open_conversation_from_chat_list", return_value=None
        ),
    ):
        return monitor._open_conversation(
            {"url": "https://www.zhipin.com/job_detail/job-1.html"},
            {"monitor": {}},
        )


class MonitorPageInfoUrlTypeTests(unittest.TestCase):
    def test_non_string_page_url_does_not_crash_or_match(self):
        for url in (123, True, None, ["chat"], {"chat": True}):
            with self.subTest(url=url):
                self.assertIsNone(_open_with_page_url(url))

    def test_string_chat_url_still_matches(self):
        self.assertEqual(
            _open_with_page_url("https://www.zhipin.com/web/geek/chat"),
            "target-1",
        )


if __name__ == "__main__":
    unittest.main()
