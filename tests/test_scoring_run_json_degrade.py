"""Malformed persisted scoring-run JSON must degrade, not crash readers."""

import tempfile
from pathlib import Path

import pytest

from bosshunter.db import get_db, soft_delete_jobs
from bosshunter.scoring_run_store import create_scoring_run, get_scoring_run, list_scoring_runs


def _tmp_db() -> Path:
    return Path(tempfile.mkdtemp()) / "runs.db"


def _seed(db_path: Path, run_id: str, options: str, remaining: str, progress: str, status: str = "paused") -> None:
    db = get_db(db_path)
    try:
        db.execute(
            "INSERT INTO scoring_runs (id, status, options_json, remaining_job_ids_json, progress_json)"
            " VALUES (?, ?, ?, ?, ?)",
            (run_id, status, options, remaining, progress),
        )
        db.commit()
    finally:
        db.close()


@pytest.mark.parametrize(
    ("options", "remaining", "progress"),
    [
        ("[" * 10000 + "]" * 10000, '["a"]', "{}"),
        ('["x"]', '["a"]', "[1, 2]"),
        ('"x"', '"abc"', '"x"'),
        ("123", "123", "123"),
        ("{bad", "{bad", "{bad"),
        ("null", "null", "null"),
    ],
)
def test_malformed_scoring_run_json_degrades(options, remaining, progress):
    db = _tmp_db()
    _seed(db, "bad", options, remaining, progress)

    run = get_scoring_run(db, "bad")

    assert run["options"] == {}
    assert run["progress"] == {}
    if remaining == '["a"]':
        assert run["remaining_job_ids"] == ["a"]
        assert run["recoverable"] is True
    else:
        # A string must not be split into per-character job ids.
        assert run["remaining_job_ids"] == []
        assert run["recoverable"] is False
    assert len(list_scoring_runs(db)) == 1


def test_remaining_job_ids_keep_only_scalar_ids():
    db = _tmp_db()
    _seed(db, "mixed", '{"force_rescore": true}', '["a", ["b"], {"x": 1}, 123, true, null, "", "a", " b "]', '{"selected": 3}')

    run = get_scoring_run(db, "mixed")

    assert run["options"] == {"force_rescore": True}
    assert run["remaining_job_ids"] == ["a", "123", "b"]
    assert run["progress"] == {"selected": 3}
    assert run["recoverable"] is True


def test_valid_scoring_run_unchanged():
    db = _tmp_db()
    run = create_scoring_run(db, run_id="ok", options={"force_rescore": True}, job_ids=["a", "b"])

    assert run["options"] == {"force_rescore": True}
    assert run["remaining_job_ids"] == ["a", "b"]
    assert run["progress"] == {"selected": 2, "completed": 0}


def test_soft_delete_not_blocked_by_malformed_remaining_ids():
    db = _tmp_db()
    conn = get_db(db)
    try:
        conn.execute(
            "INSERT INTO jobs (id, title, company, status) VALUES ('a', 't', 'c', 'ready')"
        )
        conn.commit()
    finally:
        conn.close()
    # Deep-nested remaining ids used to raise RecursionError in the
    # conflict check; a plain string used to false-match per character.
    _seed(db, "deep", "{}", "[" * 10000 + "]" * 10000, "{}", status="running")
    _seed(db, "chars", "{}", '"a"', "{}", status="running")

    conn = get_db(db)
    try:
        soft_delete_jobs(conn, ["a"], confirmed=True)
        row = conn.execute("SELECT deleted_at FROM jobs WHERE id = 'a'").fetchone()
    finally:
        conn.close()

    assert row["deleted_at"] is not None
