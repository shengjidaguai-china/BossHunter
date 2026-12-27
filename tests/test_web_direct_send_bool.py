import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db, insert_job, update_job_greeting, update_job_status
from bosshunter.web import server
from bosshunter.web.tasks import WorkbenchTaskRunner


def _job(job_id):
    return {
        "id": job_id, "title": "Product Manager", "company": "Example",
        "salary": "20-30K", "city": "Shanghai", "experience": "1-3 years",
        "jd": "Build AI product features", "hr_name": "HR", "hr_title": "Recruiter",
        "hr_active": "", "company_size": "", "company_industry": "",
        "url": "https://example.com/job",
    }


def _request(json_body):
    captured = {}

    def start_response(status, headers, exc_info=None):
        captured["status"] = status

    raw = json.dumps(json_body).encode("utf-8")
    environ = {
        "REMOTE_ADDR": "127.0.0.1", "REQUEST_METHOD": "POST",
        "PATH_INFO": "/api/workbench/deliver", "QUERY_STRING": "",
        "SERVER_NAME": "127.0.0.1", "SERVER_PORT": "8686",
        "wsgi.version": (1, 0), "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(raw), "wsgi.errors": io.StringIO(),
        "wsgi.multithread": False, "wsgi.multiprocess": False, "wsgi.run_once": False,
        "CONTENT_LENGTH": str(len(raw)), "CONTENT_TYPE": "application/json",
    }
    body = b"".join(
        chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
        for chunk in server.app(environ, start_response)
    ).decode("utf-8")
    return captured["status"], body


class DirectSendBoolTest(unittest.TestCase):
    def test_string_false_is_not_direct_send(self):
        # error 状态无招呼语：直接发送走 missing_greeting，非直接发送走 not_ready
        for value in ("false", "off", 1, ["false"]):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                base_dir = Path(tmp)
                db = get_db(base_dir / "data" / "bosshunter.db")
                try:
                    insert_job(db, _job("error-job"))
                    update_job_status(db, "error-job", "error")
                finally:
                    db.close()
                server.set_base_dir(base_dir)
                status, body = _request({"job_ids": ["error-job"], "direct_send": value})
                self.assertTrue(status.startswith("409"), body)
                payload = json.loads(body)
                self.assertEqual(payload["missing_greeting_ids"], [], body)
                self.assertEqual(payload["not_ready_ids"], ["error-job"], body)

    def test_only_true_boolean_skips_greeting(self):
        for value, expected_skip in (("false", False), (True, True)):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                base_dir = Path(tmp)
                db = get_db(base_dir / "data" / "bosshunter.db")
                try:
                    insert_job(db, _job("ready-job"))
                    update_job_greeting(db, "ready-job", "已经确认的招呼语")
                    update_job_status(db, "ready-job", "ready")
                finally:
                    db.close()
                server.set_base_dir(base_dir)
                runner = WorkbenchTaskRunner()
                received = {}
                runner._executors["deliver"] = lambda _task, config: received.update(config)
                with patch.object(server, "task_runner", runner), \
                     patch.object(server, "_task_config",
                                  side_effect=lambda overrides=None: dict(overrides or {})), \
                     patch("bosshunter.web.tasks._deadline_from_config", return_value=None):
                    status, body = _request({"job_ids": ["ready-job"], "direct_send": value})
                    runner.wait(timeout=1)
                self.assertTrue(status.startswith("200"), body)
                self.assertEqual(bool(received.get("_workbench_skip_greeting")), expected_skip)


if __name__ == "__main__":
    unittest.main()
