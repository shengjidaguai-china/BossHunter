"""Future-dated collect checkpoints must not count as fresh within the TTL.

If the system clock moves backwards after a checkpoint is written, its
``finished_at`` lies in the future. Treating it as fresh would skip
re-collection (or resume mid-list) until the TTL expires *after* that
future timestamp, far longer than the configured window.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from bosshunter.db import (
    get_collected_combos,
    get_db,
    get_page_progress,
    mark_combo_collected,
    upsert_page_progress,
)


@pytest.fixture()
def db_conn(tmp_path: Path) -> sqlite3.Connection:
    conn = get_db(tmp_path / "test_progress.db")
    yield conn
    conn.close()


def test_future_combo_checkpoint_is_not_fresh(db_conn: sqlite3.Connection) -> None:
    mark_combo_collected(db_conn, "liepin", "北京", "python")
    db_conn.execute(
        "UPDATE collect_progress SET finished_at = datetime('now', '+48 hours') "
        "WHERE source = 'liepin' AND city = '北京' AND keyword = 'python'"
    )
    db_conn.commit()

    assert ("北京", "python") not in get_collected_combos(db_conn, "liepin", within_hours=24)


def test_future_page_checkpoint_is_not_fresh(db_conn: sqlite3.Connection) -> None:
    upsert_page_progress(db_conn, "liepin", "北京", "python", 3)
    db_conn.execute(
        "UPDATE collect_progress_page SET finished_at = datetime('now', '+48 hours') "
        "WHERE source = 'liepin' AND city = '北京' AND keyword = 'python'"
    )
    db_conn.commit()

    assert get_page_progress(db_conn, "liepin", "北京", "python", within_hours=24) == 0


def test_fresh_checkpoint_still_returned(db_conn: sqlite3.Connection) -> None:
    mark_combo_collected(db_conn, "liepin", "北京", "python")
    upsert_page_progress(db_conn, "liepin", "北京", "python", 3)

    assert ("北京", "python") in get_collected_combos(db_conn, "liepin", within_hours=24)
    assert get_page_progress(db_conn, "liepin", "北京", "python", within_hours=24) == 3
