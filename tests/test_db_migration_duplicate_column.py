"""Concurrent first-open migrations must not crash on duplicate columns.

The web workbench and the CLI can open the same not-yet-migrated database at
the same time. Both connections observe a column missing, both run
``ALTER TABLE ... ADD COLUMN``, and the loser used to die with
``duplicate column name`` even though the schema ended up exactly as wanted.
Only ``_migrate_employment_source`` tolerated that race; every other
migration now goes through ``_add_column_if_missing``.
"""

import sqlite3
import threading

import pytest

import bosshunter.db as db_module
from bosshunter.db import get_db


class _RacingConnection:
    """Stub whose ALTER loses the race to another connection.

    The first ``PRAGMA table_info`` reports the column missing, the
    ``ALTER TABLE`` raises ``duplicate column name``, and the follow-up
    ``PRAGMA`` reports whatever ``columns_after`` says.
    """

    def __init__(self, columns_after, alter_error=None):
        self._columns_after = columns_after
        self._alter_error = alter_error or sqlite3.OperationalError(
            "duplicate column name: quick_score"
        )
        self._pragma_calls = 0
        self.alter_calls = 0

    def execute(self, sql):
        if sql.startswith("PRAGMA table_info"):
            self._pragma_calls += 1
            columns = [] if self._pragma_calls == 1 else self._columns_after
            return _Cursor([(index, name) for index, name in enumerate(columns)])
        if sql.startswith("ALTER TABLE"):
            self.alter_calls += 1
            raise self._alter_error
        raise AssertionError(f"unexpected SQL: {sql}")


class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


def test_add_column_if_missing_adds_missing_column_once():
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY)")
        assert db_module._add_column_if_missing(
            conn, "jobs", "quick_score", "INTEGER DEFAULT 0"
        ) is True
        # Second call sees the column and does not try to add it again.
        assert db_module._add_column_if_missing(
            conn, "jobs", "quick_score", "INTEGER DEFAULT 0"
        ) is False
        columns = [row[1] for row in conn.execute("PRAGMA table_info(jobs)")]
        assert columns == ["id", "quick_score"]
    finally:
        conn.close()


def test_add_column_if_missing_tolerates_losing_the_race():
    conn = _RacingConnection(columns_after=["id", "quick_score"])
    assert db_module._add_column_if_missing(
        conn, "jobs", "quick_score", "INTEGER DEFAULT 0"
    ) is False
    assert conn.alter_calls == 1


def test_add_column_if_missing_reraises_duplicate_of_other_column():
    # The duplicate error fired but our column is still absent: something
    # else is wrong and must not be swallowed.
    conn = _RacingConnection(columns_after=["id", "other_column"])
    with pytest.raises(sqlite3.OperationalError, match="duplicate column name"):
        db_module._add_column_if_missing(
            conn, "jobs", "quick_score", "INTEGER DEFAULT 0"
        )


def test_add_column_if_missing_reraises_other_errors():
    conn = _RacingConnection(
        columns_after=["id", "quick_score"],
        alter_error=sqlite3.OperationalError("database is locked"),
    )
    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        db_module._add_column_if_missing(
            conn, "jobs", "quick_score", "INTEGER DEFAULT 0"
        )


LEGACY_SCHEMA = """
CREATE TABLE jobs (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, company TEXT NOT NULL, salary TEXT, city TEXT,
    experience TEXT, jd TEXT, hr_name TEXT, hr_title TEXT, hr_active TEXT, company_size TEXT,
    company_industry TEXT, url TEXT, score INTEGER DEFAULT 0, score_reason TEXT, greeting TEXT,
    status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
    action TEXT NOT NULL, detail TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE risk_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL,
    detail TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE platform_access_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, stage TEXT NOT NULL,
    action TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE collection_runs (
    id TEXT PRIMARY KEY, task_id TEXT, status TEXT NOT NULL,
    options_json TEXT NOT NULL, platform_states_json TEXT NOT NULL,
    collected_job_ids_json TEXT NOT NULL, current_platform TEXT,
    stop_reason TEXT, error TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP NULL
);
"""


def test_concurrent_first_open_of_legacy_database(tmp_path):
    db_path = tmp_path / "legacy.db"
    raw = sqlite3.connect(db_path)
    try:
        raw.executescript(LEGACY_SCHEMA)
        raw.execute(
            "INSERT INTO jobs (id, title, company, jd, status, score) "
            "VALUES ('legacy-1', '算法工程师', '示例公司', '本科及以上', 'ready', 80)"
        )
        raw.commit()
    finally:
        raw.close()

    barrier = threading.Barrier(4)
    errors = []

    def open_db():
        try:
            barrier.wait(timeout=10)
            conn = get_db(db_path)
            try:
                conn.execute("SELECT COUNT(*) FROM jobs").fetchone()
            finally:
                conn.close()
        except Exception as exc:  # collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=open_db) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    conn = get_db(db_path)
    try:
        job_columns = [row[1] for row in conn.execute("PRAGMA table_info(jobs)")]
        for expected in (
            "quick_score",
            "resume_path",
            "deleted_at",
            "source_platform",
            "education",
            "last_error",
            "outsourcing_level",
            "employment_source",
        ):
            assert job_columns.count(expected) == 1
        access_columns = [
            row[1] for row in conn.execute("PRAGMA table_info(platform_access_events)")
        ]
        assert access_columns.count("platform") == 1
        run_columns = [
            row[1] for row in conn.execute("PRAGMA table_info(collection_runs)")
        ]
        for expected in ("boss_checkpoint_json", "session_id", "session_round"):
            assert run_columns.count(expected) == 1
        row = conn.execute(
            "SELECT title, education FROM jobs WHERE id = 'legacy-1'"
        ).fetchone()
        assert (row["title"], row["education"]) == ("算法工程师", "本科")
    finally:
        conn.close()
