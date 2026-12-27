"""Outreach-resume review may only confirm the exact needs_review draft."""

import io
import json

import pytest

from bosshunter import db as db_module
from bosshunter.web import server


def _post(path, body):
    encoded = json.dumps(body).encode()
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "SERVER_NAME": "127.0.0.1",
        "SERVER_PORT": "8686",
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(encoded),
        "wsgi.errors": io.StringIO(),
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
        "CONTENT_LENGTH": str(len(encoded)),
        "CONTENT_TYPE": "application/json",
        "REMOTE_ADDR": "127.0.0.1",
        "HTTP_HOST": "127.0.0.1:8686",
    }
    result = {}
    response = server.app(environ, lambda status, headers, exc=None: result.update(status=int(status.split()[0])))
    try:
        payload = json.loads(b"".join(v.encode() if isinstance(v, str) else v for v in response))
    finally:
        if hasattr(response, "close"):
            response.close()
    return result["status"], payload


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for name, value in {
        "BASE_DIR": tmp_path,
        "DATA_DIR": tmp_path / "data",
        "RESUME_DIR": tmp_path / "data/resumes",
        "CONFIG_PATH": tmp_path / "config.yaml",
    }.items():
        monkeypatch.setattr(server, name, value)
    path = tmp_path / "data/bosshunter.db"
    monkeypatch.setattr(db_module, "DB_PATH", path)
    db_module.get_db(path).close()
    image = tmp_path / "resume.png"
    image.write_bytes(b"png")
    return path, image


def _seed(path, job_id, status, image):
    db = db_module.get_db(path)
    try:
        db.execute(
            "INSERT INTO jobs(id,title,company,status,resume_image_path,resume_review_status)"
            " VALUES (?,?,?,'needs_resume',?,?)",
            (job_id, "t", "c", str(image), status),
        )
        db.commit()
    finally:
        db.close()


def _review_state(path, job_id):
    db = db_module.get_db(path)
    try:
        row = db.execute(
            "SELECT resume_review_status, resume_reviewed_at FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        history = db.execute(
            "SELECT COUNT(*) FROM history WHERE job_id = ? AND action = 'outreach_resume_reviewed'",
            (job_id,),
        ).fetchone()[0]
        return row[0], row[1], history
    finally:
        db.close()


@pytest.mark.parametrize("status", ["missing", "render_error"])
def test_review_rejects_draft_not_awaiting_review(runtime, status):
    path, image = runtime
    _seed(path, "j1", status, image)
    code, _payload = _post("/api/jobs/j1/outreach-resume/review", {"confirmed": True})
    assert code == 409
    assert _review_state(path, "j1") == (status, None, 0)


def test_review_confirms_needs_review_draft_once(runtime):
    path, image = runtime
    _seed(path, "j1", "needs_review", image)
    code, payload = _post("/api/jobs/j1/outreach-resume/review", {"confirmed": True})
    assert code == 200 and payload["status"] == "ready"
    state, reviewed_at, history = _review_state(path, "j1")
    assert state == "ready" and reviewed_at and history == 1

    # A repeat confirmation is idempotent: no new timestamp or history row.
    code, payload = _post("/api/jobs/j1/outreach-resume/review", {"confirmed": True})
    assert code == 200 and payload.get("already_reviewed") is True
    assert _review_state(path, "j1") == ("ready", reviewed_at, 1)


def test_review_rejects_non_object_body(runtime):
    path, image = runtime
    _seed(path, "j1", "needs_review", image)
    code, _payload = _post("/api/jobs/j1/outreach-resume/review", ["confirmed"])
    assert code == 400
    assert _review_state(path, "j1")[0] == "needs_review"
