"""Database module - SQLite storage for jobs, history and state tracking."""

import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from bosshunter.collection.capabilities import PLATFORM_LABELS
from bosshunter.employment import BOSS_INTERNSHIP_CARD
from bosshunter.outsourcing import (
    OUTSOURCING_COMPANIES,
    OUTSOURCING_KEYWORDS_HARD,
    OUTSOURCING_KEYWORDS_SOFT,
    Rules,
    compute_outsourcing_columns,
    parse_persisted_columns,
    rules_version,
)


DB_PATH = Path("./data/bosshunter.db")
MAX_JOB_IDS = 1000
DELETION_PROTECTED_STATUSES = {"sent", "replied", "resume_sent", "needs_resume", "follow_up_sent"}
GREETING_ALLOWED_STATUSES = {"ready", "approved", "error"}
DELIVERED_JOB_STATUSES = frozenset({"sent", "replied", "resume_sent", "needs_resume", "follow_up_sent"})
REJECT_ALLOWED_STATUSES = {"ready", "approved", "error"}
MANUAL_STATUS_TARGETS = {"ready", "filtered", "skipped", "rejected"}
MANUAL_STATUS_PROTECTED = {"sent", "replied", "resume_sent", "needs_resume", "follow_up_sent"}
DELETION_PROTECTED_HISTORY_ACTIONS = {
    "sent", "manual_sent", "replied", "resume_sent", "needs_resume", "follow_up_sent", "reply_pending", "auto_replied",
}
EXTERNAL_PLATFORM_LABELS = {code: label for code, label in PLATFORM_LABELS.items() if code != "boss"}
# A display label alone must never grant permission to change delivery status.
EXTERNAL_MANUAL_SEND_PLATFORMS = frozenset({"zhilian", "51job", "liepin", "yupao"})


def _default_outsourcing_rules() -> Rules:
    """Built-in default rules used when callers don't pass one.

    Mirrors the built-in vendor registry / keyword lists so the migration
    backfill and ad-hoc insert paths still detect outsourcing signals
    without depending on the config loader.
    """
    return Rules(
        enabled=True,
        companies=OUTSOURCING_COMPANIES,
        keywords_hard=OUTSOURCING_KEYWORDS_HARD,
        keywords_soft=OUTSOURCING_KEYWORDS_SOFT,
        detect_structural=True,
        use_reply_history=False,
        use_user_marks=True,
        forward_propagate_n=2,
    )


def serialize_job(row: dict[str, Any]) -> dict[str, Any]:
    """Hydrate persisted outsourcing JSON columns into typed fields.

    Callers usually select with ``SELECT *`` and ship rows to the frontend
    as-is; this helper rewrites the four outsourcing columns into the
    shape :func:`parse_persisted_columns` returns so the frontend can
    read ``outsourcing_level`` / ``outsourcing_matches`` directly without
    parsing JSON itself.
    """
    parsed = parse_persisted_columns(row)
    row["outsourcing_level"] = parsed["outsourcing_level"]
    row["outsourcing_confirmed"] = parsed["outsourcing_confirmed"]
    row["outsourcing_matches"] = parsed["outsourcing_matches"]
    row["outsourcing_layers"] = parsed["outsourcing_layers"]
    row["outsourcing_updated_at"] = parsed["outsourcing_updated_at"]
    return row


class JobDeletionConfirmationError(ValueError):
    code = "confirmation_required"


class JobDeletionConflictError(ValueError):
    code = "deletion_conflict"

    def __init__(self, message: str, *, blocked: list[dict[str, Any]] | None = None, not_found: list[str] | None = None):
        super().__init__(message)
        self.blocked = blocked or []
        self.not_found = not_found or []


class JobManualSentConflictError(ValueError):
    code = "manual_sent_conflict"

    def __init__(self, message: str, *, blocked: list[dict[str, Any]] | None = None, not_found: list[str] | None = None):
        super().__init__(message)
        self.blocked = blocked or []
        self.not_found = not_found or []


def _is_default_data_db(path: Path) -> bool:
    """True only for the default ``data/bosshunter.db`` layout.

    A user-chosen external database path keeps whatever permissions the
    user set; only the default data directory (which also holds resumes
    and reply history) is tightened. Symlinks are left alone so chmod
    never follows a link onto a file outside the data directory.
    """
    return (
        os.name != "nt"
        and path.name == "bosshunter.db"
        and path.parent.name == "data"
        and not path.is_symlink()
        and not path.parent.is_symlink()
    )


def _chmod_best_effort(path: Path, mode: int) -> None:
    # Portable installs may live on filesystems without POSIX modes
    # (FAT/exFAT, some network mounts); failing to tighten must not
    # stop the workbench from opening its database.
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def get_db(db_path: Path | None = None) -> sqlite3.Connection:
    """Get a database connection, creating tables if needed."""
    path = db_path or DB_PATH
    private = _is_default_data_db(path)
    if private:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _chmod_best_effort(path.parent, 0o700)
        if not path.exists():
            # Pre-create owner-only so the file is never briefly
            # group/world-readable between sqlite creating it and chmod.
            try:
                os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
            except OSError:
                pass
        _chmod_best_effort(path, 0o600)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _init_tables(conn)
    if private:
        # WAL/SHM sidecars carry the same HR/reply data as the database.
        for suffix in ("", "-wal", "-shm", "-journal"):
            sidecar = Path(f"{path}{suffix}")
            if sidecar.exists() and not sidecar.is_symlink():
                _chmod_best_effort(sidecar, 0o600)
    return conn


def _init_tables(conn: sqlite3.Connection) -> None:
    """Create tables if they don't exist."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            company TEXT NOT NULL,
            salary TEXT,
            city TEXT,
            experience TEXT,
            education TEXT,
            recruitment_type TEXT DEFAULT 'unknown',
            jd TEXT,
            hr_name TEXT,
            hr_title TEXT,
            hr_active TEXT,
            company_size TEXT,
            company_industry TEXT,
            url TEXT,
            score INTEGER DEFAULT 0,
            score_reason TEXT,
            greeting TEXT,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (job_id) REFERENCES jobs(id)
        );

        CREATE TABLE IF NOT EXISTS risk_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            detail TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS platform_access_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL DEFAULT 'boss',
            stage TEXT NOT NULL,
            action TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS platform_safety_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            reason TEXT NOT NULL,
            locked_until TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
        CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score);
        CREATE INDEX IF NOT EXISTS idx_history_job_id ON history(job_id);
        CREATE INDEX IF NOT EXISTS idx_risk_events_type ON risk_events(event_type);
        CREATE INDEX IF NOT EXISTS idx_platform_access_stage_action
            ON platform_access_events(stage, action, created_at);
    """)
    conn.commit()
    _migrate_v1_1(conn)
    _migrate_v1_2(conn)
    _migrate_v1_3(conn)
    _migrate_v1_4(conn)
    _migrate_v1_5(conn)
    _migrate_outsourcing(conn)
    _migrate_platform_access_events(conn)
    _migrate_employment_source(conn)
    _init_scoring_runs(conn)
    _init_collection_runs(conn)
    _init_collect_progress(conn)
    _init_score_traces(conn)


def migration_applied(conn: sqlite3.Connection, name: str) -> bool:
    """Return whether a one-time data backfill has already run on this database."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "name TEXT PRIMARY KEY, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
    )
    return conn.execute("SELECT 1 FROM schema_migrations WHERE name = ?", (name,)).fetchone() is not None


def mark_migration_applied(conn: sqlite3.Connection, name: str) -> None:
    """Record a completed one-time data backfill so it never runs again."""
    conn.execute("INSERT OR IGNORE INTO schema_migrations(name) VALUES (?)", (name,))
    conn.commit()


def job_exists(conn: sqlite3.Connection, job_id: str) -> bool:
    """Check if a job already exists in the database."""
    row = conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return row is not None


def job_identity_exists(
    conn: sqlite3.Connection,
    source_platform: str,
    source_job_id: str,
    *,
    legacy_job_id: str | None = None,
) -> bool:
    """Check a platform identity while retaining old BOSS id compatibility."""
    source_platform = str(source_platform or "boss").strip() or "boss"
    source_job_id = str(source_job_id or "").strip()
    if not source_job_id:
        return bool(legacy_job_id and job_exists(conn, str(legacy_job_id)))
    row = conn.execute(
        "SELECT 1 FROM jobs WHERE source_platform = ? AND source_job_id = ? LIMIT 1",
        (source_platform, source_job_id),
    ).fetchone()
    if row is not None:
        return True
    if source_platform == "boss":
        fallback_id = str(legacy_job_id or source_job_id)
        return job_exists(conn, fallback_id)
    return False


@lru_cache(maxsize=8192)
def _normalize_cross_platform_text(value: str) -> str:
    """Normalize company/title for cross-platform comparison.

    Platforms render the same posting with different width, case and
    spacing (e.g. ``ＡＢＣ 科技`` vs ``abc科技``); those differences must
    not defeat duplicate-delivery protection. Anything beyond that
    (company suffixes, title decorations) is left alone so distinct
    postings are not merged on a guess.
    """
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[\s\u200b-\u200d\ufeff]+", "", normalized)


def _normalize_cross_platform_city(value: Any) -> str:
    city = _normalize_cross_platform_text(str(value or ""))
    city = re.split(r"[·\-/（(]", city, maxsplit=1)[0]
    if len(city) > 2 and city.endswith("市"):
        city = city[:-1]
    return city


def cross_platform_delivered_duplicate_exists(
    conn: sqlite3.Connection,
    *,
    source_platform: Any,
    company: Any,
    title: Any,
    city: Any = "",
    exclude_job_id: str | None = None,
) -> bool:
    """True when the same posting was already delivered via another platform.

    Identity dedup (``job_identity_exists``) is per platform, so the same
    company/title collected from a second platform looks brand new and
    would be greeted/applied to again. Only an already-delivered match
    (sent or beyond) blocks: an undelivered copy on another platform is
    still a legitimate candidate, and a different city is a distinct
    posting. Blank company/title never matches, so malformed rows cannot
    block unrelated jobs. A delivered row counts even in the recycle
    bin -- recycling it does not undo the delivery.
    """
    company_key = _normalize_cross_platform_text(str(company or ""))
    title_key = _normalize_cross_platform_text(str(title or ""))
    if not company_key or not title_key:
        return False
    platform = str(source_platform or "boss").strip().casefold() or "boss"
    city_key = _normalize_cross_platform_city(city)
    placeholders = ",".join("?" for _ in DELIVERED_JOB_STATUSES)
    rows = conn.execute(
        f"SELECT id, source_platform, company, title, city FROM jobs WHERE status IN ({placeholders})",
        sorted(DELIVERED_JOB_STATUSES),
    ).fetchall()
    for row in rows:
        if exclude_job_id is not None and str(row["id"]) == exclude_job_id:
            continue
        other_platform = str(row["source_platform"] or "boss").strip().casefold() or "boss"
        if other_platform == platform:
            continue
        if _normalize_cross_platform_text(str(row["company"] or "")) != company_key:
            continue
        if _normalize_cross_platform_text(str(row["title"] or "")) != title_key:
            continue
        other_city = _normalize_cross_platform_city(row["city"])
        if city_key and other_city and city_key != other_city:
            continue
        return True
    return False


def _normalize_job_ids(job_ids: Any, *, required: bool = False) -> list[str]:
    if isinstance(job_ids, (str, bytes, dict)) or job_ids is None:
        values = [] if job_ids is None else None
    else:
        try:
            values = list(job_ids)
        except TypeError:
            values = None
    if values is None:
        raise ValueError("岗位 ID 必须是数组")
    normalized: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError("岗位 ID 必须是字符串")
        job_id = value.strip()
        if job_id and job_id not in normalized:
            normalized.append(job_id)
    if len(normalized) > MAX_JOB_IDS:
        raise ValueError(f"一次最多处理 {MAX_JOB_IDS} 个岗位")
    if required and not normalized:
        raise ValueError("岗位 ID 不能为空")
    return normalized


def query_jobs(
    conn: sqlite3.Connection,
    *,
    deleted: str = "active",
    job_ids: Any = None,
    limit: int | None = None,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Query jobs with a single active/recycle-bin semantic."""
    if deleted not in {"active", "only", "all"}:
        raise ValueError("deleted 参数无效")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500):
        raise ValueError("limit 参数无效")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset 参数无效")
    ids = None if job_ids is None else _normalize_job_ids(job_ids, required=True)
    conditions: list[str] = []
    params: list[Any] = []
    if deleted == "active":
        conditions.append("deleted_at IS NULL")
    elif deleted == "only":
        conditions.append("deleted_at IS NOT NULL")
    if ids is not None:
        conditions.append(f"id IN ({','.join('?' for _ in ids)})")
        params.extend(ids)
    where_sql = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    total = int(conn.execute(f"SELECT COUNT(*) AS cnt FROM jobs{where_sql}", params).fetchone()["cnt"])
    query_params = list(params)
    pagination = ""
    if limit is not None:
        pagination = " LIMIT ? OFFSET ?"
        query_params.extend([limit, offset])
    rows = conn.execute(
        f"SELECT * FROM jobs{where_sql} ORDER BY score DESC, created_at DESC{pagination}",
        query_params,
    ).fetchall()
    return [dict(row) for row in rows], total


def _job_rows_by_ids(conn: sqlite3.Connection, job_ids: list[str]) -> list[dict[str, Any]]:
    placeholders = ",".join("?" for _ in job_ids)
    return [dict(row) for row in conn.execute(f"SELECT * FROM jobs WHERE id IN ({placeholders})", job_ids).fetchall()]


def _history_protection_reasons(conn: sqlite3.Connection, job_id: str) -> list[str]:
    actions = {
        str(row["action"] or "").strip().lower()
        for row in conn.execute("SELECT action FROM history WHERE job_id = ?", (job_id,)).fetchall()
    }
    return ["历史中存在发送或回复证据"] if actions & DELETION_PROTECTED_HISTORY_ACTIONS else []


def _scoring_run_conflicts(
    conn: sqlite3.Connection, job_ids: set[str], *, include_paused: bool = True
) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    statuses = ('pending', 'running', 'stopping', 'paused') if include_paused else ('pending', 'running', 'stopping')
    placeholders = ','.join('?' for _ in statuses)
    rows = conn.execute(
        f"SELECT id, status, remaining_job_ids_json FROM scoring_runs WHERE status IN ({placeholders})",
        statuses,
    ).fetchall()
    for row in rows:
        try:
            remaining = json.loads(row["remaining_job_ids_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            remaining = []
        for job_id in sorted(job_ids & {str(value) for value in remaining if str(value)}):
            conflicts.append({
                "job_id": job_id,
                "reasons": ["独立评分任务仍在运行或等待恢复"],
                "scoring_run_id": str(row["id"]),
                "run_status": str(row["status"]),
            })
    return conflicts


def soft_delete_jobs(
    conn: sqlite3.Connection,
    job_ids: Any,
    *,
    confirmed: bool = False,
    reason: str = "用户移入回收站",
) -> dict[str, Any]:
    if confirmed is not True:
        raise JobDeletionConfirmationError("移入回收站需要 confirmed=true")
    ids = _normalize_job_ids(job_ids, required=True)
    # Paused runs have no writer; resume reselects jobs and skips recycled records.
    run_conflicts = _scoring_run_conflicts(conn, set(ids), include_paused=False)
    if run_conflicts:
        raise JobDeletionConflictError("岗位仍被评分任务引用，请先结束该评分任务", blocked=run_conflicts)
    rows = _job_rows_by_ids(conn, ids)
    found_ids = {str(row["id"]) for row in rows}
    active_rows = [row for row in rows if row.get("deleted_at") is None]
    delete_reason = str(reason or "用户移入回收站").strip()[:240]
    with conn:
        for row in active_rows:
            job_id = str(row["id"])
            conn.execute(
                "UPDATE jobs SET deleted_at = CURRENT_TIMESTAMP, deleted_reason = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND deleted_at IS NULL",
                (delete_reason, job_id),
            )
            conn.execute(
                "INSERT INTO history (job_id, action, detail) VALUES (?, 'soft_deleted', ?)",
                (job_id, delete_reason),
            )
    return {
        "requested_count": len(ids),
        "affected_count": len(active_rows),
        "not_found": [job_id for job_id in ids if job_id not in found_ids],
    }


def restore_jobs(conn: sqlite3.Connection, job_ids: Any, *, confirmed: bool = False) -> dict[str, Any]:
    if confirmed is not True:
        raise JobDeletionConfirmationError("恢复岗位需要 confirmed=true")
    ids = _normalize_job_ids(job_ids, required=True)
    rows = _job_rows_by_ids(conn, ids)
    found_ids = {str(row["id"]) for row in rows}
    deleted_rows = [row for row in rows if row.get("deleted_at") is not None]
    with conn:
        for row in deleted_rows:
            job_id = str(row["id"])
            conn.execute(
                "UPDATE jobs SET deleted_at = NULL, deleted_reason = NULL, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND deleted_at IS NOT NULL",
                (job_id,),
            )
            conn.execute(
                "INSERT INTO history (job_id, action, detail) VALUES (?, 'restored', ?)",
                (job_id, "用户从回收站恢复岗位"),
            )
    return {
        "requested_count": len(ids),
        "affected_count": len(deleted_rows),
        "not_found": [job_id for job_id in ids if job_id not in found_ids],
        "already_active": [str(row["id"]) for row in rows if row.get("deleted_at") is None],
    }


def mark_external_jobs_sent(conn: sqlite3.Connection, job_ids: Any, *, confirmed: bool = False) -> dict[str, Any]:
    """Record user-confirmed sends for collection-only platforms without automating them."""
    if confirmed is not True:
        raise JobDeletionConfirmationError("标记已发送需要 confirmed=true")
    ids = _normalize_job_ids(job_ids, required=True)
    rows = _job_rows_by_ids(conn, ids)
    found_ids = {str(row["id"]) for row in rows}
    not_found = [job_id for job_id in ids if job_id not in found_ids]
    if not_found:
        raise JobManualSentConflictError("存在不存在的岗位，未执行标记", not_found=not_found)

    completed_statuses = {"sent", "replied", "resume_sent", "needs_resume", "follow_up_sent"}
    already_sent: list[str] = []
    blocked: list[dict[str, Any]] = []
    pending_rows: list[dict[str, Any]] = []
    for row in rows:
        job_id = str(row["id"])
        reasons: list[str] = []
        platform = str(row.get("source_platform") or "boss")
        if row.get("deleted_at") is not None:
            reasons.append("岗位已进入回收站")
        if platform not in EXTERNAL_MANUAL_SEND_PLATFORMS:
            reasons.append("仅支持在外部招聘平台完成投递后手动标记已发送")
        if reasons:
            blocked.append({"job_id": job_id, "reasons": reasons})
        elif str(row.get("status") or "") in completed_statuses:
            already_sent.append(job_id)
        else:
            pending_rows.append(row)
    if blocked:
        raise JobManualSentConflictError("存在不允许手动标记的岗位，批量操作已整体拒绝", blocked=blocked)

    with conn:
        for row in pending_rows:
            job_id = str(row["id"])
            platform = str(row.get("source_platform") or "")
            platform_label = EXTERNAL_PLATFORM_LABELS.get(platform, platform)
            detail = f"用户在{platform_label}完成投递后手动标记"
            conn.execute(
                "UPDATE jobs SET status = 'sent', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND deleted_at IS NULL",
                (job_id,),
            )
            conn.execute(
                "INSERT INTO history (job_id, action, detail) VALUES (?, 'manual_sent', ?)",
                (job_id, detail),
            )
    return {
        "requested_count": len(ids),
        "affected_count": len(pending_rows),
        "already_sent": already_sent,
    }


def permanent_delete_jobs(
    conn: sqlite3.Connection,
    job_ids: Any,
    *,
    confirmed: bool = False,
    confirmation: str = "",
) -> dict[str, Any]:
    if confirmed is not True or confirmation != "PERMANENT_DELETE":
        raise JobDeletionConfirmationError("永久删除需要 confirmed=true 和 confirmation=PERMANENT_DELETE")
    ids = _normalize_job_ids(job_ids, required=True)
    run_conflicts = _scoring_run_conflicts(conn, set(ids))
    if run_conflicts:
        raise JobDeletionConflictError("岗位仍被评分任务引用，请先结束该评分任务", blocked=run_conflicts)
    rows = _job_rows_by_ids(conn, ids)
    found_ids = {str(row["id"]) for row in rows}
    not_found = [job_id for job_id in ids if job_id not in found_ids]
    if not_found:
        raise JobDeletionConflictError("存在不存在的岗位，未执行永久删除", not_found=not_found)
    not_deleted = [str(row["id"]) for row in rows if row.get("deleted_at") is None]
    if not_deleted:
        raise JobDeletionConflictError(
            "只能永久删除回收站中的岗位",
            blocked=[{"job_id": job_id, "reasons": ["岗位不在回收站"]} for job_id in not_deleted],
        )
    blocked: list[dict[str, Any]] = []
    for row in rows:
        reasons: list[str] = []
        if str(row.get("status") or "") in DELETION_PROTECTED_STATUSES:
            reasons.append(f"当前状态为 {row['status']}")
        reasons.extend(_history_protection_reasons(conn, str(row["id"])))
        if reasons:
            blocked.append({"job_id": str(row["id"]), "reasons": reasons})
    if blocked:
        raise JobDeletionConflictError("存在受保护岗位，批量永久删除已整体拒绝", blocked=blocked)
    with conn:
        placeholders = ",".join("?" for _ in ids)
        conn.execute(f"DELETE FROM history WHERE job_id IN ({placeholders})", ids)
        conn.execute(f"DELETE FROM score_traces WHERE job_id IN ({placeholders})", ids)
        cursor = conn.execute(f"DELETE FROM jobs WHERE id IN ({placeholders}) AND deleted_at IS NOT NULL", ids)
        if cursor.rowcount != len(ids):
            raise JobDeletionConflictError("永久删除数量校验失败，事务已回滚")
    return {"requested_count": len(ids), "affected_count": len(ids)}


def insert_job_if_new(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    *,
    rules: Rules | None = None,
    commit: bool = True,
) -> bool:
    """Insert a job atomically and return True only when a row was inserted.

    When ``rules`` is provided, the outsourcing detection columns are
    computed from the job and written alongside the row. When omitted, the
    built-in defaults are used so ad-hoc inserts (tests, replays) keep the
    table consistent without forcing every caller to plumb a Rules
    instance.
    """
    values = {
        "id": str(job.get("id") or ""),
        "title": str(job.get("title") or ""),
        "company": str(job.get("company") or ""),
        "salary": job.get("salary", ""),
        "city": job.get("city", ""),
        "experience": job.get("experience", ""),
        "education": job.get("education", ""),
        "recruitment_type": (
            job.get("recruitment_type")
            if job.get("recruitment_type") in {"campus", "experienced"}
            else "unknown"
        ),
        "jd": job.get("jd", ""),
        "hr_name": job.get("hr_name", ""),
        "hr_title": job.get("hr_title", ""),
        "hr_active": job.get("hr_active", ""),
        "company_size": job.get("company_size", ""),
        "company_industry": job.get("company_industry", ""),
        "url": job.get("url", ""),
        "source_platform": str(job.get("source_platform") or "boss"),
        "source_job_id": str(job.get("source_job_id") or "") or None,
        "source_keyword": job.get("source_keyword", ""),
        "source_city_code": job.get("source_city_code", ""),
        "employment_source": (
            BOSS_INTERNSHIP_CARD
            if str(job.get("source_platform") or "boss") == "boss"
            and job.get("employment_source") == BOSS_INTERNSHIP_CARD
            else None
        ),
    }
    os_columns = compute_outsourcing_columns(values, rules or _default_outsourcing_rules())
    values.update({
        "outsourcing_level": os_columns["outsourcing_level"],
        "outsourcing_confirmed": os_columns["outsourcing_confirmed"],
        "outsourcing_matches": os_columns["outsourcing_matches"],
        "outsourcing_layers": os_columns["outsourcing_layers"],
        "outsourcing_updated_at": os_columns["outsourcing_updated_at"],
        "outsourcing_rules_version": os_columns["outsourcing_rules_version"],
    })
    cursor = conn.execute(
        """
        INSERT OR IGNORE INTO jobs (
            id, title, company, salary, city, experience, education, recruitment_type, jd,
            hr_name, hr_title, hr_active, company_size, company_industry, url,
            source_platform, source_job_id, source_keyword, source_city_code, employment_source,
            outsourcing_level, outsourcing_confirmed, outsourcing_matches,
            outsourcing_layers, outsourcing_updated_at, outsourcing_rules_version
        ) VALUES (
            :id, :title, :company, :salary, :city, :experience, :education, :recruitment_type, :jd,
            :hr_name, :hr_title, :hr_active, :company_size, :company_industry, :url,
            :source_platform, :source_job_id, :source_keyword, :source_city_code, :employment_source,
            :outsourcing_level, :outsourcing_confirmed, :outsourcing_matches,
            :outsourcing_layers, :outsourcing_updated_at, :outsourcing_rules_version
        )
        """,
        values,
    )
    if commit:
        conn.commit()
    return cursor.rowcount == 1


def insert_job(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    *,
    rules: Rules | None = None,
) -> bool:
    """Backward-compatible insert entry point; returns whether it was new."""
    return insert_job_if_new(conn, job, rules=rules)


def update_job_score(
    conn: sqlite3.Connection,
    job_id: str,
    score: int,
    reason: str,
    *,
    expected_status: str | None = None,
    target_status: str | None = None,
) -> bool:
    """Update job matching score, optionally as a status compare-and-swap.

    With ``expected_status`` the write only lands while the job still has the
    status captured when it was selected for scoring, so a job that moved on
    meanwhile (e.g. already ``sent``) is never overwritten back to
    ``ready``/``filtered``. ``target_status`` is written in the same UPDATE,
    so score and status change atomically. Returns whether a row was updated.
    """
    assignments = "score = ?, score_reason = ?"
    params: list[Any] = [score, reason]
    if target_status is not None:
        assignments += ", status = ?"
        params.append(target_status)
    where = "id = ? AND deleted_at IS NULL"
    params.append(job_id)
    if expected_status is not None:
        where += " AND status = ?"
        params.append(expected_status)
    cursor = conn.execute(
        f"UPDATE jobs SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE {where}",
        params,
    )
    conn.commit()
    return cursor.rowcount == 1


def persist_job_score_and_trace(
    conn: sqlite3.Connection,
    job_id: str,
    score: int,
    reason: str,
    trace: dict[str, Any],
    *,
    expected_status: str | None = None,
    target_status: str | None = None,
) -> bool:
    """Atomically persist a completed structured score and its safe explanation trace.

    With ``expected_status`` this is a compare-and-swap on the status captured
    when the job was selected: if the job has since moved on (e.g. already
    ``sent`` while the AI call was in flight), nothing is written and
    ``False`` is returned instead of overwriting the newer status.
    ``target_status`` is applied in the same UPDATE. A missing or recycled
    job still raises ``ValueError``.
    """
    trace_json = json.dumps(trace, ensure_ascii=False, separators=(",", ":"))
    assignments = "score = ?, score_reason = ?"
    params: list[Any] = [score, reason]
    if target_status is not None:
        assignments += ", status = ?"
        params.append(target_status)
    where = "id = ? AND deleted_at IS NULL"
    params.append(job_id)
    if expected_status is not None:
        where += " AND status = ?"
        params.append(expected_status)
    with conn:
        cursor = conn.execute(
            f"UPDATE jobs SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE {where}",
            params,
        )
        if cursor.rowcount == 0:
            row = conn.execute(
                "SELECT deleted_at FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None or row["deleted_at"] is not None:
                raise ValueError("岗位不存在或已进入回收站，未保存评分追踪")
            return False
        conn.execute(
            """
            INSERT INTO score_traces (job_id, schema_version, trace_json)
            VALUES (?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                schema_version = excluded.schema_version,
                trace_json = excluded.trace_json,
                updated_at = CURRENT_TIMESTAMP
            """,
            (job_id, int(trace.get("schema_version", 1)), trace_json),
        )
    return True


def persist_agent_evaluations(conn: sqlite3.Connection, evaluations: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Persist validated Agent scores without allowing a delivery-state overwrite."""
    job_ids = [str(evaluation["job_id"]) for evaluation in evaluations]
    placeholders = ",".join("?" for _ in job_ids)
    rows = {
        str(row["id"]): dict(row)
        for row in conn.execute(
            f"SELECT id, status, deleted_at FROM jobs WHERE id IN ({placeholders})", job_ids
        ).fetchall()
    }
    missing = [job_id for job_id in job_ids if job_id not in rows]
    blocked = [
        job_id for job_id in job_ids
        if job_id in rows and (rows[job_id]["deleted_at"] is not None or rows[job_id]["status"] != "pending")
    ]
    if missing:
        raise ValueError("存在不存在的岗位，未保存 Agent 评估：" + "、".join(missing))
    if blocked:
        raise ValueError("只能评估未评分的待处理岗位：" + "、".join(blocked))

    ready: list[str] = []
    filtered: list[str] = []
    with conn:
        for evaluation in evaluations:
            job_id = str(evaluation["job_id"])
            passed = bool(evaluation["passed"])
            status = "ready" if passed else "filtered"
            cursor = conn.execute(
                "UPDATE jobs SET score = ?, score_reason = ?, greeting = ?, status = ?, "
                "greeting_original = ?, greeting_optimized = NULL, greeting_style_issues = '[]', "
                "greeting_selection = 'generated', greeting_reviewed_at = NULL, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending' AND deleted_at IS NULL",
                (
                    int(evaluation["score"]),
                    str(evaluation["reason"]),
                    str(evaluation["greeting"]) if passed else None,
                    status,
                    str(evaluation["greeting"]) if passed else None,
                    job_id,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("岗位状态已变化，未保存 Agent 评估")
            trace = evaluation["trace"]
            conn.execute(
                """
                INSERT INTO score_traces (job_id, schema_version, trace_json)
                VALUES (?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    schema_version = excluded.schema_version,
                    trace_json = excluded.trace_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    job_id,
                    int(trace.get("schema_version", 1)),
                    json.dumps(trace, ensure_ascii=False, separators=(",", ":")),
                ),
            )
            detail = json.dumps(
                {"source": "local_agent", "score": int(evaluation["score"]), "status": status},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            conn.execute(
                "INSERT INTO history (job_id, action, detail) VALUES (?, 'agent_evaluated', ?)",
                (job_id, detail),
            )
            (ready if passed else filtered).append(job_id)
    return {"ready": ready, "filtered": filtered}


def get_score_trace(conn: sqlite3.Connection, job_id: str) -> tuple[bool, dict[str, Any] | None]:
    """Return whether a trace row exists and its parsed object, if it is valid JSON."""
    row = conn.execute("SELECT trace_json FROM score_traces WHERE job_id = ?", (job_id,)).fetchone()
    if row is None:
        return False, None
    try:
        trace = json.loads(row["trace_json"])
    except (TypeError, json.JSONDecodeError):
        return True, None
    return True, trace if isinstance(trace, dict) else None


def update_job_greeting(conn: sqlite3.Connection, job_id: str, greeting: str) -> None:
    """Update job greeting message."""
    conn.execute(
        "UPDATE jobs SET greeting = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND deleted_at IS NULL",
        (greeting, job_id)
    )
    conn.commit()


def save_generated_greeting_preview(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    original: str,
    optimized: str | None,
    style_issues: list[str],
    selected_greeting: str,
    selection: str,
    expected_greeting: str = "",
    expected_status: str = "",
) -> bool:
    """Save variants and ready status atomically, only for the unreviewed snapshot."""
    status_sql, status_params = _status_placeholders(GREETING_ALLOWED_STATUSES)
    conditions = [
        "id = ?", "deleted_at IS NULL", "greeting_reviewed_at IS NULL",
        f"status IN ({status_sql})", "COALESCE(greeting, '') = ?",
    ]
    params: list[Any] = [
        selected_greeting, original, optimized,
        json.dumps(style_issues, ensure_ascii=False), selection,
        job_id, *status_params, expected_greeting,
    ]
    if expected_status:
        conditions.append("status = ?")
        params.append(expected_status)
    cursor = conn.execute(
        f"""
        UPDATE jobs
        SET greeting = ?, greeting_original = ?, greeting_optimized = ?,
            greeting_style_issues = ?, greeting_selection = ?,
            status = 'ready', updated_at = CURRENT_TIMESTAMP
        WHERE {' AND '.join(conditions)}
        """,
        params,
    )
    conn.commit()
    return cursor.rowcount == 1


def select_job_greeting(
    conn: sqlite3.Connection,
    job_id: str,
    selection: str,
    *,
    edited_greeting: str = "",
    confirmed: bool = False,
) -> dict[str, Any]:
    """Apply an explicit greeting choice and lock it against later generation."""
    if confirmed is not True:
        raise ValueError("选择招呼语需要 confirmed=true")
    if selection not in {"original", "optimized", "edited"}:
        raise ValueError("招呼语选择无效")

    row = conn.execute(
        """
        SELECT * FROM jobs
        WHERE id = ? AND deleted_at IS NULL
        """,
        (job_id,),
    ).fetchone()
    if row is None:
        raise KeyError(job_id)
    record = dict(row)
    status = str(record.get("status") or "")
    if status in DELETION_PROTECTED_STATUSES:
        raise ValueError("已发送或已回复岗位不能修改招呼语")
    if status not in {"ready", "approved", "error"}:
        raise ValueError("当前岗位状态不能修改招呼语")

    if selection == "original":
        greeting = str(record.get("greeting_original") or record.get("greeting") or "").strip()
    elif selection == "optimized":
        greeting = str(record.get("greeting_optimized") or "").strip()
    else:
        greeting = str(edited_greeting or "").strip()
    if not greeting:
        raise ValueError("所选招呼语为空")
    if len(greeting) > 300:
        raise ValueError("招呼语不能超过300字")

    action_labels = {
        "original": "保留原始招呼语",
        "optimized": "采用优化招呼语",
        "edited": "采用手动编辑招呼语",
    }
    with conn:
        cursor = conn.execute(
            """
            UPDATE jobs
            SET greeting = ?,
                greeting_selection = ?,
                greeting_reviewed_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND deleted_at IS NULL AND status = ?
              AND greeting IS ? AND greeting_original IS ? AND greeting_optimized IS ?
              AND greeting_reviewed_at IS ?
            """,
            (greeting, selection, job_id, status, record.get("greeting"),
             record.get("greeting_original"), record.get("greeting_optimized"),
             record.get("greeting_reviewed_at")),
        )
        if cursor.rowcount != 1:
            raise ValueError("岗位或招呼语已变化，请刷新后重新确认")
        conn.execute(
            "INSERT INTO history (job_id, action, detail) VALUES (?, 'greeting_selected', ?)",
            (job_id, action_labels[selection]),
        )
    updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return dict(updated) if updated is not None else {}


def _status_placeholders(statuses: set[str]) -> tuple[str, list[str]]:
    ordered = sorted(statuses)
    return ",".join("?" for _ in ordered), ordered


def save_generated_greeting(
    conn: sqlite3.Connection,
    job_id: str,
    greeting: str,
    *,
    expected_greeting: str = "",
    expected_status: str = "",
) -> bool:
    """Save a single generated variant with the same snapshot/review protections."""
    return save_generated_greeting_preview(
        conn, job_id, original=greeting, optimized=None, style_issues=[],
        selected_greeting=greeting, selection="generated",
        expected_greeting=expected_greeting, expected_status=expected_status,
    )


def mark_existing_greeting_ready(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    expected_greeting: str,
    expected_status: str = "",
) -> bool:
    """Preserve existing text and make it ready only while the snapshot still matches.

    ``expected_status`` pins the status observed when the job was read, so an
    allowed-status transition (e.g. approved -> error) between read and write is
    rejected instead of silently reviving the job to ready.
    """
    status_sql, status_params = _status_placeholders(GREETING_ALLOWED_STATUSES)
    conditions = [
        "id = ?",
        "deleted_at IS NULL",
        f"status IN ({status_sql})",
        "COALESCE(greeting, '') = ?",
    ]
    params: list[Any] = [job_id, *status_params, expected_greeting]
    if expected_status:
        conditions.append("status = ?")
        params.append(expected_status)
    cursor = conn.execute(
        f"""
        UPDATE jobs SET status = 'ready', updated_at = CURRENT_TIMESTAMP
        WHERE {' AND '.join(conditions)}
        """,
        params,
    )
    conn.commit()
    return cursor.rowcount == 1


def edit_job_greeting(
    conn: sqlite3.Connection,
    job_id: str,
    greeting: str,
    *,
    expected_status: str | None = None,
) -> bool:
    """Atomically edit a greeting and append history while the job remains editable."""
    status_sql, status_params = _status_placeholders(GREETING_ALLOWED_STATUSES)
    conditions = ["id = ?", "deleted_at IS NULL", f"status IN ({status_sql})"]
    params: list[Any] = [greeting, job_id, *status_params]
    if expected_status is not None:
        conditions.append("status = ?")
        params.append(expected_status)
    with conn:
        cursor = conn.execute(
            f"UPDATE jobs SET greeting = ?, greeting_selection = 'edited', greeting_reviewed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE {' AND '.join(conditions)}",
            params,
        )
        if cursor.rowcount != 1:
            return False
        conn.execute(
            "INSERT INTO history (job_id, action, detail) VALUES (?, 'greeting_edited', ?)",
            (job_id, "Web Dashboard 编辑招呼语"),
        )
    return True


def edit_jobs_greeting(
	conn: sqlite3.Connection,
	job_ids: Any,
	greeting: str,
) -> list[str]:
	"""Apply one manually confirmed greeting to several editable jobs atomically."""
	ids = _normalize_job_ids(job_ids, required=True)
	text = str(greeting or "").strip()
	if not text:
		raise ValueError("招呼语不能为空")
	if len(text) > 300:
		raise ValueError("招呼语不能超过300字")

	placeholders = ",".join("?" for _ in ids)
	rows = conn.execute(
		f"SELECT id, status, greeting_selection FROM jobs WHERE id IN ({placeholders}) AND deleted_at IS NULL",
		ids,
	).fetchall()
	by_id = {str(row["id"]): row for row in rows}
	missing = [job_id for job_id in ids if job_id not in by_id]
	if missing:
		raise ValueError("有岗位不存在或已进入回收站")
	blocked = [
		str(row["id"])
		for row in rows
		if str(row["status"] or "") not in GREETING_ALLOWED_STATUSES
		or str(row["greeting_selection"] or "") == "pending"
	]
	if blocked:
		raise ValueError("有岗位尚未确认或当前不能修改招呼语，请刷新后重试")

	status_sql, status_params = _status_placeholders(GREETING_ALLOWED_STATUSES)
	with conn:
		cursor = conn.execute(
			f"""
			UPDATE jobs
			SET greeting = ?, greeting_selection = 'edited',
				greeting_reviewed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
			WHERE id IN ({placeholders}) AND deleted_at IS NULL
			  AND status IN ({status_sql})
			  AND COALESCE(greeting_selection, '') != 'pending'
			""",
			[text, *ids, *status_params],
		)
		if cursor.rowcount != len(ids):
			raise ValueError("岗位状态已变化，招呼语未保存，请刷新后重试")
		conn.executemany(
			"INSERT INTO history (job_id, action, detail) VALUES (?, 'greeting_edited', ?)",
			[(job_id, "Web Dashboard 批量编辑招呼语") for job_id in ids],
		)
	return ids


def reject_jobs(
    conn: sqlite3.Connection,
    job_ids: Any,
    *,
    expected_statuses: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Reject a batch atomically; any missing, deleted, or stale job aborts the whole batch."""
    ids = _normalize_job_ids(job_ids, required=True)
    conn.execute("BEGIN IMMEDIATE")
    rows = _job_rows_by_ids(conn, ids)
    by_id = {str(row["id"]): row for row in rows}
    invalid_ids = [
        job_id
        for job_id in ids
        if job_id not in by_id
        or by_id[job_id].get("deleted_at") is not None
        or str(by_id[job_id].get("status") or "") not in REJECT_ALLOWED_STATUSES
        or (
            expected_statuses is not None
            and str(by_id[job_id].get("status") or "") != str(expected_statuses.get(job_id) or "")
        )
    ]
    if invalid_ids:
        conn.rollback()
        return {"affected_count": 0, "invalid_ids": invalid_ids}

    status_sql, status_params = _status_placeholders(REJECT_ALLOWED_STATUSES)
    placeholders = ",".join("?" for _ in ids)
    try:
        with conn:
            cursor = conn.execute(
                f"""
                UPDATE jobs SET status = 'rejected', updated_at = CURRENT_TIMESTAMP
                WHERE id IN ({placeholders})
                  AND deleted_at IS NULL
                  AND status IN ({status_sql})
                """,
                [*ids, *status_params],
            )
            if cursor.rowcount != len(ids):
                raise sqlite3.IntegrityError("岗位状态已变化，放弃操作已回滚")
            conn.executemany(
                "INSERT INTO history (job_id, action, detail) VALUES (?, 'rejected', ?)",
                [(job_id, "Web Dashboard 放弃投递") for job_id in ids],
            )
    except sqlite3.IntegrityError:
        return {"affected_count": 0, "invalid_ids": ids}
    return {"affected_count": len(ids), "invalid_ids": []}


def update_job_status(conn: sqlite3.Connection, job_id: str, status: str) -> None:
    """Update job status."""
    conn.execute(
        "UPDATE jobs SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND deleted_at IS NULL",
        (status, job_id)
    )
    conn.commit()


def update_jobs_manual_status(conn: sqlite3.Connection, job_ids: Any, status: str) -> dict[str, Any]:
    """Update active jobs atomically, preserving concurrent send/reply changes."""
    ids = _normalize_job_ids(job_ids, required=True)
    target = str(status or "").strip()
    if target not in MANUAL_STATUS_TARGETS:
        raise ValueError("不支持的手动岗位状态")
    with conn:
        # The web lock cannot exclude separate CLI/monitor database connections.
        conn.execute("BEGIN IMMEDIATE")
        rows = _job_rows_by_ids(conn, ids)
        by_id = {str(row["id"]): row for row in rows}
        if any(
            job_id not in by_id
            or by_id[job_id].get("deleted_at") is not None
            or str(by_id[job_id].get("status") or "") in MANUAL_STATUS_PROTECTED
            for job_id in ids
        ):
            raise ValueError("存在不能手动修改状态的岗位")
        changed = [job_id for job_id in ids if str(by_id[job_id].get("status") or "") != target]
        for job_id in changed:
            previous = str(by_id[job_id].get("status") or "")
            cursor = conn.execute(
                "UPDATE jobs SET status = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND deleted_at IS NULL AND COALESCE(status, '') = ?",
                (target, job_id, previous),
            )
            if cursor.rowcount != 1:
                raise ValueError("岗位状态已变化，手动修改已回滚")
            conn.execute(
                "INSERT INTO history (job_id, action, detail) VALUES (?, 'status_changed', ?)",
                (job_id, f"用户手动将状态从 {previous or '未知'} 修改为 {target}"),
            )
    return {
        "requested_count": len(ids),
        "affected_count": len(changed),
        "unchanged": [job_id for job_id in ids if job_id not in changed],
    }


def add_history(conn: sqlite3.Connection, job_id: str, action: str, detail: str = "") -> None:
    """Add a history record."""
    conn.execute(
        "INSERT INTO history (job_id, action, detail) VALUES (?, ?, ?)",
        (job_id, action, detail)
    )
    conn.commit()


def update_job_last_error(
    conn: sqlite3.Connection,
    job_id: str,
    error_detail: str,
    error_code: str = "",
) -> None:
    """Persist the latest send-failure reason + code so lists can surface and classify it."""
    conn.execute(
        "UPDATE jobs SET last_error = ?, last_error_code = ?, "
        "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND deleted_at IS NULL",
        (error_detail, error_code, job_id)
    )
    conn.commit()


def get_jobs_by_status(conn: sqlite3.Connection, status: str) -> list[dict]:
    """Get all jobs with a given status."""
    rows = conn.execute(
        "SELECT * FROM jobs WHERE status = ? AND deleted_at IS NULL ORDER BY score DESC", (status,)
    ).fetchall()
    return [dict(row) for row in rows]


def get_jobs_pending_confirmation(conn: sqlite3.Connection) -> list[dict]:
    """Get selected jobs whose greeting workflow is not complete."""
    rows = conn.execute("""
        SELECT * FROM jobs
        WHERE status IN ('ready', 'approved')
          AND deleted_at IS NULL
          AND (greeting IS NULL OR TRIM(greeting) = ''
               OR (status = 'ready' AND EXISTS (
                   SELECT 1 FROM history AS evaluation
                   WHERE evaluation.job_id = jobs.id AND evaluation.action = 'agent_evaluated'
                     AND NOT EXISTS (
                         SELECT 1 FROM history AS approval
                         WHERE approval.job_id = jobs.id AND approval.action = 'approved'
                           AND approval.id > evaluation.id
                     )
               )))
        ORDER BY score DESC
    """).fetchall()
    return [dict(row) for row in rows]


def get_jobs_ready_to_send(
    conn: sqlite3.Connection,
    *,
    include_pending_review: bool = False,
) -> list[dict]:
    """Get jobs that have generated greetings and are ready to send."""
    review_filter = "" if include_pending_review else "AND greeting_selection != 'pending'"
    rows = conn.execute(f"""
        SELECT * FROM jobs
        WHERE status IN ('ready', 'approved')
          AND deleted_at IS NULL
          AND greeting IS NOT NULL
          AND TRIM(greeting) != ''
          {review_filter}
          AND (status = 'approved' OR NOT EXISTS (
              SELECT 1 FROM history AS evaluation
                   WHERE evaluation.job_id = jobs.id AND evaluation.action = 'agent_evaluated'
                     AND NOT EXISTS (
                         SELECT 1 FROM history AS approval
                         WHERE approval.job_id = jobs.id AND approval.action = 'approved'
                           AND approval.id > evaluation.id
                     )
          ))
        ORDER BY score DESC
    """).fetchall()
    # A copy collected before the same posting was delivered through
    # another platform must not be greeted a second time.
    return [
        job for job in (dict(row) for row in rows)
        if not cross_platform_delivered_duplicate_exists(
            conn,
            source_platform=job.get("source_platform"),
            company=job.get("company"),
            title=job.get("title"),
            city=job.get("city"),
            exclude_job_id=str(job["id"]),
        )
    ]


def get_jobs_with_send_errors(conn: sqlite3.Connection) -> list[dict]:
    """Get jobs where greeting sending failed and can be retried."""
    rows = conn.execute("""
        SELECT * FROM jobs
        WHERE status = 'error'
          AND deleted_at IS NULL
          AND greeting IS NOT NULL
          AND TRIM(greeting) != ''
        ORDER BY updated_at DESC, score DESC
    """).fetchall()
    return [dict(row) for row in rows]


def get_pending_scored_jobs(conn: sqlite3.Connection, threshold: int = 60) -> list[dict]:
    """Get jobs that passed scoring and are pending confirmation."""
    rows = conn.execute(
        "SELECT * FROM jobs WHERE status = 'scored' AND deleted_at IS NULL AND score >= ? ORDER BY score DESC",
        (threshold,)
    ).fetchall()
    return [dict(row) for row in rows]


def get_stats(conn: sqlite3.Connection) -> dict[str, int]:
    """Get job status statistics."""
    rows = conn.execute(
        "SELECT status, COUNT(*) as cnt FROM jobs WHERE deleted_at IS NULL GROUP BY status"
    ).fetchall()
    return {row["status"]: row["cnt"] for row in rows}


def _migrate_v1_1(conn: sqlite3.Connection) -> None:
    """Add v1.1 columns if they don't exist."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    if "quick_score" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN quick_score INTEGER DEFAULT 0")
    if "resume_path" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN resume_path TEXT DEFAULT NULL")
    conn.commit()


def _migrate_v1_2(conn: sqlite3.Connection) -> None:
    """Add recycle-bin metadata without rebuilding or rewriting job rows."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    if "deleted_at" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN deleted_at TIMESTAMP NULL")
    if "deleted_reason" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN deleted_reason TEXT NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_deleted_at ON jobs(deleted_at)")
    conn.commit()


def _migrate_v1_3(conn: sqlite3.Connection) -> None:
    """Add source identity columns without rewriting existing BOSS ids."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    additions = {
        "source_platform": "TEXT NOT NULL DEFAULT 'boss'",
        "source_job_id": "TEXT NULL",
        "source_keyword": "TEXT NULL",
        "source_city_code": "TEXT NULL",
    }
    for name, definition in additions.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_source_identity
        ON jobs(source_platform, source_job_id)
        WHERE source_job_id IS NOT NULL AND TRIM(source_job_id) <> ''
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_source_platform ON jobs(source_platform)")
    conn.commit()


def _migrate_v1_4(conn: sqlite3.Connection) -> None:
    """Add education and recruitment-type fields without aggressive inference.

    Both UPDATE statements below keep the original value when no keyword matches,
    and recruitment_type defaults to 'unknown', which its CASE also returns. Rows
    therefore stay eligible for the WHERE clause forever, so without the one-time
    guard every get_db() call rewrote the whole jobs table.
    """
    cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    if "education" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN education TEXT")
    if "recruitment_type" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN recruitment_type TEXT DEFAULT 'unknown'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_recruitment_type ON jobs(recruitment_type)")
    conn.commit()
    if migration_applied(conn, "v1_4"):
        return
    searchable = "COALESCE(title, '') || ' ' || COALESCE(jd, '') || ' ' || COALESCE(experience, '')"
    conn.execute(f"""
        UPDATE jobs SET education = CASE
            WHEN {searchable} LIKE '%博士%' THEN '博士'
            WHEN {searchable} LIKE '%硕士%' THEN '硕士'
            WHEN {searchable} LIKE '%本科%' THEN '本科'
            WHEN {searchable} LIKE '%大专%' OR {searchable} LIKE '%专科%' THEN '大专'
            WHEN {searchable} LIKE '%学历不限%' OR {searchable} LIKE '%不限学历%' THEN '不限'
            ELSE education
        END
        WHERE education IS NULL OR TRIM(education) = ''
    """)
    conn.execute(f"""
        UPDATE jobs SET recruitment_type = CASE
            WHEN {searchable} LIKE '%校招%' OR {searchable} LIKE '%校园招聘%'
              OR {searchable} LIKE '%应届%' OR {searchable} LIKE '%毕业生%'
              OR {searchable} LIKE '%管培生%' OR {searchable} LIKE '%实习生%' THEN 'campus'
            WHEN {searchable} LIKE '%社招%' OR {searchable} LIKE '%社会招聘%' THEN 'experienced'
            ELSE 'unknown'
        END
        WHERE recruitment_type IS NULL OR TRIM(recruitment_type) = '' OR recruitment_type = 'unknown'
    """)
    mark_migration_applied(conn, "v1_4")


def _migrate_v1_5(conn: sqlite3.Connection) -> None:
    """Add failure-reason, resume review, and greeting preview/selection metadata columns (non-destructive)."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    additions = {
        "last_error": "TEXT",
        "last_error_code": "TEXT",
        "resume_source_path": "TEXT NULL",
        "resume_image_path": "TEXT NULL",
        "resume_review_status": "TEXT NOT NULL DEFAULT 'missing'",
        "resume_generation_source": "TEXT NULL",
        "resume_failure_reason": "TEXT NULL",
        "resume_reviewed_at": "TIMESTAMP NULL",
        "greeting_original": "TEXT NULL",
        "greeting_optimized": "TEXT NULL",
        "greeting_style_issues": "TEXT NOT NULL DEFAULT '[]'",
        "greeting_selection": "TEXT NOT NULL DEFAULT 'legacy'",
        "greeting_reviewed_at": "TIMESTAMP NULL",
    }
    for name, definition in additions.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
    conn.commit()


def _migrate_outsourcing(conn: sqlite3.Connection) -> None:
    """Add outsourcing columns, independently of main's numbered migrations.

    First-time backfill uses defaults. Config-aware collection and display
    entry points refresh all rows with their current rules before use.
    """
    cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    additions = {
        "outsourcing_level": "TEXT DEFAULT 'clean'",
        "outsourcing_confirmed": "INTEGER DEFAULT 0",
        "outsourcing_matches": "TEXT",
        "outsourcing_layers": "TEXT",
        "outsourcing_updated_at": "TIMESTAMP",
        "outsourcing_rules_version": "TEXT",
    }
    for name, definition in additions.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_outsourcing_level ON jobs(outsourcing_level)")
    conn.commit()
    if additions.keys() - cols:
        recompute_outsourcing(conn, _default_outsourcing_rules())


def recompute_outsourcing(conn: sqlite3.Connection, rules: Rules) -> int:
    """Atomically refresh existing rows using the same rules as new inserts.

    All rows, including recycled ones, use current configuration. Only
    outdated rule versions or invalid timestamps need computation. Repeated
    reads preserve timestamps and never change workflow/history data.
    """
    changed = 0
    with conn:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE outsourcing_rules_version IS NOT ? "
            "OR datetime(outsourcing_updated_at) IS NULL",
            (rules_version(rules),),
        ).fetchall()
        for row in rows:
            data = compute_outsourcing_columns(dict(row), rules)
            conn.execute(
                """
                UPDATE jobs SET outsourcing_level = :outsourcing_level,
                    outsourcing_confirmed = :outsourcing_confirmed,
                    outsourcing_matches = :outsourcing_matches,
                    outsourcing_layers = :outsourcing_layers,
                    outsourcing_updated_at = :outsourcing_updated_at,
                    outsourcing_rules_version = :outsourcing_rules_version
                WHERE id = :id
                """,
                {**data, "id": row["id"]},
            )
            changed += 1
    return changed


def _migrate_platform_access_events(conn: sqlite3.Connection) -> None:
    """Scope PR #66 access counters to a platform without losing old BOSS events."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(platform_access_events)").fetchall()}
    if "platform" not in cols:
        conn.execute("ALTER TABLE platform_access_events ADD COLUMN platform TEXT NOT NULL DEFAULT 'boss'")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_platform_access_platform_stage_action "
        "ON platform_access_events(platform, stage, action, created_at)"
    )
    conn.commit()


def _migrate_employment_source(conn: sqlite3.Connection) -> None:
    """Persist collector-only employment evidence (#308)."""
    def column_names() -> set[str]:
        return {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}

    if "employment_source" not in column_names():
        try:
            conn.execute("ALTER TABLE jobs ADD COLUMN employment_source TEXT NULL")
        except sqlite3.OperationalError as exc:
            # Two connections can both observe the missing column and then add it.
            # Keep going only when this column is now present. Any other migration
            # error, including a duplicate of a different column, still propagates.
            if "duplicate column name" not in str(exc).lower() or "employment_source" not in column_names():
                raise
    conn.commit()


def _init_scoring_runs(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS scoring_runs (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            status TEXT NOT NULL,
            options_json TEXT NOT NULL,
            remaining_job_ids_json TEXT NOT NULL,
            progress_json TEXT NOT NULL,
            pause_reason TEXT,
            error TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            finished_at TIMESTAMP NULL
        );
        CREATE INDEX IF NOT EXISTS idx_scoring_runs_status ON scoring_runs(status);
        """
    )
    conn.commit()


def _init_collection_runs(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS collection_runs (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            status TEXT NOT NULL,
            options_json TEXT NOT NULL,
            platform_states_json TEXT NOT NULL,
            collected_job_ids_json TEXT NOT NULL,
            current_platform TEXT,
            stop_reason TEXT,
            error TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            finished_at TIMESTAMP NULL
        );
        CREATE INDEX IF NOT EXISTS idx_collection_runs_status ON collection_runs(status);
        """
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(collection_runs)")}
    if "boss_checkpoint_json" not in columns:
        conn.execute("ALTER TABLE collection_runs ADD COLUMN boss_checkpoint_json TEXT NOT NULL DEFAULT '{}'")
    if "session_id" not in columns:
        conn.execute("ALTER TABLE collection_runs ADD COLUMN session_id TEXT")
    if "session_round" not in columns:
        conn.execute("ALTER TABLE collection_runs ADD COLUMN session_round INTEGER")
    conn.executescript("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_collection_session_round ON collection_runs(session_id, session_round);
        CREATE TABLE IF NOT EXISTS collection_sessions (
            id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            options_json TEXT NOT NULL,
            state_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()


def _init_score_traces(conn: sqlite3.Connection) -> None:
    """Create the current-score explanation store without rewriting existing jobs."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS score_traces (
            job_id TEXT PRIMARY KEY,
            schema_version INTEGER NOT NULL,
            trace_json TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (job_id) REFERENCES jobs(id)
        );
        """
    )
    conn.commit()


def update_job_quick_score(
    conn: sqlite3.Connection,
    job_id: str,
    quick_score: int,
    *,
    expected_status: str | None = None,
) -> bool:
    """Update job quick (pre-filter) score; see update_job_score for the CAS contract."""
    where = "id = ? AND deleted_at IS NULL"
    params: list[Any] = [quick_score, job_id]
    if expected_status is not None:
        where += " AND status = ?"
        params.append(expected_status)
    cursor = conn.execute(
        f"UPDATE jobs SET quick_score = ?, updated_at = CURRENT_TIMESTAMP WHERE {where}",
        params,
    )
    conn.commit()
    return cursor.rowcount == 1


def reset_ai_filtered_jobs(conn: sqlite3.Connection) -> int:
    """Move only AI-scored low-match jobs back to the pending queue."""
    cursor = conn.execute("""
        UPDATE jobs
        SET status = 'pending', score = 0, score_reason = NULL, updated_at = CURRENT_TIMESTAMP
        WHERE status = 'filtered'
          AND deleted_at IS NULL
          AND COALESCE(score_reason, '') != ''
          AND score_reason NOT LIKE '预筛不通过:%'
          AND score_reason NOT LIKE 'AI评分失败:%'
          AND score_reason NOT LIKE 'AI 评分失败:%'
          AND score_reason NOT LIKE '评分失败:%'
    """)
    conn.commit()
    return cursor.rowcount


def add_risk_event(conn: sqlite3.Connection, event_type: str, detail: str = "") -> None:
    """Record a risk/anti-ban event."""
    conn.execute(
        "INSERT INTO risk_events (event_type, detail) VALUES (?, ?)",
        (event_type, detail)
    )
    conn.commit()


def count_platform_access_today(
    conn: sqlite3.Connection,
    *,
    platform: str = "boss",
    stage: str | None = None,
    action: str | None = None,
) -> int:
    """Count recorded platform page opens during the current local day."""
    clauses = [
        "datetime(created_at, 'localtime') >= datetime('now', 'localtime', 'start of day')",
        "platform = ?",
    ]
    params: list[str] = [str(platform or "boss")]
    if stage:
        clauses.append("stage = ?")
        params.append(stage)
    if action:
        clauses.append("action = ?")
        params.append(action)
    row = conn.execute(
        f"SELECT COUNT(*) AS cnt FROM platform_access_events WHERE {' AND '.join(clauses)}",
        params,
    ).fetchone()
    return int(row["cnt"] if row else 0)


def add_platform_access(
    conn: sqlite3.Connection,
    stage: str,
    action: str,
    *,
    platform: str = "boss",
) -> None:
    """Record one platform page-open attempt without URLs or account data."""
    conn.execute(
        "INSERT INTO platform_access_events (platform, stage, action) VALUES (?, ?, ?)",
        (str(platform or "boss"), stage, action),
    )
    conn.commit()


def set_platform_safety_lock(
    conn: sqlite3.Connection,
    reason: str,
    *,
    minutes: int = 10,
) -> None:
    """Persist a temporary account-safety lock across task and process restarts."""
    locked_until = datetime.now(timezone.utc) + timedelta(minutes=max(int(minutes), 1))
    conn.execute(
        """
        INSERT INTO platform_safety_state (id, reason, locked_until, updated_at)
        VALUES (1, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(id) DO UPDATE SET
            reason = excluded.reason,
            locked_until = excluded.locked_until,
            updated_at = CURRENT_TIMESTAMP
        """,
        (reason, locked_until.isoformat()),
    )
    conn.commit()


def get_active_platform_safety_lock(conn: sqlite3.Connection) -> dict[str, str] | None:
    """Return the active safety lock, clearing it after its cooldown expires."""
    row = conn.execute(
        "SELECT reason, locked_until FROM platform_safety_state WHERE id = 1"
    ).fetchone()
    if not row:
        return None
    try:
        locked_until = datetime.fromisoformat(str(row["locked_until"]))
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        locked_until = datetime.now(timezone.utc)
    if locked_until <= datetime.now(timezone.utc):
        conn.execute("DELETE FROM platform_safety_state WHERE id = 1")
        conn.commit()
        return None
    return {"reason": str(row["reason"]), "locked_until": locked_until.isoformat()}


def get_funnel_stats(conn: sqlite3.Connection, *, today: bool = False) -> dict[str, int]:
    """Get cumulative or local-calendar-day funnel counts for dashboard."""
    time_scope = (
        "datetime(created_at, 'localtime') >= datetime('now', 'localtime', 'start of day')"
        if today else "1 = 1"
    )
    scope = f"deleted_at IS NULL AND ({time_scope})"
    total = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope}").fetchone()["cnt"]
    prefilter_passed = conn.execute(f"""
        SELECT COUNT(*) as cnt FROM jobs
        WHERE {scope}
          AND (status != 'filtered' OR (status = 'filtered' AND score > 0))
    """).fetchone()["cnt"]
    ai_scored = conn.execute(f"""
        SELECT COUNT(*) as cnt FROM jobs
        WHERE {scope}
          AND (
            status IN ('scored', 'ready', 'approved', 'rejected', 'sent', 'replied', 'resume_sent', 'needs_resume', 'follow_up_sent')
            OR (
                status = 'filtered'
                AND COALESCE(score_reason, '') != ''
                AND score_reason NOT LIKE '预筛不通过:%'
                AND score_reason NOT LIKE 'AI评分失败:%'
                AND score_reason NOT LIKE 'AI 评分失败:%'
                AND score_reason NOT LIKE '评分失败:%'
            )
          )
    """).fetchone()["cnt"]
    approved = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope} AND status IN ('approved', 'sent', 'replied', 'resume_sent', 'needs_resume', 'follow_up_sent')").fetchone()["cnt"]
    sent = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope} AND status IN ('sent', 'replied', 'resume_sent', 'needs_resume', 'follow_up_sent')").fetchone()["cnt"]
    if today:
        # 今日投递按实际发送事件计算。jobs.created_at 是采集时间，用它会把
        # “昨天采集、今天投递”的岗位漏掉，导致今日已投递一直是 0。
        sent = conn.execute("""
            SELECT COUNT(DISTINCT h.job_id) as cnt
            FROM history h
            JOIN jobs j ON j.id = h.job_id
            WHERE j.deleted_at IS NULL
              AND h.action IN ('sent', 'manual_sent')
              AND datetime(h.created_at, 'localtime') >= datetime('now', 'localtime', 'start of day')
        """).fetchone()["cnt"]
    replied = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope} AND status IN ('replied', 'resume_sent', 'needs_resume')").fetchone()["cnt"]
    resume_sent = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope} AND status = 'resume_sent'").fetchone()["cnt"]
    needs_resume = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope} AND status = 'needs_resume'").fetchone()["cnt"]
    resume_generated = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope} AND resume_path IS NOT NULL AND TRIM(resume_path) != ''").fetchone()["cnt"]
    follow_up = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope} AND status = 'follow_up_sent'").fetchone()["cnt"]
    rejected = conn.execute(f"SELECT COUNT(*) as cnt FROM jobs WHERE {scope} AND status = 'rejected'").fetchone()["cnt"]
    return {"采集总数": total, "初筛通过": prefilter_passed, "AI评分": ai_scored, "人工确认": approved, "发送": sent, "回复": replied, "简历已发": resume_sent, "待手动发简历": needs_resume, "简历生成": resume_generated, "跟进": follow_up, "拒绝": rejected}


def get_daily_activity(conn: sqlite3.Connection, days: int = 7) -> list[dict]:
    """Get activity for N UTC calendar days ending today (0 also selects today)."""
    if days < 0:
        return []
    days_back = max(days - 1, 0)
    rows = conn.execute("""
        SELECT date(h.created_at) as day, h.action, COUNT(*) as cnt
        FROM history h
        JOIN jobs j ON h.job_id = j.id
        WHERE h.created_at >= date('now', ?)
          AND h.created_at < date('now', '+1 day')
          AND date(h.created_at) IS NOT NULL
          AND j.deleted_at IS NULL
        GROUP BY date(h.created_at), h.action
        ORDER BY day DESC
    """, (f"-{days_back} days",)).fetchall()
    return [dict(row) for row in rows]


def get_top_companies(conn: sqlite3.Connection, limit: int = 5) -> list[dict]:
    """Get top companies by average score."""
    rows = conn.execute("""
        SELECT company, ROUND(AVG(score), 0) as avg_score, COUNT(*) as job_count
        FROM jobs WHERE deleted_at IS NULL AND score > 0
        GROUP BY company
        ORDER BY avg_score DESC
        LIMIT ?
    """, (limit,)).fetchall()
    return [dict(row) for row in rows]


def get_recent_history(conn: sqlite3.Connection, limit: int = 10) -> list[dict]:
    """Get recent history entries with job info."""
    rows = conn.execute("""
        SELECT h.id, h.job_id, h.action, h.detail, h.created_at, j.company, j.title,
               j.resume_path, j.url, j.source_platform,
               CASE
                 WHEN h.action = 'resume_failed'
                  AND (
                    (j.resume_path IS NOT NULL AND TRIM(j.resume_path) != '')
                    OR EXISTS (
                      SELECT 1
                      FROM history r
                      WHERE r.job_id = h.job_id
                        AND r.action IN ('needs_resume', 'resume_sent', 'resume_failed_dismissed')
                        AND r.id > h.id
                    )
                  )
                 THEN 1
                 ELSE 0
               END AS resolved
        FROM history h
        JOIN jobs j ON h.job_id = j.id
        WHERE j.deleted_at IS NULL
        ORDER BY h.created_at DESC, h.id DESC
        LIMIT ?
    """, (limit,)).fetchall()
    return [dict(row) for row in rows]


def get_recent_monitor_replies(conn: sqlite3.Connection) -> list[dict]:
    """Get retained reply rounds and the resume-request context they need."""
    rows = conn.execute(
        """
        SELECT h.id, h.job_id, h.action, h.detail, h.created_at, j.company, j.title,
               j.resume_path, j.url, j.source_platform, 0 AS resolved
        FROM history h
        JOIN jobs j ON h.job_id = j.id
        WHERE (
            (
                h.action IN ('replied', 'auto_replied', 'resume_sent')
                AND h.created_at >= datetime('now', '-7 days')
            ) OR (
                h.action = 'needs_resume'
                AND EXISTS (
                    SELECT 1
                    FROM history sent
                    WHERE sent.job_id = h.job_id
                      AND sent.action = 'resume_sent'
                      AND sent.created_at >= datetime('now', '-7 days')
                      AND h.id = (
                          SELECT MAX(request.id)
                          FROM history request
                          WHERE request.job_id = h.job_id
                            AND request.action = 'needs_resume'
                            AND request.id < sent.id
                      )
                )
            )
        )
          AND j.deleted_at IS NULL
        ORDER BY h.created_at DESC, h.id DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def get_unresolved_reply_pending(conn: sqlite3.Connection) -> list[dict]:
    """Get each job's latest reply suggestion when no later decision resolved it."""
    rows = conn.execute("""
        SELECT h.id, h.job_id, h.action, h.detail, h.created_at, j.company, j.title,
               j.resume_path, j.url, j.source_platform, 0 AS resolved
        FROM history h
        JOIN jobs j ON h.job_id = j.id
        WHERE h.action = 'reply_pending'
          AND j.deleted_at IS NULL
          AND h.id = (
            SELECT MAX(p.id)
            FROM history p
            WHERE p.job_id = h.job_id
              AND p.action = 'reply_pending'
          )
          AND NOT EXISTS (
            SELECT 1
            FROM history r
            WHERE r.job_id = h.job_id
              AND r.action IN ('reply_dismissed', 'replied', 'auto_replied')
              AND r.id > h.id
          )
        ORDER BY h.created_at DESC, h.id DESC
    """).fetchall()
    return [dict(row) for row in rows]


def get_unresolved_resume_failures(conn: sqlite3.Connection) -> list[dict]:
    """Get the latest resume generation failure for jobs not resolved by a later success."""
    rows = conn.execute("""
        SELECT h.id, h.job_id, h.action, h.detail, h.created_at, j.company, j.title,
               j.resume_path, j.url, j.source_platform, 0 AS resolved
        FROM history h
        JOIN jobs j ON h.job_id = j.id
        WHERE h.action = 'resume_failed'
          AND j.deleted_at IS NULL
          AND h.id = (
            SELECT MAX(f.id)
            FROM history f
            WHERE f.job_id = h.job_id
              AND f.action = 'resume_failed'
          )
          AND (j.resume_path IS NULL OR TRIM(j.resume_path) = '')
          AND NOT EXISTS (
            SELECT 1
            FROM history r
            WHERE r.job_id = h.job_id
              AND r.action IN ('needs_resume', 'resume_sent', 'resume_failed_dismissed')
              AND r.id > h.id
          )
        ORDER BY h.created_at DESC, h.id DESC
    """).fetchall()
    return [dict(row) for row in rows]


def count_unresolved_reply_pending(conn: sqlite3.Connection) -> int:
    """Count latest reply_pending rows that have not been resolved for each job."""
    return len(get_unresolved_reply_pending(conn))


def count_unresolved_monitor_items(conn: sqlite3.Connection) -> int:
    """Count unresolved reply suggestions and resume generation failures."""
    return count_unresolved_reply_pending(conn) + len(get_unresolved_resume_failures(conn))


def get_jobs_needing_resume(conn: sqlite3.Connection) -> list[dict]:
    """Get jobs waiting for manual resume send (tailored PDF generated, not yet sent)."""
    rows = conn.execute(
        "SELECT * FROM jobs WHERE status = 'needs_resume' AND deleted_at IS NULL ORDER BY updated_at DESC"
    ).fetchall()
    return [dict(row) for row in rows]


# ==============================================================# 51job 断点续采（词级 collect_progress + 页级 collect_progress_page）
# 由 51job API-fetch 采集器使用，随该采集器一并引入
# ==============================================================

def _init_collect_progress(conn: sqlite3.Connection) -> None:
    """采集断点续采进度表：记录已完成的 (source, city, keyword) 组合。

    词级断点（collect_progress）：组合采集完成即标记，默认 24h 内整词跳过。
    页级断点（collect_progress_page）：记录 51job API 采集每个词已采到的页码，
    支持「中途停止 → 从 N+1 页续采」。
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS collect_progress (
            source TEXT NOT NULL,
            city TEXT NOT NULL,
            keyword TEXT NOT NULL,
            finished_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (source, city, keyword)
        );

        CREATE TABLE IF NOT EXISTS collect_progress_page (
            source TEXT NOT NULL,
            city TEXT NOT NULL,
            keyword TEXT NOT NULL,
            page INTEGER NOT NULL DEFAULT 0,
            finished_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (source, city, keyword)
        );
        """
    )
    conn.commit()


def get_collected_combos(conn: sqlite3.Connection, source: str, within_hours: int | None = None) -> set[tuple[str, str]]:
    """返回某来源已完成的 (city, keyword) 组合集合（用于断点续采跳过）。

    within_hours：只返回最近 N 小时内完成的组合；超过该窗口的旧断点视为"过期"，
    会在下次采集时重新采集（招聘岗位每天都有新增）。为 None 时返回全部（兼容旧行为）。
    """
    if within_hours is not None:
        rows = conn.execute(
            "SELECT city, keyword FROM collect_progress "
            "WHERE source = ? AND finished_at >= datetime('now', ?)",
            (source, f"-{int(within_hours)} hours"),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT city, keyword FROM collect_progress WHERE source = ?",
            (source,),
        ).fetchall()
    return {(str(r["city"]), str(r["keyword"])) for r in rows}


def clear_collected_combos(conn: sqlite3.Connection, source: str | None = None) -> int:
    """清空词级断点记录；source 为 None 时清空所有来源。返回删除行数。"""
    if source is not None:
        cursor = conn.execute(
            "DELETE FROM collect_progress WHERE source = ?", (source,)
        )
    else:
        cursor = conn.execute("DELETE FROM collect_progress")
    conn.commit()
    return int(cursor.rowcount or 0)


def prune_collected_combos(conn: sqlite3.Connection, source: str, keep_keywords: set[str]) -> int:
    """清理孤儿词级断点：删除「已不在当前关键词列表里」的断点记录。

    关键词可能在采集前被用户增删，删掉的词其断点记录应同步清理，
    避免脏数据累积；重新加回该词时也会重新采集（符合预期）。返回删除行数。
    """
    if not keep_keywords:
        return clear_collected_combos(conn, source)
    placeholders = ",".join("?" for _ in keep_keywords)
    cursor = conn.execute(
        f"DELETE FROM collect_progress WHERE source = ? AND keyword NOT IN ({placeholders})",
        (source, *keep_keywords),
    )
    conn.commit()
    return int(cursor.rowcount or 0)


def mark_combo_collected(conn: sqlite3.Connection, source: str, city: str, keyword: str) -> None:
    """标记一个 (source, city, keyword) 组合已完成（幂等，刷新 finished_at）。

    使用 ON CONFLICT UPDATE 确保过期重采后 finished_at 被刷新为当前时间，
    避免每次采集都因旧时间戳过期而重复采集。
    """
    conn.execute(
        """
        INSERT INTO collect_progress (source, city, keyword, finished_at)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(source, city, keyword) DO UPDATE SET
            finished_at = CURRENT_TIMESTAMP
        """,
        (source, city, keyword),
    )
    conn.commit()


def upsert_page_progress(conn: sqlite3.Connection, source: str, city: str, keyword: str, page: int) -> None:
    """记录/更新某词已采到的页码（页级断点，支持中途续采）。"""
    conn.execute(
        """
        INSERT INTO collect_progress_page (source, city, keyword, page)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(source, city, keyword) DO UPDATE SET
            page = excluded.page,
            finished_at = CURRENT_TIMESTAMP
        """,
        (source, city, keyword, int(page or 0)),
    )
    conn.commit()


def get_page_progress(
    conn: sqlite3.Connection,
    source: str,
    city: str,
    keyword: str,
    within_hours: int | None = None,
) -> int:
    """返回某词已采到的页码（0 = 未采过/无记录/已过期）。

    within_hours：只返回最近 N 小时内记录的页码；超过该窗口的旧页断点视为"过期"，
    返回 0 以从头采集。为 None 时返回全部（兼容旧行为）。
    """
    if within_hours is not None:
        row = conn.execute(
            "SELECT page FROM collect_progress_page "
            "WHERE source = ? AND city = ? AND keyword = ? "
            "AND finished_at >= datetime('now', ?)",
            (source, city, keyword, f"-{int(within_hours)} hours"),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT page FROM collect_progress_page WHERE source = ? AND city = ? AND keyword = ?",
            (source, city, keyword),
        ).fetchone()
    return int(row["page"] or 0) if row else 0


def clear_page_progress(conn: sqlite3.Connection, source: str | None = None) -> int:
    """清空页级断点；source 为 None 时清空所有来源。返回删除行数。"""
    if source is not None:
        cursor = conn.execute(
            "DELETE FROM collect_progress_page WHERE source = ?", (source,)
        )
    else:
        cursor = conn.execute("DELETE FROM collect_progress_page")
    conn.commit()
    return int(cursor.rowcount or 0)


def delete_page_progress(conn: sqlite3.Connection, source: str, city: str, keyword: str) -> int:
    """删除单个词的页级断点（词已完成，无需续页）。返回删除行数。"""
    cursor = conn.execute(
        "DELETE FROM collect_progress_page WHERE source = ? AND city = ? AND keyword = ?",
        (source, city, keyword),
    )
    conn.commit()
    return int(cursor.rowcount or 0)


def prune_page_progress(conn: sqlite3.Connection, source: str, keep_keywords: set[str]) -> int:
    """清理孤儿页级断点（已删除词），与 prune_collected_combos 保持一致。"""
    if not keep_keywords:
        return clear_page_progress(conn, source)
    placeholders = ",".join("?" for _ in keep_keywords)
    cursor = conn.execute(
        f"DELETE FROM collect_progress_page WHERE source = ? AND keyword NOT IN ({placeholders})",
        (source, *keep_keywords),
    )
    conn.commit()
    return int(cursor.rowcount or 0)
