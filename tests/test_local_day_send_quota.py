"""Guard the daily send quota against UTC/local business-day drift."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import count_today_sent, get_db, insert_job, update_job_greeting, update_job_status
from bosshunter.executor import recontact, sender
from bosshunter.web import server

UTC_PLUS_8 = timezone(timedelta(hours=8))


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


def _insert_history_at(conn, job_id: str, action: str, utc_timestamp: str) -> None:
    conn.execute(
        "INSERT INTO history (job_id, action, detail, created_at) VALUES (?, ?, ?, ?)",
        (job_id, action, "", utc_timestamp),
    )
    conn.commit()


class LocalDaySendQuotaTests(unittest.TestCase):
    def test_count_today_sent_uses_beijing_business_day(self):
        # Local 2026-12-25 00:00 in UTC+8 is 2026-12-24 16:00 UTC,
        # so a send at local 00:00 belongs to UTC yesterday.
        now = datetime(2026, 12, 25, 3, 0, tzinfo=UTC_PLUS_8)
        with tempfile.TemporaryDirectory() as tmp:
            db = get_db(Path(tmp) / "bosshunter.db")
            try:
                insert_job(db, _job("local-midnight"))
                insert_job(db, _job("local-yesterday"))
                _insert_history_at(db, "local-midnight", "sent", "2026-12-24 16:00:00")
                _insert_history_at(db, "local-yesterday", "sent", "2026-12-24 15:59:59")
                self.assertEqual(count_today_sent(db, now=now), 1)
            finally:
                db.close()

    def test_count_today_sent_includes_follow_up_sent_excludes_manual_sent(self):
        now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC_PLUS_8)
        with tempfile.TemporaryDirectory() as tmp:
            db = get_db(Path(tmp) / "bosshunter.db")
            try:
                for job_id in ("auto", "recontact", "manual"):
                    insert_job(db, _job(job_id))
                _insert_history_at(db, "auto", "sent", "2026-12-25 03:00:00")
                _insert_history_at(db, "recontact", "follow_up_sent", "2026-12-25 04:00:00")
                _insert_history_at(db, "manual", "manual_sent", "2026-12-25 05:00:00")
                self.assertEqual(count_today_sent(db, now=now), 2)
            finally:
                db.close()

    def test_send_greetings_uses_shared_business_day_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "bosshunter.db"
            db = get_db(db_path)
            try:
                for index in range(3):
                    job = _job(f"job-{index}")
                    insert_job(db, job)
                    update_job_status(db, job["id"], "ready")
                    update_job_greeting(db, job["id"], "您好，我对这个岗位很感兴趣。")
            finally:
                db.close()

            config = {
                "throttle": {"daily_limit": 3, "interval_min": 0, "interval_max": 0},
            }
            with patch("bosshunter.db.DB_PATH", db_path), \
                 patch("bosshunter.executor.sender.count_today_sent", return_value=2) as counter, \
                 patch("bosshunter.executor.sender.should_take_day_off", return_value=False), \
                 patch("bosshunter.executor.sender.SendWindowChecker.is_active", return_value=True), \
                 patch("bosshunter.executor.sender._send_greeting_once", return_value=({"success": True}, None)):
                sent = sender.send_greetings(config, force=True)

        self.assertEqual(counter.call_count, 2)  # once before the loop, once inside
        report = config["_workbench_send_report"]
        self.assertEqual(sent, 1)
        self.assertEqual(report["already_sent"], 2)
        self.assertEqual(report["remaining_quota"], 1)
        self.assertEqual(report["quota_deferred_count"], 2)
        self.assertEqual(report["stop_reason"], "daily_limit")

    def test_workbench_send_quota_uses_shared_business_day_quota(self):
        original_base_dir = server.BASE_DIR
        with tempfile.TemporaryDirectory() as tmp:
            server.set_base_dir(Path(tmp))
            try:
                with patch.object(server, "count_today_sent", return_value=2) as counter, \
                     patch.object(server, "load_config", return_value={"throttle": {"daily_limit": 30}}):
                    body = server.api_workbench()
            finally:
                server.set_base_dir(original_base_dir)

        counter.assert_called_once()
        self.assertEqual(json.loads(body)["send_quota"], {
            "daily_limit": 30,
            "sent": 2,
            "remaining": 28,
            "exhausted": False,
        })

    def test_send_greetings_rechecks_quota_inside_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "bosshunter.db"
            db = get_db(db_path)
            try:
                for index in range(3):
                    job = _job(f"job-{index}")
                    insert_job(db, job)
                    update_job_status(db, job["id"], "ready")
                    update_job_greeting(db, job["id"], "您好，我对这个岗位很感兴趣。")
            finally:
                db.close()

            config = {
                "throttle": {"daily_limit": 3, "interval_min": 0, "interval_max": 0},
            }
            # 0 before the loop, 0 before job-0, 3 before job-1 (another process
            # exhausted the shared daily quota while this loop was running).
            with patch("bosshunter.db.DB_PATH", db_path), \
                 patch("bosshunter.executor.sender.count_today_sent", side_effect=[0, 0, 3]) as counter, \
                 patch("bosshunter.executor.sender.should_take_day_off", return_value=False), \
                 patch("bosshunter.executor.sender.SendWindowChecker.is_active", return_value=True), \
                 patch("bosshunter.executor.sender._send_greeting_once", return_value=({"success": True}, None)) as send:
                sent = sender.send_greetings(config, force=True)

        self.assertEqual(counter.call_count, 3)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(sent, 1)
        report = config["_workbench_send_report"]
        self.assertEqual(report["stop_reason"], "daily_limit")
        self.assertEqual(report["already_sent"], 3)
        self.assertEqual(report["remaining_quota"], 0)
        self.assertEqual(report["quota_deferred_count"], 2)

    def test_recontact_uses_shared_business_day_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "bosshunter.db"
            db = get_db(db_path)
            try:
                insert_job(db, _job("quota"))
                update_job_status(db, db.execute("SELECT id FROM jobs").fetchone()[0], "sent")
                _insert_history_at(db, "quota", "sent", "2026-12-24 16:00:00")
            finally:
                db.close()

            config = {
                "_recontact_job_ids": ["quota"],
                "_recontact_min_hours": 48,
                "_recontact_greeting": "您好，想跟进一下岗位进展。",
                "throttle": {"daily_limit": 1, "interval_min": 0, "interval_max": 0, "send_windows": []},
            }
            with patch("bosshunter.db.DB_PATH", db_path), \
                 patch.object(recontact, "count_today_sent", return_value=1) as counter, \
                 patch.object(recontact, "should_take_day_off", return_value=False):
                report = recontact.send_recontacts(config, db_path=db_path)

        counter.assert_called_once()
        self.assertEqual(report["stop_reason"], "daily_limit")
        self.assertEqual(report["deferred"], 1)
        self.assertEqual(report["sent"], 0)


if __name__ == "__main__":
    unittest.main()
