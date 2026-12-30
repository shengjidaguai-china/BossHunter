import json
import unittest
from unittest.mock import Mock, patch

from bosshunter.executor import monitor

JOB = {
    "id": "1",
    "company": "Example",
    "title": "Engineer",
    "source_platform": "boss",
    "status": "sent",
    "updated_at": "2020-01-01 00:00:00",
}
FOLLOW_UP_CONFIG = {"follow_up": {"enabled": True, "skip_weekends": False, "interval_hours": 48}}


class CheckBossRepliesCleanupTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.addCleanup(monitor._SHARED_MONITOR_TARGETS.discard, "chat-target")

    def run_replies(self, config, evaluate, **extra_patches):
        patches = {
            "get_db": Mock(return_value=self.db),
            "_get_monitor_chat_target": Mock(return_value=("chat-target", False)),
            "_wait_or_stop": Mock(return_value=False),
            "_wait_for_page_or_stop": Mock(return_value=True),
            "_inspect_monitor_page": Mock(),
            "evaluate": evaluate,
            "close_tab": Mock(return_value=True),
            "_monitor_safety_guard": Mock(return_value=Mock()),
        }
        patches.update(extra_patches)
        mocks = {}
        stack = []
        for name, value in patches.items():
            patcher = patch.object(monitor, name, value)
            mocks[name] = patcher.start()
            stack.append(patcher)
        try:
            return monitor._check_boss_replies(config, [JOB]), mocks
        finally:
            for patcher in stack:
                patcher.stop()

    def test_evaluate_error_closes_tab_once(self):
        close_tab = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, "boom"):
            self.run_replies(
                {}, Mock(side_effect=RuntimeError("boom")), close_tab=close_tab
            )
        close_tab.assert_called_once_with("chat-target")
        self.db.close.assert_called_once_with()

    def test_reuse_tab_error_forgets_reusable_state(self):
        config = {
            "_monitor_reuse_chat_tab": True,
            "_monitor_runtime_state": {"chat_target_id": "chat-target"},
        }
        monitor._SHARED_MONITOR_TARGETS.add("chat-target")
        close_tab = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, "boom"):
            self.run_replies(
                config,
                Mock(side_effect=RuntimeError("boom")),
                close_tab=close_tab,
                _get_monitor_chat_target=Mock(return_value=("chat-target", True)),
            )
        close_tab.assert_called_once_with("chat-target")
        self.assertEqual(config["_monitor_runtime_state"], {})
        self.assertNotIn("chat-target", monitor._SHARED_MONITOR_TARGETS)
        self.db.close.assert_called_once_with()

    def test_loop_error_after_tab_closed_does_not_close_twice(self):
        close_tab = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, "boom"):
            self.run_replies(
                {},
                Mock(return_value=json.dumps([{"hr_name": "HR"}])),
                close_tab=close_tab,
                _match_conversation_to_job=Mock(side_effect=RuntimeError("boom")),
            )
        close_tab.assert_called_once_with("chat-target")
        self.db.close.assert_called_once_with()

    def test_normal_empty_reuse_keeps_shared_tab(self):
        config = {
            "_monitor_reuse_chat_tab": True,
            "_monitor_runtime_state": {"chat_target_id": "chat-target"},
        }
        close_tab = Mock(return_value=True)
        result, _ = self.run_replies(
            config,
            Mock(return_value="[]"),
            close_tab=close_tab,
            _get_monitor_chat_target=Mock(return_value=("chat-target", True)),
        )
        self.assertEqual(result, [])
        close_tab.assert_not_called()
        self.assertEqual(config["_monitor_runtime_state"], {"chat_target_id": "chat-target"})
        self.db.close.assert_called_once_with()


class CheckFollowUpsCleanupTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()

    def run_follow_ups(self, **extra_patches):
        patches = {
            "get_db": Mock(return_value=self.db),
            "get_jobs_by_status": Mock(return_value=[JOB]),
            "_has_follow_up_history": Mock(return_value=False),
            "_generate_follow_up": Mock(return_value="hi"),
            "_open_conversation": Mock(return_value="conv-target"),
            "_wait_or_stop": Mock(return_value=False),
            "_send_message_in_chat": Mock(return_value=True),
            "close_tab": Mock(return_value=True),
            "_record_monitor_status": Mock(return_value=True),
            "add_history": Mock(),
        }
        patches.update(extra_patches)
        mocks = {}
        stack = []
        for name, value in patches.items():
            patcher = patch.object(monitor, name, value)
            mocks[name] = patcher.start()
            stack.append(patcher)
        try:
            return monitor._check_follow_ups(FOLLOW_UP_CONFIG, Mock()), mocks
        finally:
            for patcher in stack:
                patcher.stop()

    def test_send_error_closes_tab_and_db(self):
        close_tab = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, "boom"):
            self.run_follow_ups(
                _send_message_in_chat=Mock(side_effect=RuntimeError("boom")),
                close_tab=close_tab,
            )
        close_tab.assert_called_once_with("conv-target")
        self.db.close.assert_called_once_with()

    def test_error_before_tab_open_still_closes_db(self):
        close_tab = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, "boom"):
            self.run_follow_ups(
                _generate_follow_up=Mock(side_effect=RuntimeError("boom")),
                close_tab=close_tab,
            )
        close_tab.assert_not_called()
        self.db.close.assert_called_once_with()

    def test_close_error_does_not_mask_original(self):
        with self.assertRaisesRegex(RuntimeError, "boom"):
            self.run_follow_ups(
                _send_message_in_chat=Mock(side_effect=RuntimeError("boom")),
                close_tab=Mock(side_effect=RuntimeError("close boom")),
            )
        self.db.close.assert_called_once_with()

    def test_normal_success_closes_tab_and_db_once(self):
        close_tab = Mock(return_value=True)
        count, _ = self.run_follow_ups(close_tab=close_tab)
        self.assertEqual(count, 1)
        close_tab.assert_called_once_with("conv-target")
        self.db.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
