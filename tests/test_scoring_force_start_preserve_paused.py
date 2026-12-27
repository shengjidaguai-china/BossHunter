"""A rejected force-start must not destroy a resumable paused scoring run."""

import io
import json
from threading import Event

import pytest
import yaml

from bosshunter import db as db_module
from bosshunter.scoring_run_store import create_scoring_run, get_scoring_run, update_scoring_run
from bosshunter.web import server
from bosshunter.web.tasks import WorkbenchTaskRunner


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
    (tmp_path / "resume.md").write_text("测试简历", encoding="utf-8")
    server.CONFIG_PATH.write_text(
        yaml.safe_dump({"profile": {"resume_path": str(tmp_path / "resume.md")}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "get_ai_api_key", lambda _: "offline-placeholder")
    runner = WorkbenchTaskRunner({"score": lambda task, config: None, "greet": lambda task, config: None})
    monkeypatch.setattr(server, "task_runner", runner)
    db_module.get_db(path).close()
    yield path, runner
    runner.wait(timeout=5)


def _paused_run(path, run_id="paused-1"):
    create_scoring_run(path, run_id=run_id, options={}, job_ids=["remaining-1"])
    update_scoring_run(path, run_id, status="paused", pause_reason="等待恢复")


def test_force_start_with_no_eligible_jobs_preserves_paused_run(runtime):
    path, _runner = runtime
    _paused_run(path)
    status, _payload = _post("/api/scoring/start", {"force": True})
    assert status == 400
    run = get_scoring_run(path, "paused-1")
    assert run["status"] == "paused"
    assert run["remaining_job_ids"] == ["remaining-1"]


def test_force_start_while_another_task_active_preserves_paused_run(runtime):
    path, runner = runtime
    _paused_run(path)
    db = db_module.get_db(path)
    try:
        db.execute(
            "INSERT INTO jobs(id,title,company,jd,status,score) VALUES ('j1','t','c','jd','pending',80)"
        )
        db.commit()
    finally:
        db.close()
    entered, release = Event(), Event()
    runner._executors["greet"] = lambda task, config: (entered.set(), release.wait(5))
    runner.start("greet", {})
    try:
        assert entered.wait(2)
        status, _payload = _post("/api/scoring/start", {"force": True})
        assert status == 409
        run = get_scoring_run(path, "paused-1")
        assert run["status"] == "paused"
        assert run["remaining_job_ids"] == ["remaining-1"]
    finally:
        release.set()
        runner.wait(timeout=5)


def test_force_start_still_ends_paused_run_when_start_succeeds(runtime):
    path, runner = runtime
    _paused_run(path)
    db = db_module.get_db(path)
    try:
        db.execute(
            "INSERT INTO jobs(id,title,company,jd,status,score) VALUES ('j1','t','c','jd','pending',80)"
        )
        db.commit()
    finally:
        db.close()
    status, payload = _post("/api/scoring/start", {"force": True})
    assert status == 200, payload
    runner.wait(timeout=5)
    assert get_scoring_run(path, "paused-1")["status"] == "stopped"
