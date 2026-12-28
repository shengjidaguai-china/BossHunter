"""Sender status write-back must not overwrite concurrent status changes."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db, insert_job, update_job_greeting, update_job_status
from bosshunter.executor.sender import send_greetings


def _job(job_id: str) -> dict:
    return {
        "id": job_id,
        "title": "Engineer",
        "company": "Example",
        "salary": "10-20K",
        "city": "Beijing",
        "experience": "1-3 years",
        "jd": "Build product features",
        "hr_name": "HR",
        "hr_title": "Recruiter",
        "hr_active": "",
        "company_size": "",
        "company_industry": "",
        "url": "https://example.com/job",
    }


class SenderStatusWriteGuardTests(unittest.TestCase):
    def _run_send(self, result, flip_status=None):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "bosshunter.db"
            db = get_db(db_path)
            try:
                insert_job(db, _job("job-1"))
                update_job_status(db, "job-1", "ready")
                update_job_greeting(db, "job-1", "您好，我对这个岗位很感兴趣。")
            finally:
                db.close()

            def send_then_maybe_flip(job, greeting, cfg):
                if flip_status:
                    other = get_db(db_path)
                    try:
                        other.execute(
                            "UPDATE jobs SET status = ? WHERE id = ?",
                            (flip_status, job["id"]),
                        )
                        other.commit()
                    finally:
                        other.close()
                return result, None

            with patch("bosshunter.db.DB_PATH", db_path), \
                 patch("bosshunter.executor.sender.should_take_day_off", return_value=False), \
                 patch("bosshunter.executor.sender.SendWindowChecker.is_active", return_value=True), \
                 patch("bosshunter.executor.sender._send_greeting_once", side_effect=send_then_maybe_flip), \
                 patch("bosshunter.executor.sender.close_tab"):
                sent = send_greetings({"throttle": {"daily_limit": 10}}, force=True)

            db = get_db(db_path)
            try:
                row = db.execute(
                    "SELECT status, last_error FROM jobs WHERE id = 'job-1'"
                ).fetchone()
                history = [
                    r[0]
                    for r in db.execute(
                        "SELECT action FROM history WHERE job_id = 'job-1'"
                    ).fetchall()
                ]
            finally:
                db.close()
            return sent, row["status"], row["last_error"], history

    def test_success_does_not_overwrite_concurrent_replied_status(self):
        sent, status, _, history = self._run_send({"success": True}, flip_status="replied")
        self.assertEqual(sent, 1)
        self.assertEqual(status, "replied")
        self.assertIn("sent", history)

    def test_failure_does_not_overwrite_concurrent_rejected_status(self):
        sent, status, last_error, _ = self._run_send(
            {"success": False, "error": "boom", "skip_backoff": True},
            flip_status="rejected",
        )
        self.assertEqual(sent, 0)
        self.assertEqual(status, "rejected")
        self.assertEqual(last_error or "", "")

    def test_success_still_marks_sent_when_status_unchanged(self):
        sent, status, _, _ = self._run_send({"success": True})
        self.assertEqual(sent, 1)
        self.assertEqual(status, "sent")

    def test_failure_still_marks_error_when_status_unchanged(self):
        sent, status, last_error, _ = self._run_send(
            {"success": False, "error": "boom", "skip_backoff": True}
        )
        self.assertEqual(sent, 0)
        self.assertEqual(status, "error")
        self.assertIn("boom", last_error)


if __name__ == "__main__":
    unittest.main()
