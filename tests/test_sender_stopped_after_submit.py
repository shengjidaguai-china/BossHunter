"""Regression tests: stopping after submit must not leave the job retryable.

Once the greeting has been submitted, a stop request during delivery
verification leaves the outcome ambiguous. Returning the plain "stopped"
result made send_greetings break without any status/history writeback, so
the job stayed "ready" and a later run could send the greeting again.
"""

import tempfile
import unittest
from pathlib import Path
from threading import Event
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
        "greeting": "您好，我对这个岗位很感兴趣。",
    }


class StoppedAfterSubmitTests(unittest.TestCase):
    def _seed(self, db_path: Path, jobs: list[dict]) -> None:
        db = get_db(db_path)
        try:
            for job in jobs:
                insert_job(db, job)
                update_job_status(db, job["id"], "ready")
                update_job_greeting(db, job["id"], job["greeting"])
        finally:
            db.close()

    def _run_stopped_during_verification(self, *, first_contact: bool):
        jobs = [_job("stopped-after-submit"), _job("not-attempted")]
        stop_event = Event()

        def sleep_or_stop(seconds, event):
            # The 4s pause after clicking the chat button happens before any
            # submission; the 0.5s verification poll happens after it.
            if seconds == 0.5:
                stop_event.set()
                return True
            return False

        popup = (
            {"success": True, "action": "first_contact_submitted"}
            if first_contact
            else {"success": True, "popup": False}
        )
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "bosshunter.db"
            self._seed(db_path, jobs)
            config = {
                "_workbench_stop_event": stop_event,
                "throttle": {"daily_limit": 10, "browse_before_greet": False},
            }
            with patch("bosshunter.executor.sender.get_page_targets", return_value=[]), \
                 patch("bosshunter.executor.sender.new_tab", return_value="target-1") as new_tab, \
                 patch("bosshunter.executor.sender.evaluate", return_value='{"success": true}'), \
                 patch("bosshunter.executor.sender._click_chat_button", return_value={"success": True}), \
                 patch("bosshunter.executor.sender._handle_greet_popup", return_value=popup), \
                 patch(
                     "bosshunter.executor.sender._wait_for_chat_page",
                     return_value={"success": True, "target_id": "target-1"},
                 ), \
                 patch(
                     "bosshunter.executor.sender._message_delivery_state",
                     return_value="missing",
                 ), \
                 patch(
                     "bosshunter.executor.sender._submit_chat_message_background",
                     return_value={"success": True, "action": "chat_submitted_background"},
                 ) as submit, \
                 patch("bosshunter.executor.sender._sleep_or_stop", side_effect=sleep_or_stop), \
                 patch("bosshunter.executor.sender.close_tab") as close_tab:
                sent = send_greetings(config, force=True, db_path=db_path)

            db = get_db(db_path)
            try:
                rows = {
                    row["id"]: dict(row)
                    for row in db.execute("SELECT * FROM jobs").fetchall()
                }
                history = [
                    dict(row)
                    for row in db.execute(
                        "SELECT * FROM history WHERE job_id = 'stopped-after-submit'"
                    ).fetchall()
                ]
            finally:
                db.close()
            return sent, config["_workbench_send_report"], rows, history, new_tab, submit, close_tab

    def _assert_recorded_as_unverified(self, first_contact: bool):
        sent, report, rows, history, new_tab, submit, close_tab = (
            self._run_stopped_during_verification(first_contact=first_contact)
        )

        self.assertEqual(sent, 0)
        if not first_contact:
            submit.assert_called_once()
        # The submitted job must not stay "ready" for an automatic resend.
        self.assertEqual(rows["stopped-after-submit"]["status"], "error")
        self.assertEqual(
            rows["stopped-after-submit"]["last_error_code"],
            "send_stopped_unverified",
        )
        self.assertEqual([row["action"] for row in history], ["error"])
        # The stop request still ends the batch before the next job.
        self.assertEqual(rows["not-attempted"]["status"], "ready")
        self.assertEqual(new_tab.call_count, 1)
        self.assertEqual(report["attempted_count"], 1)
        self.assertEqual(report["failed_count"], 1)
        self.assertEqual(report["stop_reason"], "stopped")
        close_tab.assert_called_once_with("target-1")

    def test_stop_during_delivery_verification_records_unverified_send(self):
        self._assert_recorded_as_unverified(first_contact=False)

    def test_stop_during_first_contact_verification_records_unverified_send(self):
        self._assert_recorded_as_unverified(first_contact=True)


if __name__ == "__main__":
    unittest.main()
