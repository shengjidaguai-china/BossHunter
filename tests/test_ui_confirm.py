"""Interactive confirmation flow: approvals, skips and greeting edits."""

from unittest.mock import patch

import pytest

from bosshunter import db as job_db
from bosshunter.ui.confirm import show_confirmation


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "jobs.db"
    conn = job_db.get_db(path)
    conn.close()
    return path


def add_ready_job(conn, job_id, score=75, company="示例公司", title="测试岗位"):
    conn.execute(
        "INSERT INTO jobs (id, title, company, status, score) VALUES (?, ?, ?, 'ready', ?)",
        (job_id, title, company, score),
    )
    conn.commit()


def run_confirm(db_path, answers):
    """Drive show_confirmation with scripted Prompt answers on a temp DB."""
    prompts = iter(answers)
    with patch("bosshunter.ui.confirm.get_db", side_effect=lambda: job_db.get_db(db_path)), \
            patch("bosshunter.ui.confirm.Prompt.ask", side_effect=lambda *a, **k: next(prompts)), \
            patch("bosshunter.ui.confirm.console") as console:
        result = show_confirmation({})
    return result, console


def rows(db_path):
    conn = job_db.get_db(db_path)
    try:
        jobs = {r["id"]: dict(r) for r in conn.execute("SELECT id, status, greeting FROM jobs")}
        history = [dict(r) for r in conn.execute("SELECT job_id, action, detail FROM history ORDER BY id")]
        return jobs, history
    finally:
        conn.close()


def test_empty_list_returns_false_without_prompt(db_path):
    result, _ = run_confirm(db_path, [])
    assert result is False


def test_approve_all_marks_every_job_with_history(db_path):
    conn = job_db.get_db(db_path)
    add_ready_job(conn, "j1")
    add_ready_job(conn, "j2")
    conn.close()

    result, _ = run_confirm(db_path, ["a"])
    assert result is True
    jobs, history = rows(db_path)
    assert all(job["status"] == "approved" for job in jobs.values())
    assert [h["detail"] for h in history] == ["批量确认", "批量确认"]


def test_quit_leaves_jobs_untouched(db_path):
    conn = job_db.get_db(db_path)
    add_ready_job(conn, "j1")
    conn.close()

    result, _ = run_confirm(db_path, ["q"])
    assert result is False
    jobs, history = rows(db_path)
    assert jobs["j1"]["status"] == "ready"
    assert history == []


def test_individual_yes_and_no_flow(db_path):
    conn = job_db.get_db(db_path)
    add_ready_job(conn, "j1", score=85)
    add_ready_job(conn, "j2", score=40)
    conn.close()

    result, _ = run_confirm(db_path, ["s", "y", "n"])
    assert result is True
    jobs, history = rows(db_path)
    assert jobs["j1"]["status"] == "approved"
    assert jobs["j2"]["status"] == "skipped"
    assert [(h["job_id"], h["action"]) for h in history] == [
        ("j1", "approved"), ("j2", "skipped"),
    ]


def test_edit_writes_greeting_then_approves(db_path):
    conn = job_db.get_db(db_path)
    add_ready_job(conn, "j1")
    conn.close()

    result, _ = run_confirm(db_path, ["s", "e", "你好，看到贵司岗位很感兴趣"])
    assert result is True
    jobs, _ = rows(db_path)
    assert jobs["j1"]["status"] == "approved"
    assert jobs["j1"]["greeting"] == "你好，看到贵司岗位很感兴趣"


def test_empty_edit_still_approves(db_path):
    # Original semantics: skipping the text (empty input) keeps the job moving.
    conn = job_db.get_db(db_path)
    add_ready_job(conn, "j1")
    conn.close()

    result, _ = run_confirm(db_path, ["s", "e", ""])
    assert result is True
    jobs, _ = rows(db_path)
    assert jobs["j1"]["status"] == "approved"
    assert jobs["j1"]["greeting"] is None


def test_overlong_edit_is_rejected_without_writing_or_approving(db_path):
    # The whole project caps greetings at 300 chars (select_greeting in
    # db.py, greeter.py); the CLI edit path used to bypass that and write
    # the overlong text straight into the job row.
    conn = job_db.get_db(db_path)
    add_ready_job(conn, "j1")
    conn.close()

    result, console = run_confirm(db_path, ["s", "e", "长" * 301])
    jobs, history = rows(db_path)
    assert jobs["j1"]["status"] == "ready", "overlong edit must not approve the job"
    assert jobs["j1"]["greeting"] is None, "overlong edit must not be persisted"
    assert history == []
    assert result is False
    printed = " ".join(str(call) for call in console.print.call_args_list)
    assert "300" in printed


def test_score_rendering_extremes_do_not_crash(db_path):
    conn = job_db.get_db(db_path)
    add_ready_job(conn, "j1", score=0)
    add_ready_job(conn, "j2", score=100)
    conn.close()

    result, _ = run_confirm(db_path, ["q"])
    assert result is False
