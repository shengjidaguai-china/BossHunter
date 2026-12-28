import unittest
from unittest.mock import patch

from bosshunter.executor.sender import _wait_for_chat_page
from bosshunter.web.preflight import check_browser_connection

_DIAGNOSTICS = {
    "node": {"available": True, "version": "v22"},
    "runtime": True,
    "chrome": True,
    "browser_name": "Google Chrome",
    "browser_product": "Chrome/138.0",
    "errors": [],
    "runtime_url": "http://127.0.0.1:3456",
}


def _boss_checks(boss_tab):
    with patch(
        "bosshunter.web.preflight.run_browser_diagnostics",
        return_value={**_DIAGNOSTICS, "boss_tab": boss_tab},
    ):
        checks = check_browser_connection({}, {"platform_order": ["boss"]})
    return [check for check in checks if check["id"].startswith("boss")]


class PreflightBossTabUrlTypeTests(unittest.TestCase):
    def test_non_string_url_is_not_reported_as_found(self):
        for url in (["zhipin.com"], {"zhipin.com": 1}, ["/login"], 123, True, None):
            with self.subTest(url=url):
                boss = _boss_checks({"targetId": "1", "url": url})
                self.assertEqual(len(boss), 1)
                self.assertEqual(boss[0]["id"], "boss_tab")
                self.assertEqual(boss[0]["status"], "warning")
                self.assertIn("无法确认", boss[0]["message"])

    def test_non_dict_boss_tab_does_not_crash(self):
        boss = _boss_checks("zhipin.com")
        self.assertEqual(boss[0]["status"], "warning")
        self.assertIn("无法确认", boss[0]["message"])

    def test_string_url_behavior_unchanged(self):
        boss = _boss_checks(
            {"targetId": "1", "url": "https://www.zhipin.com/web/geek/job"}
        )
        self.assertEqual((boss[0]["id"], boss[0]["status"]), ("boss_tab", "pass"))

        boss = _boss_checks(
            {"targetId": "1", "url": "https://www.zhipin.com/web/user/login"}
        )
        self.assertEqual((boss[0]["id"], boss[0]["status"]), ("boss_login", "warning"))

        boss = _boss_checks(None)
        self.assertEqual(boss[0]["status"], "warning")
        self.assertIn("未发现", boss[0]["message"])


class SenderCandidateTypeTests(unittest.TestCase):
    def _wait(self, targets):
        job = {"id": "j1", "company": "C", "title": "T"}
        with patch(
            "bosshunter.executor.sender.evaluate", return_value="/job_detail/j1"
        ), patch(
            "bosshunter.executor.sender._chat_target_matches_job", return_value=True
        ) as matches, patch(
            "bosshunter.executor.sender.get_page_targets", return_value=targets
        ), patch("bosshunter.executor.sender.time.sleep"):
            result = _wait_for_chat_page("task-target", None, attempts=1, job=job)
        return result, matches

    def test_non_string_candidate_url_is_skipped(self):
        result, matches = self._wait(
            [{"targetId": "chat-1", "url": ["/web/geek/chat"]}]
        )
        self.assertEqual(result["error"], "chat_navigation_timeout")
        matches.assert_not_called()

    def test_non_string_candidate_id_is_skipped(self):
        for target_id in ({"x": 1}, ["chat-1"], 123, True):
            with self.subTest(target_id=target_id):
                result, matches = self._wait(
                    [
                        {
                            "targetId": target_id,
                            "url": "https://www.zhipin.com/web/geek/chat",
                        }
                    ]
                )
                self.assertEqual(result["error"], "chat_navigation_timeout")
                matches.assert_not_called()

    def test_non_dict_candidate_is_skipped(self):
        result, matches = self._wait(["chat", None, 123])
        self.assertEqual(result["error"], "chat_navigation_timeout")
        matches.assert_not_called()

    def test_string_candidate_still_adopted(self):
        result, matches = self._wait(
            [{"targetId": "chat-1", "url": "https://www.zhipin.com/web/geek/chat"}]
        )
        self.assertTrue(result["success"])
        self.assertEqual(result["target_id"], "chat-1")
        matches.assert_called_once()


if __name__ == "__main__":
    unittest.main()
