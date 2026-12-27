"""query_jobs must honour offset even when no limit is given."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from bosshunter.db import get_db, insert_job, query_jobs, update_job_score


@pytest.fixture()
def db_conn(tmp_path: Path) -> sqlite3.Connection:
    conn = get_db(tmp_path / "test_query.db")
    for job_id, score in (("job-a", 90), ("job-b", 80), ("job-c", 70)):
        insert_job(conn, {"id": job_id, "title": "AI Engineer", "company": "Example"})
        update_job_score(conn, job_id, score, "match")
    yield conn
    conn.close()


def test_offset_without_limit_skips_rows(db_conn: sqlite3.Connection) -> None:
    rows, total = query_jobs(db_conn, offset=1)

    assert total == 3
    assert [row["id"] for row in rows] == ["job-b", "job-c"]


def test_offset_past_end_without_limit_returns_empty(db_conn: sqlite3.Connection) -> None:
    rows, total = query_jobs(db_conn, offset=10)

    assert total == 3
    assert rows == []


def test_limit_and_offset_still_paginate(db_conn: sqlite3.Connection) -> None:
    rows, total = query_jobs(db_conn, limit=1, offset=1)

    assert total == 3
    assert [row["id"] for row in rows] == ["job-b"]
