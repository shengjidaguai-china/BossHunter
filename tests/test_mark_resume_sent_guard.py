"""mark-resume-sent must only run from the needs_resume todo state.

The dashboard button lives in the "HR 简历待办" list, which only contains
``needs_resume`` jobs. The endpoint used to accept any status (a ``ready``
job that was never greeted could be marked resume-sent), wrote a duplicate
history row on every repeat call, and ran without the job mutation lock or
the active-task check the other job mutations use.
"""

import io
import json
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from bosshunter.db import get_db, insert_job
from bosshunter.web import server


class MarkResumeSentGuardTests(TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base_dir = Path(self._tmp.name)
        self.db_path = self.base_dir / "data" / "bosshunter.db"
        server.set_base_dir(self.base_dir)

    @staticmethod
    def _request(job_id: str):
        raw = b"{}"
        result = {}

        def start_response(status, headers, exc_info=None):
            result["status"] = status

        environ = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": f"/api/jobs/{job_id}/mark-resume-sent",
            "QUERY_STRING": "",
            "CONTENT_LENGTH": str(len(raw)),
            "CONTENT_TYPE": "application/json",
            "SERVER_NAME": "127.0.0.1",
            "SERVER_PORT": "8686",
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(raw),
            "wsgi.errors": io.StringIO(),
            "wsgi.multithread": False,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
        }
        payload = b"".join(
            chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
            for chunk in server.app(environ, start_response)
        ).decode("utf-8")
        return result["status"], json.loads(payload)

    def _insert_job(self, job_id: str, status: str):
        db = get_db(self.db_path)
        try:
            insert_job(db, {
                "id": job_id,
                "title": "算法工程师",
                "company": "示例公司",
                "jd": "JD",
                "url": f"https://www.zhipin.com/job_detail/{job_id}.html",
            })
            db.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))
            db.commit()
        finally:
            db.close()

    def _job_state(self, job_id: str):
        db = get_db(self.db_path)
        try:
            status = db.execute(
                "SELECT status FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()["status"]
            history = db.execute(
                "SELECT COUNT(*) AS cnt FROM history "
                "WHERE job_id = ? AND action = 'resume_sent'",
                (job_id,),
            ).fetchone()["cnt"]
            return status, history
        finally:
            db.close()

    def _mark(self, job_id: str):
        with mock.patch.object(
            server.task_runner, "status", return_value={"active": None}
        ):
            return self._request(job_id)

    def test_needs_resume_job_is_marked_once(self):
        self._insert_job("job-1", "needs_resume")
        status, payload = self._mark("job-1")
        self.assertTrue(status.startswith("200"), payload)
        self.assertEqual(payload, {"success": True})
        self.assertEqual(self._job_state("job-1"), ("resume_sent", 1))

    def test_repeat_mark_is_idempotent_without_duplicate_history(self):
        self._insert_job("job-1", "needs_resume")
        self._mark("job-1")
        status, payload = self._mark("job-1")
        self.assertTrue(status.startswith("200"), payload)
        self.assertEqual(payload, {"success": True, "already_marked": True})
        self.assertEqual(self._job_state("job-1"), ("resume_sent", 1))

    def test_other_statuses_are_rejected_without_changes(self):
        for index, job_status in enumerate(
            ("ready", "pending", "approved", "sent", "replied", "rejected")
        ):
            job_id = f"job-{index}"
            with self.subTest(status=job_status):
                self._insert_job(job_id, job_status)
                status, payload = self._mark(job_id)
                self.assertTrue(status.startswith("409"), payload)
                self.assertEqual(payload["code"], "resume_sent_status_blocked")
                self.assertEqual(self._job_state(job_id), (job_status, 0))

    def test_active_background_task_blocks_marking(self):
        self._insert_job("job-1", "needs_resume")
        with mock.patch.object(
            server.task_runner,
            "status",
            return_value={"active": {"id": "task-1", "label": "监测"}},
        ):
            status, payload = self._request("job-1")
        self.assertTrue(status.startswith("409"), payload)
        self.assertEqual(payload["code"], "active_task_conflict")
        self.assertEqual(self._job_state("job-1"), ("needs_resume", 0))

    def test_missing_job_is_404(self):
        status, payload = self._mark("no-such-job")
        self.assertTrue(status.startswith("404"), payload)
