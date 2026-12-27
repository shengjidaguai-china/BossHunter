"""CLI confirmation must not overwrite a status advanced concurrently."""

from unittest.mock import patch

from bosshunter.db import get_db, insert_job, update_job_status
from bosshunter.ui import confirm


def _seed(db_path, job_id="job-1"):
    db = get_db(db_path)
    insert_job(db, {
        "id": job_id, "title": "Engineer", "company": "Example",
        "salary": "10-20K", "city": "北京", "experience": "1-3年",
        "jd": "Build", "url": f"https://example.com/{job_id}",
    })
    db.execute("UPDATE jobs SET status='ready', score=90, greeting='' WHERE id=?", (job_id,))
    db.commit()
    db.close()


def _state(db_path, job_id="job-1"):
    db = get_db(db_path)
    row = db.execute("SELECT status, greeting FROM jobs WHERE id=?", (job_id,)).fetchone()
    history = [r[0] for r in db.execute(
        "SELECT action FROM history WHERE job_id=? ORDER BY id", (job_id,))]
    db.close()
    return row["status"], row["greeting"], history


def test_approve_all_does_not_revert_concurrently_replied_job(tmp_path):
    db_path = tmp_path / "confirm.db"
    _seed(db_path)

    def answer(*_args, **_kwargs):
        # While the user reads the list, monitor advances the job.
        other = get_db(db_path)
        update_job_status(other, "job-1", "replied")
        other.close()
        return "a"

    with patch.object(confirm, "get_db", side_effect=lambda: get_db(db_path)), \
            patch.object(confirm.Prompt, "ask", side_effect=answer):
        result = confirm.show_confirmation({})

    assert result is False
    status, _greeting, history = _state(db_path)
    assert status == "replied"
    assert "approved" not in history


def test_approve_all_still_approves_unchanged_job(tmp_path):
    db_path = tmp_path / "confirm.db"
    _seed(db_path)
    with patch.object(confirm, "get_db", side_effect=lambda: get_db(db_path)), \
            patch.object(confirm.Prompt, "ask", return_value="a"):
        result = confirm.show_confirmation({})
    assert result is True
    status, _greeting, history = _state(db_path)
    assert status == "approved"
    assert history == ["approved"]


def test_individual_skip_does_not_overwrite_concurrently_sent_job(tmp_path):
    db_path = tmp_path / "confirm.db"
    _seed(db_path)
    answers = iter(["s", "n"])

    def answer(*_args, **_kwargs):
        value = next(answers)
        if value == "n":
            other = get_db(db_path)
            update_job_status(other, "job-1", "sent")
            other.close()
        return value

    with patch.object(confirm, "get_db", side_effect=lambda: get_db(db_path)), \
            patch.object(confirm.Prompt, "ask", side_effect=answer):
        confirm.show_confirmation({})
    status, _greeting, history = _state(db_path)
    assert status == "sent"
    assert "skipped" not in history
