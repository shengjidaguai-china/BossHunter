import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db, insert_job, update_job_greeting, update_job_status
from bosshunter.web import server


def _job(job_id):
    return {
        "id": job_id,
        "title": "Product Manager",
        "company": "Example",
        "salary": "20-30K",
        "city": "Shanghai",
        "experience": "1-3 years",
        "jd": "Build AI product features",
        "hr_name": "HR",
        "hr_title": "Recruiter",
        "hr_active": "",
        "company_size": "",
        "company_industry": "",
        "url": "https://example.com/job",
    }


class WorkbenchJobIdsElementTypeTests(unittest.TestCase):
    def setUp(self):
        self.original_base_dir = server.BASE_DIR

    def tearDown(self):
        server.set_base_dir(self.original_base_dir)

    def _request(self, path, payload=None, raw_body=None):
        body = raw_body if raw_body is not None else json.dumps(payload).encode("utf-8")
        status_headers = {}

        def start_response(status, headers, exc_info=None):
            status_headers["status"] = status

        environ = {
            "REMOTE_ADDR": "127.0.0.1",
            "REQUEST_METHOD": "POST",
            "PATH_INFO": path,
            "QUERY_STRING": "",
            "CONTENT_LENGTH": str(len(body)),
            "CONTENT_TYPE": "application/json",
            "SERVER_NAME": "127.0.0.1",
            "SERVER_PORT": "8686",
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(body),
            "wsgi.errors": io.StringIO(),
            "wsgi.multithread": False,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
        }
        response_iter = server.app(environ, start_response)
        try:
            response_body = b"".join(
                chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
                for chunk in response_iter
            ).decode("utf-8")
        finally:
            close = getattr(response_iter, "close", None)
            if close:
                close()
        return status_headers["status"], response_body

    def test_non_string_job_id_elements_return_400_without_mutation(self):
        routes = [
            ("/api/workbench/deliver", {"direct_send": True}),
            ("/api/workbench/reject", {}),
            ("/api/workbench/greetings", {}),
        ]
        bad_elements = [1, 1.0, True, None, ["1"], {"id": "1"}]
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            db_path = base_dir / "data" / "bosshunter.db"
            db = get_db(db_path)
            try:
                insert_job(db, _job("1"))
                update_job_greeting(db, "1", "您好，想了解一下这个岗位")
                update_job_status(db, "1", "ready")
            finally:
                db.close()
            server.set_base_dir(base_dir)

            with patch.object(
                server.task_runner, "start", return_value={"id": "task-1", "status": "running"}
            ) as start, patch(
                "bosshunter.ai.greeter.greeting_config_error", return_value=None
            ):
                for path, extra in routes:
                    for element in bad_elements:
                        with self.subTest(path=path, element=repr(element)):
                            # Reset in case a coerced element mutated the job.
                            db = get_db(db_path)
                            try:
                                update_job_status(db, "1", "ready")
                            finally:
                                db.close()
                            start.reset_mock()

                            status, body = self._request(
                                path, {"job_ids": [element], **extra}
                            )

                            self.assertTrue(status.startswith("400"), body)
                            self.assertIn("字符串", json.loads(body)["error"])
                            start.assert_not_called()
                            db = get_db(db_path)
                            try:
                                row = db.execute(
                                    "SELECT status FROM jobs WHERE id = '1'"
                                ).fetchone()
                            finally:
                                db.close()
                            self.assertEqual(row["status"], "ready")

                    # An integer beyond Python's int<->str digit limit must
                    # not turn into a 500 either.
                    with self.subTest(path=path, element="huge-int"):
                        raw = (
                            b'{"job_ids": [1' + b"0" * 5000 + b"], "
                            b'"direct_send": true}'
                        )
                        status, body = self._request(path, raw_body=raw)
                        self.assertTrue(status.startswith("400"), body)
                        start.assert_not_called()

    def test_string_job_ids_still_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            db = get_db(base_dir / "data" / "bosshunter.db")
            try:
                insert_job(db, _job("1"))
                update_job_status(db, "1", "ready")
            finally:
                db.close()
            server.set_base_dir(base_dir)

            status, body = self._request(
                "/api/workbench/reject", {"job_ids": ["1"]}
            )
            self.assertTrue(status.startswith("200"), body)
            self.assertEqual(json.loads(body), {"success": True, "count": 1})


if __name__ == "__main__":
    unittest.main()
