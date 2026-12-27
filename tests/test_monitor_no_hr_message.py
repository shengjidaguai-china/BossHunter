import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db, insert_job, update_job_status
from bosshunter.executor import monitor


class MonitorNoHrMessageTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "test.db"
        self.job = {"id": "job-1", "company": "Example", "title": "Engineer", "hr_name": "HR"}
        db = get_db(self.path)
        insert_job(db, self.job)
        update_job_status(db, "job-1", "sent")
        db.close()
        self.stack.enter_context(patch.object(monitor, "get_db", side_effect=lambda: get_db(self.path)))
        for name, value in [
            ("_open_conversation", "tab"),
            ("_open_scanned_conversation", None),
            ("_wait_or_stop", False),
            ("close_tab", True),
        ]:
            self.stack.enter_context(patch.object(monitor, name, return_value=value))
        self.generate = self.stack.enter_context(
            patch.object(monitor, "_generate_auto_reply", return_value="不应发送的回复")
        )
        self.send = self.stack.enter_context(
            patch.object(monitor, "_send_message_in_chat", return_value=True)
        )

    def handle(self, messages):
        with patch.object(monitor, "evaluate", return_value=json.dumps(messages, ensure_ascii=False)):
            return monitor._handle_conversation(
                self.job,
                {"monitor": {"auto_reply_hr_questions": True}},
                {"last_message": "未知预览", "last_direction": "unknown", "has_unread": True},
            )

    def test_no_hr_message_after_last_reply_never_generates_or_sends(self):
        cases = [
            ([], "skipped_no_new_hr_message"),
            ([{"sender": "system", "text": "您正在与Boss HR沟通"}], "skipped_no_new_hr_message"),
            ([{"sender": "unknown", "text": "方向无法确认的预览气泡"}], "skipped_no_new_hr_message"),
            # Already covered by the manual-reply sync path; it must not send either.
            ([
                {"sender": "me", "text": "您好，我对岗位感兴趣。"},
                {"sender": "system", "text": "新岗位速递：为你推荐新岗位"},
            ], "skipped_user_replied"),
        ]
        for messages, expected in cases:
            with self.subTest(messages=messages):
                self.assertEqual(self.handle(messages), expected)

        self.generate.assert_not_called()
        self.send.assert_not_called()
        db = get_db(self.path)
        try:
            status = db.execute("SELECT status FROM jobs WHERE id = 'job-1'").fetchone()[0]
            actions = [row[0] for row in db.execute("SELECT action FROM history WHERE job_id = 'job-1'")]
        finally:
            db.close()
        self.assertEqual(status, "sent")
        self.assertEqual(actions, [])

    def test_real_hr_message_still_generates_and_sends(self):
        action = self.handle([
            {"sender": "me", "text": "您好，我对岗位感兴趣。"},
            {"sender": "hr", "text": "方便介绍一下相关经验吗？"},
        ])

        self.assertEqual(action, "auto_replied")
        self.generate.assert_called_once()
        self.send.assert_called_once()


if __name__ == "__main__":
    unittest.main()
