"""Malformed stored JSON in a collection run must degrade, not crash reads."""

import tempfile
from pathlib import Path

import pytest

from bosshunter.collection_run_store import (
    create_collection_run,
    get_collection_run,
    list_collection_runs,
    save_boss_checkpoint,
    save_city_state,
)
from bosshunter.db import get_db

OPTIONS = {
    "platform_order": ["boss"],
    "platforms": {"boss": {"cities": ["成都"], "keywords": ["Java"], "max_pages": 3}},
}


def _db_with_run() -> Path:
    db = Path(tempfile.mkdtemp()) / "runs.db"
    create_collection_run(
        db,
        run_id="run-1",
        options=OPTIONS,
        platform_states={"boss": {"seen": 1}},
        enable_boss_resume=True,
    )
    return db


def _corrupt(db: Path, **columns: str) -> None:
    conn = get_db(db)
    try:
        for name, value in columns.items():
            conn.execute(f"UPDATE collection_runs SET {name} = ? WHERE id = 'run-1'", (value,))
        conn.execute("UPDATE collection_runs SET status = 'failed' WHERE id = 'run-1'")
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize(
    "columns",
    [
        {"options_json": '["boss"]'},
        {"boss_checkpoint_json": "[1]"},
        {"options_json": "[" * 10000 + "]" * 10000},
        {"platform_states_json": '"boss"'},
        {"platform_states_json": '{"boss": [1]}'},
        {"collected_job_ids_json": '"abc"'},
        {"collected_job_ids_json": '["a", ["b"], 1, "a"]'},
        {"boss_checkpoint_json": '{"version": 2, "pages": [1], "cities": {}}'},
        {"boss_checkpoint_json": '{"version": 2, "pages": {"[\\"成都\\", \\"Java\\"]": "x"}, "cities": {}}'},
        {"boss_checkpoint_json": '{"version": 2, "pages": {}, "cities": [1]}'},
        {"boss_checkpoint_json": '{"version": 2, "pages": {}, "cities": {"成都": "done"}}'},
        {"options_json": '{"platform_order": ["boss"], "platforms": [1]}'},
        {"options_json": '{"platform_order": ["boss"], "platforms": {"boss": "x"}}'},
        {"options_json": '{"platform_order": ["boss"], "platforms": {"boss": {"cities": ["成都"], "keywords": ["Java"], "city_codes": [1]}}}'},
        {"options_json": '{"platform_order": ["boss"], "platforms": {"boss": {"cities": "成都", "keywords": ["Java"]}}}'},
    ],
)
def test_malformed_stored_json_degrades_on_read(columns):
    db = _db_with_run()
    _corrupt(db, **columns)
    run = get_collection_run(db, "run-1")
    assert run is not None
    assert isinstance(run["options"], dict)
    assert isinstance(run["platform_states"], dict)
    assert all(isinstance(state, dict) for state in run["platform_states"].values())
    assert isinstance(run["collected_job_ids"], list)
    assert all(isinstance(job_id, str) for job_id in run["collected_job_ids"])
    assert isinstance(run["boss_checkpoint"], dict)
    assert isinstance(run["can_resume"], bool)
    assert list_collection_runs(db)


def test_collected_ids_string_not_split_into_characters():
    db = _db_with_run()
    _corrupt(db, collected_job_ids_json='"abc"')
    assert get_collection_run(db, "run-1")["collected_job_ids"] == []


def test_legal_run_unchanged_and_resumable():
    db = _db_with_run()
    _corrupt(db)
    run = get_collection_run(db, "run-1")
    assert run["options"] == OPTIONS
    assert run["platform_states"] == {"boss": {"seen": 1}}
    assert run["boss_checkpoint"] == {"version": 2, "pages": {}, "cities": {}}
    assert run["can_resume"] is True


def test_save_checkpoint_and_city_state_tolerate_malformed_stored_checkpoint():
    db = _db_with_run()
    _corrupt(db, boss_checkpoint_json='{"version": 2, "pages": [1], "cities": [1]}')
    conn = get_db(db)
    try:
        save_boss_checkpoint(conn, "run-1", {'["成都", "Java"]': 1})
        save_city_state(conn, "run-1", "成都", {"status": "in_progress"})
    finally:
        conn.close()
    checkpoint = get_collection_run(db, "run-1")["boss_checkpoint"]
    assert checkpoint["pages"] == {'["成都", "Java"]': 1}
    assert checkpoint["cities"] == {"成都": {"status": "in_progress"}}
