import unittest
from unittest.mock import call, patch

from bosshunter.executor.sender import _send_greeting_once


def _job() -> dict:
    return {
        "id": "job-1",
        "company": "Example",
        "title": "Engineer",
        "url": "https://example.com/job",
    }


class SenderTabCleanupTests(unittest.TestCase):
    def test_exception_after_opening_tab_closes_it_and_reraises(self):
        with patch("bosshunter.executor.sender.get_page_targets", return_value=[]), \
             patch("bosshunter.executor.sender.new_tab", return_value="job-target"), \
             patch(
                 "bosshunter.executor.sender.evaluate",
                 side_effect=RuntimeError("runtime exploded"),
             ), \
             patch("bosshunter.executor.sender.close_tab") as close_tab:
            with self.assertRaises(RuntimeError):
                _send_greeting_once(_job(), "您好", {"browse_before_greet": False})

        close_tab.assert_called_once_with("job-target")

    def test_exception_after_adopting_chat_tab_closes_chat_tab(self):
        with patch("bosshunter.executor.sender.get_page_targets", return_value=[]), \
             patch("bosshunter.executor.sender.new_tab", return_value="job-target"), \
             patch("bosshunter.executor.sender.evaluate", return_value='{"success": true}'), \
             patch(
                 "bosshunter.executor.sender._click_existing_chat_button",
                 return_value={"success": True},
             ), \
             patch(
                 "bosshunter.executor.sender._handle_greet_popup",
                 return_value={"success": True, "action": "no_popup"},
             ), \
             patch(
                 "bosshunter.executor.sender._wait_for_chat_page",
                 return_value={"success": True, "target_id": "chat-target"},
             ), \
             patch(
                 "bosshunter.executor.sender._recontact_conversation_state",
                 side_effect=RuntimeError("read failed"),
             ), \
             patch("bosshunter.executor.sender.close_tab") as close_tab, \
             patch("bosshunter.executor.sender.time.sleep"):
            with self.assertRaises(RuntimeError):
                _send_greeting_once(
                    _job(),
                    "您好",
                    {"_recontact_existing_only": True, "browse_before_greet": False},
                )

        # Adopting closes the superseded job tab; cleanup closes the chat tab.
        self.assertEqual(
            close_tab.call_args_list,
            [call("job-target"), call("chat-target")],
        )

    def test_normal_failure_returning_target_id_is_not_closed_early(self):
        with patch("bosshunter.executor.sender.get_page_targets", return_value=[]), \
             patch("bosshunter.executor.sender.new_tab", return_value="job-target"), \
             patch("bosshunter.executor.sender.evaluate", return_value='{"success": true}'), \
             patch(
                 "bosshunter.executor.sender._click_chat_button",
                 return_value={"success": True},
             ), \
             patch(
                 "bosshunter.executor.sender._handle_greet_popup",
                 return_value={"success": False, "error": "popup_failed"},
             ), \
             patch("bosshunter.executor.sender.close_tab") as close_tab, \
             patch("bosshunter.executor.sender.time.sleep"):
            result, target_id = _send_greeting_once(
                _job(), "您好", {"browse_before_greet": False}
            )

        self.assertEqual(result["error"], "popup_failed")
        self.assertEqual(target_id, "job-target")
        close_tab.assert_not_called()

    def test_open_failure_does_not_close_anything(self):
        with patch("bosshunter.executor.sender.get_page_targets", return_value=[]), \
             patch("bosshunter.executor.sender.new_tab", return_value=None), \
             patch("bosshunter.executor.sender.close_tab") as close_tab:
            result, target_id = _send_greeting_once(
                _job(), "您好", {"browse_before_greet": False}
            )

        self.assertEqual(result["error"], "open_page_failed")
        self.assertIsNone(target_id)
        close_tab.assert_not_called()

    def test_close_failure_does_not_mask_original_exception(self):
        with patch("bosshunter.executor.sender.get_page_targets", return_value=[]), \
             patch("bosshunter.executor.sender.new_tab", return_value="job-target"), \
             patch(
                 "bosshunter.executor.sender.evaluate",
                 side_effect=RuntimeError("original"),
             ), \
             patch(
                 "bosshunter.executor.sender.close_tab",
                 side_effect=RuntimeError("close failed"),
             ):
            with self.assertRaisesRegex(RuntimeError, "original"):
                _send_greeting_once(_job(), "您好", {"browse_before_greet": False})


if __name__ == "__main__":
    unittest.main()
