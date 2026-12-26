import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db, insert_job, update_job_status
from bosshunter.executor import monitor


class MonitorStatusWriteGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        db = get_db(self.path)
        insert_job(db, {"id": "job", "company": "Example", "title": "Engineer", "hr_name": "HR"})
        db.close()

    def set_status(self, status):
        db = get_db(self.path)
        update_job_status(db, "job", status)
        db.close()

    def status(self):
        db = get_db(self.path)
        try:
            return db.execute("SELECT status FROM jobs WHERE id = 'job'").fetchone()[0]
        finally:
            db.close()

    def record(self, status, allowed_from):
        db = get_db(self.path)
        try:
            return monitor._record_monitor_status(db, "job", status, allowed_from)
        finally:
            db.close()

    def test_replied_only_advances_from_sent(self):
        self.set_status("sent")
        self.assertTrue(self.record("replied", ("sent",)))
        self.assertEqual(self.status(), "replied")

        # A manual decision made after the scan snapshot must survive.
        self.set_status("skipped")
        self.assertFalse(self.record("replied", ("sent",)))
        self.assertEqual(self.status(), "skipped")

        # A concurrent advance must not be reverted either.
        self.set_status("resume_sent")
        self.assertFalse(self.record("replied", ("sent",)))
        self.assertEqual(self.status(), "resume_sent")

    def test_rejected_advances_from_tracked_but_not_manual(self):
        tracked = ("sent", "replied", "resume_sent", "follow_up_sent", "needs_resume")
        for current in tracked:
            with self.subTest(current=current):
                self.set_status(current)
                self.assertTrue(self.record("rejected", tracked))
                self.assertEqual(self.status(), "rejected")
        for current in ("ready", "skipped", "filtered"):
            with self.subTest(current=current):
                self.set_status(current)
                self.assertFalse(self.record("rejected", tracked))
                self.assertEqual(self.status(), current)

    def test_needs_resume_does_not_revert_resume_sent_or_manual(self):
        allowed = ("sent", "replied", "follow_up_sent", "needs_resume")
        self.set_status("replied")
        self.assertTrue(self.record("needs_resume", allowed))
        self.assertEqual(self.status(), "needs_resume")

        self.set_status("resume_sent")
        self.assertFalse(self.record("needs_resume", allowed))
        self.assertEqual(self.status(), "resume_sent")

        self.set_status("skipped")
        self.assertFalse(self.record("needs_resume", allowed))
        self.assertEqual(self.status(), "skipped")

    def test_follow_up_only_advances_from_sent(self):
        self.set_status("sent")
        self.assertTrue(self.record("follow_up_sent", ("sent",)))
        self.assertEqual(self.status(), "follow_up_sent")

        self.set_status("replied")
        self.assertFalse(self.record("follow_up_sent", ("sent",)))
        self.assertEqual(self.status(), "replied")

    def test_deleted_job_is_not_written(self):
        self.set_status("sent")
        db = get_db(self.path)
        db.execute("UPDATE jobs SET deleted_at = CURRENT_TIMESTAMP WHERE id = 'job'")
        db.commit()
        db.close()
        self.assertFalse(self.record("replied", ("sent",)))
        self.assertEqual(self.status(), "sent")

    def test_external_reply_keeps_concurrent_manual_status_but_records_history(self):
        # Snapshot says "sent"; the user skipped the job meanwhile.
        self.set_status("skipped")
        job = {"id": "job", "company": "Example", "title": "Engineer", "status": "sent"}
        messages = [
            {"sender": "hr", "text": "可以发一份简历吗？"},
            {"sender": "me", "text": "好的，稍等。"},
        ]
        with patch.object(monitor, "get_db", side_effect=lambda: get_db(self.path)):
            self.assertTrue(monitor._record_external_user_reply(job, messages))
        self.assertEqual(self.status(), "skipped")
        db = get_db(self.path)
        try:
            actions = [r[0] for r in db.execute("SELECT action FROM history WHERE job_id = 'job'")]
        finally:
            db.close()
        self.assertIn("replied", actions)

    def test_external_reply_still_advances_sent_job(self):
        self.set_status("sent")
        job = {"id": "job", "company": "Example", "title": "Engineer", "status": "sent"}
        messages = [
            {"sender": "hr", "text": "可以明天面试吗？"},
            {"sender": "me", "text": "可以的。"},
        ]
        with patch.object(monitor, "get_db", side_effect=lambda: get_db(self.path)):
            self.assertTrue(monitor._record_external_user_reply(job, messages))
        self.assertEqual(self.status(), "replied")


if __name__ == "__main__":
    unittest.main()
