"""CLI dashboard history panel must label every backend action in Chinese."""

import unittest

from bosshunter.tracker.status import HISTORY_ACTION_LABELS, _build_history_panel


# Actions actually written to the history table by the backend modules.
BACKEND_HISTORY_ACTIONS = [
    "agent_evaluated",
    "approved",
    "auto_replied",
    "error",
    "greeting_edited",
    "greeting_failed",
    "greeting_selected",
    "hr_reply_detected",
    "manual_sent",
    "needs_resume",
    "outreach_resume_edited",
    "outreach_resume_reviewed",
    "rejected",
    "reply_dismissed",
    "reply_pending",
    "replied",
    "restored",
    "resume_failed",
    "resume_failed_dismissed",
    "resume_sent",
    "scrape",
    "scored",
    "score_failed",
    "sent",
    "skipped",
    "soft_deleted",
    "status_changed",
    "filtered",
    "ready",
    "follow_up_sent",
]


class HistoryActionLabelTests(unittest.TestCase):
    def test_every_backend_action_has_a_chinese_label(self):
        for action in BACKEND_HISTORY_ACTIONS:
            with self.subTest(action=action):
                label = HISTORY_ACTION_LABELS.get(action)
                self.assertIsNotNone(label, f"missing label for {action}")
                self.assertIn("[", label, f"rich markup expected for {action}")
                self.assertRegex(label, r"[一-鿿]", f"no Chinese text for {action}")

    def test_panel_renders_chinese_instead_of_raw_codes(self):
        history = [
            {"created_at": "2026-12-25 08:30:00", "action": "replied",
             "company": "示例公司", "title": "测试岗位"},
            {"created_at": "2026-12-25 08:31:00", "action": "needs_resume",
             "company": "另一公司", "title": "另一个岗位"},
        ]
        text = str(_build_history_panel(history).renderable)
        self.assertIn("回复", text)
        self.assertIn("待手动发简历", text)
        self.assertNotIn("replied →", text)
        self.assertNotIn("needs_resume →", text)

    def test_unknown_action_falls_back_to_the_raw_code(self):
        history = [{"created_at": "2026-12-25 08:30:00", "action": "future_action",
                    "company": "公司", "title": "岗位"}]
        text = str(_build_history_panel(history).renderable)
        self.assertIn("future_action", text)


if __name__ == "__main__":
    unittest.main()
