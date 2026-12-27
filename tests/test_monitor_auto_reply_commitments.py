import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db, insert_job, update_job_status


def _job(job_id: str) -> dict:
    return {
        "id": job_id,
        "title": "AI运营",
        "company": "Example",
        "salary": "20-30K",
        "city": "北京",
        "experience": "1-3年",
        "jd": "负责AI内容运营",
        "hr_name": "HR",
        "hr_title": "招聘者",
        "hr_active": "",
        "company_size": "",
        "company_industry": "",
        "url": "https://example.com/job",
    }


class MonitorAutoReplyCommitmentTests(unittest.TestCase):
    def _run(self, job_id, hr_text, reply):
        from bosshunter.executor import monitor

        messages = [
            {"sender": "me", "text": "您好，我对这个岗位很感兴趣。"},
            {"sender": "hr", "text": hr_text},
        ]
        config = {"monitor": {"auto_reply_hr_questions": True}}
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "data" / "bosshunter.db"
            db = get_db(db_path)
            try:
                insert_job(db, _job(job_id))
                update_job_status(db, job_id, "replied")
            finally:
                db.close()

            def open_db():
                return get_db(db_path)

            with patch.object(monitor, "get_db", side_effect=open_db), \
                 patch.object(monitor, "_open_conversation", return_value="target-1"), \
                 patch.object(monitor, "_wait_or_stop", return_value=False), \
                 patch.object(monitor, "evaluate", return_value=json.dumps(messages, ensure_ascii=False)), \
                 patch.object(monitor, "close_tab"), \
                 patch.object(monitor, "_generate_auto_reply", return_value=reply), \
                 patch.object(monitor, "_send_message_in_chat", return_value=True) as send_message:
                action = monitor._handle_conversation(
                    _job(job_id) | {"status": "replied"}, config,
                )

            verify_db = get_db(db_path)
            try:
                actions = [row[0] for row in verify_db.execute(
                    "SELECT action FROM history WHERE job_id = ? ORDER BY id", (job_id,),
                )]
            finally:
                verify_db.close()
        return action, actions, send_message

    def test_commitment_topics_are_held_for_manual_confirmation(self):
        cases = [
            ("salary", "你的期望薪资是多少？", "我期望月薪15K，这个可以接受。"),
            ("start-date", "你最快什么时候能到岗？", "我下周一就可以到岗。"),
            ("interview-time", "明天上午10点安排面试，方便吗？", "方便的，我会准时参加。"),
            # AI volunteers a commitment even though HR only asked about experience.
            ("volunteered", "方便介绍一下你的相关经验吗？",
             "我做过相关项目，期望月薪15K，下周一能到岗。"),
        ]
        for job_id, hr_text, reply in cases:
            with self.subTest(job_id=job_id):
                action, actions, send_message = self._run(job_id, hr_text, reply)
                self.assertEqual(action, "reply_pending")
                send_message.assert_not_called()
                self.assertIn("reply_pending", actions)
                self.assertNotIn("auto_replied", actions)

    def test_ordinary_experience_reply_is_still_auto_sent(self):
        action, actions, send_message = self._run(
            "ordinary",
            "方便介绍一下你的相关经验吗？",
            "我最近做过一个内容增长项目，负责选题和数据复盘。",
        )
        self.assertEqual(action, "auto_replied")
        send_message.assert_called_once()
        self.assertIn("auto_replied", actions)


if __name__ == "__main__":
    unittest.main()
