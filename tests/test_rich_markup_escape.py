"""User-controlled text must not be parsed as Rich markup on the console.

Company names, job titles and generated replies can contain sequences such
as ``[/]`` or ``[/red]``; interpolating them unescaped into a styled
``console.print`` raises ``rich.errors.MarkupError`` and aborts the flow.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rich.console import Console

from bosshunter.db import get_db, insert_job, update_job_status

MARKUP_TEXT = "示例[/]公司[/red][bold]"


def _job(job_id: str) -> dict:
    return {
        "id": job_id,
        "title": f"工程师{MARKUP_TEXT}",
        "company": MARKUP_TEXT,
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


class NotifyMarkupEscapeTests(unittest.TestCase):
    def test_scorer_and_greeter_notify_treat_message_as_plain_text(self):
        from bosshunter.ai import greeter, scorer

        for module in (scorer, greeter):
            with self.subTest(module=module.__name__):
                buffer = io.StringIO()
                with patch.object(
                    module, "console", Console(file=buffer, width=200)
                ):
                    module._notify({}, f"已跳过 {MARKUP_TEXT}：失败[/]")
                self.assertIn(MARKUP_TEXT, buffer.getvalue())


class MonitorMarkupEscapeTests(unittest.TestCase):
    def test_company_title_and_reply_with_markup_do_not_abort_monitor(self):
        from bosshunter.executor import monitor

        messages = [
            {"sender": "me", "text": "您好，我对岗位很感兴趣。"},
            {"sender": "hr", "text": "方便介绍一下你的相关经验吗？"},
        ]
        conversation = {
            "_chat_target_id": "chat-target",
            "element_index": 0,
            "hr_name": "HR",
            "company": MARKUP_TEXT,
            "last_message": "方便介绍一下你的相关经验吗？",
        }

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "data" / "bosshunter.db"
            db = get_db(db_path)
            try:
                insert_job(db, _job("markup-job"))
                update_job_status(db, "markup-job", "replied")
            finally:
                db.close()

            buffer = io.StringIO()
            monitor._SHARED_MONITOR_TARGETS.add("chat-target")
            try:
                with patch.object(monitor, "get_db", side_effect=lambda: get_db(db_path)), \
                     patch.object(monitor, "console", Console(file=buffer, width=300)), \
                     patch.object(monitor, "_open_scanned_conversation", return_value="chat-target"), \
                     patch.object(monitor, "_wait_or_stop", return_value=False), \
                     patch.object(monitor, "evaluate", return_value=json.dumps(messages, ensure_ascii=False)), \
                     patch.object(monitor, "_generate_auto_reply", return_value=f"回复{MARKUP_TEXT}"), \
                     patch.object(monitor, "_browser_close_tab"):
                    action = monitor._handle_conversation(
                        _job("markup-job") | {"status": "replied"},
                        {"monitor": {"auto_reply_hr_questions": False}},
                        conversation,
                    )
            finally:
                monitor._SHARED_MONITOR_TARGETS.discard("chat-target")

        self.assertEqual(action, "reply_pending")
        self.assertIn(MARKUP_TEXT, buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
