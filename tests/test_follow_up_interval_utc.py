"""Guard the follow-up interval against local-clock vs UTC database drift."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db, insert_job
from bosshunter.executor import monitor


def _job(job_id: str) -> dict:
    return {
        "id": job_id,
        "title": "Engineer",
        "company": "Example",
        "salary": "10-20K",
        "city": "Beijing",
        "experience": "1-3 years",
        "jd": "Build product features",
        "url": "https://example.com/job",
    }


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class FollowUpIntervalTests(unittest.TestCase):
    def _run_follow_ups(self, jobs: list[tuple[str, str]], config: dict) -> tuple[int, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            db = get_db(Path(tmp) / "bosshunter.db")
            try:
                for job_id, updated_at in jobs:
                    insert_job(db, _job(job_id))
                    db.execute(
                        "UPDATE jobs SET status = 'sent', updated_at = ? WHERE id = ?",
                        (updated_at, job_id),
                    )
                db.commit()
                sent_to: list[str] = []
                with patch.object(monitor, "get_db", return_value=db), \
                     patch.object(monitor, "_has_follow_up_history", return_value=False), \
                     patch.object(monitor, "_generate_follow_up", return_value="您好，想跟进一下岗位进展。"), \
                     patch.object(monitor, "_open_conversation", side_effect=lambda job, cfg: job["id"]), \
                     patch.object(monitor, "_wait_or_stop", return_value=False), \
                     patch.object(monitor, "_send_message_in_chat", side_effect=lambda target, msg, cfg: sent_to.append(target) or True), \
                     patch.object(monitor, "close_tab", return_value=True):
                    count = monitor._check_follow_ups(config, None)
                return count, sent_to
            finally:
                db.close()

    def test_utc_cutoff_does_not_follow_up_early_in_non_utc_timezone(self):
        # jobs.updated_at is UTC (SQLite CURRENT_TIMESTAMP). With interval_hours=48,
        # a job sent 46h ago must not be followed up yet even when the local clock
        # is UTC+8 (where a local-naive cutoff would be 8h ahead and wrongly match it).
        now = _utc_now_naive()
        jobs = [
            ("too-recent", (now - timedelta(hours=46)).strftime("%Y-%m-%d %H:%M:%S")),
            ("due", (now - timedelta(hours=50)).strftime("%Y-%m-%d %H:%M:%S")),
        ]
        config = {"follow_up": {"enabled": True, "interval_hours": 48, "skip_weekends": False}}

        count, sent_to = self._run_follow_ups(jobs, config)

        self.assertEqual(count, 1)
        self.assertEqual(sent_to, ["due"])

    def test_aware_iso_updated_at_is_normalized_to_utc(self):
        utc_plus_8 = timezone(timedelta(hours=8))
        now = _utc_now_naive()
        jobs = [
            ("too-recent", (now - timedelta(hours=46)).replace(tzinfo=timezone.utc).astimezone(utc_plus_8).isoformat()),
            ("due", (now - timedelta(hours=50)).replace(tzinfo=timezone.utc).astimezone(utc_plus_8).isoformat()),
        ]
        config = {"follow_up": {"enabled": True, "interval_hours": 48, "skip_weekends": False}}

        count, sent_to = self._run_follow_ups(jobs, config)

        self.assertEqual(count, 1)
        self.assertEqual(sent_to, ["due"])


if __name__ == "__main__":
    unittest.main()
