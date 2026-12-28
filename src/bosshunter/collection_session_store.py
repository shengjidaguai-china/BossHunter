"""Durable parent sessions; job identities remain owned by child run ledgers."""

from __future__ import annotations

import json
import math
from pathlib import Path

from bosshunter.db import get_db


def _version_count(value) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            return 0
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if isinstance(value, int) and value >= 0 else 0
def _decode_state(raw: object) -> dict:
    """Decode stored session state, degrading malformed data to an empty state.

    Hand-edited/legacy rows may hold invalid JSON, deeply nested JSON, or a
    non-mapping value; callers all expect a dict, so anything else becomes {}
    instead of crashing session listing, recovery, or manual stop/continue.
    """
    try:
        state = json.loads(raw)  # type: ignore[arg-type]
    except (ValueError, TypeError, RecursionError):
        return {}
    return state if isinstance(state, dict) else {}
def _decode_child_json(raw, default):
    try:
        value = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return default
    return value if type(value) is type(default) else default


def _count_value(value) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return 0
        try:
            value = int(value)
        except ValueError:
            try:
                value = float(value)
            except ValueError:
                return 0
    if isinstance(value, float):
        if not math.isfinite(value):
            return 0
        value = int(value)
    if not isinstance(value, int) or value < 0 or value > 1_000_000_000_000:
        return 0
    return value


def create_session(db_path: Path, session_id: str, options: dict, state: dict) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("INSERT INTO collection_sessions (id, status, options_json, state_json) VALUES (?, 'running', ?, ?)",
                     (session_id, json.dumps(options, ensure_ascii=False), json.dumps(state, ensure_ascii=False)))
        conn.commit()
    finally:
        conn.close()


def _decode_options(raw) -> dict:
    """Stored options are hand-editable; malformed JSON must not crash readers.

    Anything that is not a JSON object degrades to ``{}`` so the session list
    and startup recovery survive, and resume validation can fail the session
    cleanly instead of leaving a zombie ``running`` row.
    """
    try:
        value = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return {}
    if not isinstance(value, dict):
        return {}
    if "continuous_collection" in value and not isinstance(value["continuous_collection"], dict):
        value = {**value, "continuous_collection": {}}
    return value


def get_session(db_path: Path, session_id: str) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM collection_sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["options"] = _decode_options(result.pop("options_json"))
        result["state"] = _decode_state(result.pop("state_json"))
        children = conn.execute("SELECT id, collected_job_ids_json, platform_states_json, boss_checkpoint_json FROM collection_runs WHERE session_id = ? ORDER BY session_round", (session_id,)).fetchall()
        result["collected_job_ids"] = list(dict.fromkeys(
            job_id for child in children
            for job_id in _decode_child_json(child["collected_job_ids_json"], [])
            if isinstance(job_id, str)))
        result["runs"] = [child["id"] for child in children]
        result["city_totals"] = {}
        for child in children:
            cities = _decode_child_json(child["boss_checkpoint_json"], {}).get("cities", {})
            if not isinstance(cities, dict):
                continue
            for city, state in cities.items():
                if isinstance(state, dict):
                    result["city_totals"][city] = result["city_totals"].get(city, 0) + _count_value(state.get("new_total", 0))
        platform_states = [_decode_child_json(child["platform_states_json"], {}) for child in children]
        result["counts"] = {name: sum(_count_value(state.get("boss", {}).get(name))
                                       for state in platform_states if isinstance(state.get("boss", {}), dict))
                            for name in ("seen", "duplicate", "filtered", "parse_failed", "save_failed")}
        return result
    finally:
        conn.close()


def save_session(db_path: Path, session_id: str, state: dict, *, owner: str) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT state_json FROM collection_sessions WHERE id = ?", (session_id,)).fetchone()
        current = _decode_state(row[0]) if row else {}
        if current.get("owner") != owner:
            raise RuntimeError("持续采集执行所有权已变化")
        # A UI stop/continue request cannot be overwritten by an older worker snapshot.
        state["stop_requested"] = state.get("stop_requested") is True or current.get("stop_requested") is True
        state["continue_version"] = max(_version_count(state.get("continue_version")), _version_count(current.get("continue_version")))
        if state["stop_requested"] and state.get("status") == "completed":
            state.update(status="stopped", reason_code="user_stopped")
            if state.get("history"):
                state["history"][-1]["reason_code"] = "user_stopped"
        conn.execute("UPDATE collection_sessions SET status = ?, state_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (state.get("status", "running"), json.dumps(state, ensure_ascii=False), session_id))
        conn.commit()
    finally:
        conn.close()


def claim_session(db_path: Path, session_id: str, owner: str) -> dict:
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT state_json FROM collection_sessions WHERE id = ? AND status = 'running'", (session_id,)).fetchone()
        if row is None:
            raise ValueError("持续会话已结束或不存在")
        state = _decode_state(row[0])
        state["owner"] = owner
        conn.execute("UPDATE collection_sessions SET state_json = ? WHERE id = ?", (json.dumps(state, ensure_ascii=False), session_id))
        conn.commit()
        return state
    finally:
        conn.close()


def request_session_action(db_path: Path, session_id: str, action: str) -> None:
    if action not in {"stop", "continue"}:
        raise ValueError("无效会话操作")
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT state_json FROM collection_sessions WHERE id = ? AND status = 'running'", (session_id,)).fetchone()
        if not row:
            raise ValueError("会话已结束或不存在")
        state = _decode_state(row[0])
        if action == "stop":
            state["stop_requested"] = True
        else:
            if state.get("phase") != "waiting_user":
                raise ValueError("当前会话不在等待人工处理")
            state["continue_version"] = _version_count(state.get("continue_version")) + 1
        conn.execute("UPDATE collection_sessions SET state_json = ? WHERE id = ?", (json.dumps(state, ensure_ascii=False), session_id))
        conn.commit()
    finally:
        conn.close()


def list_sessions(db_path: Path, *, active_only: bool = False) -> list[dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT id FROM collection_sessions " + ("WHERE status = 'running' " if active_only else "") + "ORDER BY created_at DESC LIMIT 100").fetchall()
    finally:
        conn.close()
    return [item for row in rows if (item := get_session(db_path, row[0])) is not None]
