"""SQLite persistence for collection run checkpoints."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from bosshunter.cities import get_city_code
from bosshunter.db import get_db


def _decode(value: str | None, fallback: Any) -> Any:
    try:
        return json.loads(value or "")
    except (TypeError, json.JSONDecodeError, RecursionError):
        return fallback


def _decode_dict(value: str | None) -> dict[str, Any]:
    decoded = _decode(value, {})
    return decoded if isinstance(decoded, dict) else {}


def _decode_ids(value: str | None) -> list[str]:
    decoded = _decode(value, [])
    if not isinstance(decoded, list):
        return []
    return list(dict.fromkeys(item for item in decoded if isinstance(item, str)))


def _page_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        count = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return count if count >= 0 else None


def _clean_checkpoint(checkpoint: dict[str, Any]) -> dict[str, Any]:
    if "pages" in checkpoint:
        pages = checkpoint["pages"]
        checkpoint["pages"] = {
            key: count
            for key, value in (pages.items() if isinstance(pages, dict) else [])
            if isinstance(key, str) and (count := _page_count(value)) is not None
        }
    if "cities" in checkpoint:
        cities = checkpoint["cities"]
        checkpoint["cities"] = {
            key: state
            for key, state in (cities.items() if isinstance(cities, dict) else [])
            if isinstance(key, str) and isinstance(state, dict)
        }
    return checkpoint


def _serialize(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def create_collection_run(
    db_path: Path,
    *,
    run_id: str,
    options: dict[str, Any],
    platform_states: dict[str, Any],
    task_id: str = "",
    enable_boss_resume: bool = False,
    session_id: str | None = None,
    session_round: int | None = None,
) -> dict[str, Any]:
    conn = get_db(db_path)
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO collection_runs (
                id, task_id, status, options_json, platform_states_json,
                collected_job_ids_json, current_platform, stop_reason, error, finished_at, boss_checkpoint_json
            ) VALUES (?, ?, 'pending', ?, ?, '[]', '', '', '', NULL, ?)
            """,
            (run_id, task_id, _serialize(options), _serialize(platform_states),
             _serialize({"version": 2, "pages": {}, "cities": {}} if enable_boss_resume else {})),
        )
        if session_id:
            conn.execute("UPDATE collection_runs SET session_id = ?, session_round = ? WHERE id = ?", (session_id, session_round, run_id))
        conn.commit()
    finally:
        conn.close()
    return get_collection_run(db_path, run_id) or {}


def update_collection_run(
    db_path: Path,
    run_id: str,
    *,
    status: str | None = None,
    platform_states: dict[str, Any] | None = None,
    collected_job_ids: list[str] | None = None,
    current_platform: str | None = None,
    stop_reason: str | None = None,
    error: str | None = None,
) -> dict[str, Any] | None:
    assignments: list[str] = ["updated_at = CURRENT_TIMESTAMP"]
    values: list[Any] = []
    if status is not None:
        assignments.append("status = ?")
        values.append(status)
    if platform_states is not None:
        assignments.append("platform_states_json = ?")
        values.append(_serialize(platform_states))
    if collected_job_ids is not None:
        assignments.append("collected_job_ids_json = ?")
        values.append(_serialize(collected_job_ids))
    if current_platform is not None:
        assignments.append("current_platform = ?")
        values.append(current_platform)
    if stop_reason is not None:
        assignments.append("stop_reason = ?")
        values.append(stop_reason)
    if error is not None:
        assignments.append("error = ?")
        values.append(error)
    if status in {"completed", "completed_with_shortage", "completed_with_errors", "stopped", "failed"}:
        assignments.append("finished_at = CURRENT_TIMESTAMP")
    values.append(run_id)
    conn = get_db(db_path)
    try:
        if collected_job_ids is not None:
            # Take the write lock before reading the ids to merge: a plain
            # SELECT holds no lock, so two concurrent updates could each
            # merge from the same stale list and the later UPDATE would
            # silently drop the earlier one's ids.
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT collected_job_ids_json FROM collection_runs WHERE id = ?", (run_id,)).fetchone()
            if row:
                decoded = _decode(row[0], [])
                existing = decoded if isinstance(decoded, list) else []
                index = assignments.index("collected_job_ids_json = ?") - 1
                values[index] = _serialize(list(dict.fromkeys([*existing, *collected_job_ids])))
        conn.execute(
            f"UPDATE collection_runs SET {', '.join(assignments)} WHERE id = ?",
            values,
        )
        conn.commit()
    finally:
        conn.close()
    return get_collection_run(db_path, run_id)


def get_collection_run(db_path: Path, run_id: str) -> dict[str, Any] | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM collection_runs WHERE id = ?", (run_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    result = dict(row)
    result["options"] = _decode_dict(result.pop("options_json", ""))
    platform_states = _decode_dict(result.pop("platform_states_json", ""))
    result["platform_states"] = {
        key: state for key, state in platform_states.items() if isinstance(state, dict)
    }
    result["collected_job_ids"] = _decode_ids(result.pop("collected_job_ids_json", ""))
    result["boss_checkpoint"] = _clean_checkpoint(_decode_dict(result.pop("boss_checkpoint_json", "")))
    result["can_resume"] = can_resume_boss_run(result)
    return result


def boss_combo_key(city: str, keyword: str) -> str:
    return _serialize([city, keyword])


def can_resume_boss_run(run: dict[str, Any]) -> bool:
    """Only explicit, unfinished BOSS runs with reliable checkpoints can resume."""
    if run.get("status") not in {"stopped", "failed", "completed_with_errors", "completed_with_shortage"}:
        return False
    options = run.get("options", {})
    checkpoint = run.get("boss_checkpoint", {})
    if not isinstance(options, dict) or not isinstance(checkpoint, dict):
        return False
    if run.get("session_id") or options.get("platform_order") != ["boss"] or checkpoint.get("version") not in {1, 2}:
        return False
    platforms = options.get("platforms", {})
    search = platforms.get("boss", {}) if isinstance(platforms, dict) else {}
    if not isinstance(search, dict):
        return False
    pages = checkpoint.get("pages", {})
    cities = checkpoint.get("cities", {})
    city_codes = search.get("city_codes", {})
    max_pages = _page_count(search.get("max_pages", 1))
    if not isinstance(pages, dict) or not isinstance(cities, dict) or not isinstance(city_codes, dict) or max_pages is None:
        return False
    search_cities = search.get("cities", [])
    search_keywords = search.get("keywords", [])
    if not isinstance(search_cities, list) or not isinstance(search_keywords, list):
        return False
    return any(
        (city_codes.get(city) or get_city_code(city))
        and (_page_count(pages.get(boss_combo_key(city, keyword), 0)) or 0) < max_pages
        and (cities.get(city) if isinstance(cities.get(city), dict) else {}).get("status")
        not in {"completed_scope", "low_yield", "yielded_no_ids"}
        for city in search_cities if isinstance(city, str)
        for keyword in search_keywords if isinstance(keyword, str)
    )


def boss_resume_options(db_path: Path, run_id: str, *, session_id: str | None = None) -> dict[str, Any]:
    run = get_collection_run(db_path, run_id)
    if not run or not (run["can_resume"] or (session_id and run.get("session_id") == session_id and can_resume_boss_run({**run, "session_id": None}))):
        raise ValueError("该任务没有可恢复的 BOSS 采集进度，请重新采集")
    options = run["options"]
    options["platforms"]["boss"].setdefault("city_yield_policy", {"enabled": False})
    return {**options, "resume_run_id": run_id}


def claim_boss_resume(db_path: Path, run_id: str, task_id: str, *, session_id: str | None = None) -> dict[str, Any]:
    run = get_collection_run(db_path, run_id)
    if not run or not (run["can_resume"] or (session_id and run.get("session_id") == session_id and can_resume_boss_run({**run, "session_id": None}))):
        raise ValueError("该任务没有可恢复的 BOSS 采集进度，请重新采集")
    conn = get_db(db_path)
    try:
        cursor = conn.execute(
            """UPDATE collection_runs SET status = 'running', task_id = ?,
                finished_at = NULL, stop_reason = '', error = '', updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = ?""", (task_id, run_id, run["status"]),
        )
        conn.commit()
        if cursor.rowcount != 1:
            raise ValueError("该采集任务的状态已变化，请刷新后重试")
    finally:
        conn.close()
    return run


def save_boss_checkpoint(conn: sqlite3.Connection, run_id: str, pages: dict[str, int]) -> None:
    # Jobs are committed before this callback. A crash before the checkpoint
    # merely replays the current page and the job identity constraint deduplicates it.
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT boss_checkpoint_json FROM collection_runs WHERE id = ?", (run_id,)).fetchone()
    state = _clean_checkpoint(_decode_dict(row[0])) if row else {}
    state.update(version=2, pages=pages)
    conn.execute(
        "UPDATE collection_runs SET boss_checkpoint_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (_serialize(state), run_id),
    )
    conn.commit()


def save_city_state(conn: sqlite3.Connection, run_id: str, city: str, state: dict, *, commit: bool = True) -> None:
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT boss_checkpoint_json FROM collection_runs WHERE id = ?", (run_id,)).fetchone()
    if not row:
        raise RuntimeError("Collection run disappeared")
    checkpoint = _clean_checkpoint(_decode_dict(row[0]))
    checkpoint["version"] = 2
    if not isinstance(checkpoint.get("pages"), dict):
        checkpoint["pages"] = {}
    if not isinstance(checkpoint.get("cities"), dict):
        checkpoint["cities"] = {}
    checkpoint["cities"][city] = state
    checkpoint["current_city"] = city
    conn.execute("UPDATE collection_runs SET boss_checkpoint_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                 (_serialize(checkpoint), run_id))
    if commit:
        conn.commit()


def append_run_job(conn: sqlite3.Connection, run_id: str, job_id: str) -> None:
    if not conn.in_transaction:
        # Same read-merge-write race as update_collection_run; when the
        # caller already holds a write transaction the lock is already ours.
        conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT collected_job_ids_json FROM collection_runs WHERE id = ?", (run_id,)).fetchone()
    if not row:
        raise RuntimeError("Collection run disappeared")
    decoded = _decode(row[0], [])
    existing = decoded if isinstance(decoded, list) else []
    ids = list(dict.fromkeys([*existing, job_id]))
    conn.execute("UPDATE collection_runs SET collected_job_ids_json = ? WHERE id = ?", (_serialize(ids), run_id))


def list_collection_runs(db_path: Path, limit: int = 20) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 100))
    conn = get_db(db_path)
    try:
        rows = conn.execute(
            "SELECT id FROM collection_runs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()
    return [item for row in rows if (item := get_collection_run(db_path, str(row["id"]))) is not None]


def mark_orphaned_collection_runs_stopped(db_path: Path) -> int:
    conn = get_db(db_path)
    try:
        cursor = conn.execute(
            """
            UPDATE collection_runs
            SET status = 'stopped',
                stop_reason = '应用已重启，未自动恢复采集',
                updated_at = CURRENT_TIMESTAMP,
                finished_at = CURRENT_TIMESTAMP
            WHERE status IN ('pending', 'running')
            """
        )
        conn.commit()
        return int(cursor.rowcount)
    finally:
        conn.close()
