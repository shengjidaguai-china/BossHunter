"""Deterministic, database-backed selection rules for independent scoring."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable


SCORE_SCOPES = {"pending", "failed", "selected", "all_scored"}
PREFILTER_PREFIXES = ("预筛不通过:", "AI评分失败:", "AI 评分失败:", "评分失败:")


def validate_options(
	scope: str = "pending",
	limit: int | None = None,
	job_ids: Iterable[Any] | None = None,
	force_rescore: bool = False,
) -> dict[str, Any]:
	scope = str(scope or "pending").strip().lower()
	if scope not in SCORE_SCOPES:
		raise ValueError("评分范围无效")
	if not isinstance(force_rescore, bool):
		# bool("false") is True: a malformed confirmation must not rescore.
		raise ValueError("force_rescore 必须是布尔值")
	if limit is not None:
		if isinstance(limit, bool) or (isinstance(limit, float) and not limit.is_integer()):
			raise ValueError("评分数量必须是正整数或全部")
		try:
			limit = int(limit)
		except (TypeError, ValueError, OverflowError) as exc:
			raise ValueError("评分数量必须是正整数或全部") from exc
		if limit <= 0 or limit > 10000:
			raise ValueError("评分数量必须在 1 到 10000 之间")
	if isinstance(job_ids, (str, bytes, dict)):
		raise ValueError("岗位 ID 必须是数组")
	ids: list[str] = []
	for value in job_ids or []:
		if not isinstance(value, str):
			raise ValueError("岗位 ID 必须是字符串")
		job_id = str(value or "").strip()
		if job_id and job_id not in ids:
			ids.append(job_id)
	if scope == "selected" and not ids:
		raise ValueError("岗位池已选评分必须提供岗位 ID")
	if scope != "selected" and ids:
		# Silently ignoring job_ids here would score the whole scope when the
		# caller asked for specific jobs; fail loudly instead.
		raise ValueError("只有岗位池已选评分（scope=selected）可以指定岗位 ID")
	if scope == "all_scored" and not force_rescore:
		raise ValueError("重新评分已有结果需要明确确认 force_rescore=true")
	return {
		"scope": scope,
		"limit": limit,
		"job_ids": ids,
		"force_rescore": force_rescore,
	}


def _is_ai_scored(job: dict[str, Any]) -> bool:
	status = str(job.get("status") or "")
	reason = str(job.get("score_reason") or "").strip()
	if status in {"scored", "ready"}:
		return True
	if status == "filtered" and reason and not reason.startswith(PREFILTER_PREFIXES):
		return True
	return False


def _is_retryable_failure(job: dict[str, Any]) -> bool:
	if job.get("score_failure_json"):
		return True
	return str(job.get("score_reason") or "").startswith(("AI评分失败:", "AI 评分失败:", "评分失败:"))


def _query_jobs(conn: sqlite3.Connection, options: dict[str, Any]) -> list[dict[str, Any]]:
	scope = options["scope"]
	ids = options["job_ids"]
	where = ["deleted_at IS NULL", "status IN ('pending', 'scored', 'ready', 'filtered')"]
	params: list[Any] = []
	if scope in {"pending", "failed"}:
		where.append("status = ?")
		params.append("pending")
	elif scope == "all_scored":
		where.append("status IN ('scored', 'ready', 'filtered')")
	elif scope == "selected":
		if not ids:
			return []
		where.append("id IN ({})".format(",".join("?" for _ in ids)))
		params.extend(ids)
	# SQLite orders by storage class before value (NULL < numbers < TEXT <
	# BLOB), so a malformed stored score (TEXT/BLOB, +/-Inf, out of the
	# legitimate 0-100 range) would outrank every real score and steal the
	# limited slots. Rank only finite in-range numeric scores; anything else
	# sorts below a real 0. id breaks score/created_at ties deterministically
	# (bulk-collected jobs share both) instead of by insertion order.
	order = (
		" ORDER BY CASE WHEN typeof(score) IN ('integer', 'real')"
		" AND score BETWEEN 0 AND 100 THEN score ELSE -1 END DESC,"
		" created_at DESC, id ASC"
	)
	query = "SELECT * FROM jobs WHERE " + " AND ".join(where) + order
	rows = [dict(row) for row in conn.execute(query, params).fetchall()]
	if scope == "failed":
		rows = [job for job in rows if _is_retryable_failure(job)]
	elif scope == "pending":
		rows = [job for job in rows if not _is_ai_scored(job)]
	elif scope == "selected" and not options["force_rescore"]:
		rows = [job for job in rows if not _is_ai_scored(job)]
	elif scope == "all_scored":
		rows = [job for job in rows if _is_ai_scored(job)]
	if options["limit"] is not None:
		rows = rows[: options["limit"]]
	return rows


def select_scoring_jobs(conn: sqlite3.Connection, **kwargs: Any) -> list[dict[str, Any]]:
	options = validate_options(**kwargs)
	return _query_jobs(conn, options)


def preview_scoring(
	conn: sqlite3.Connection,
	*,
	scope: str = "pending",
	limit: int | None = None,
	job_ids: Iterable[Any] | None = None,
	force_rescore: bool = False,
	max_attempts_per_job: int = 2,
) -> dict[str, Any]:
	options = validate_options(scope, limit, job_ids, force_rescore)
	selected = _query_jobs(conn, options)
	eligible_ids = {str(job["id"]) for job in selected}
	if options["scope"] == "selected":
		requested = set(options["job_ids"])
		skipped = max(len(requested - eligible_ids), 0)
	else:
		where = ["deleted_at IS NULL", "status IN ('pending', 'scored', 'ready', 'filtered')"]
		params: list[Any] = []
		row = conn.execute("SELECT COUNT(*) AS cnt FROM jobs WHERE " + " AND ".join(where), params).fetchone()
		skipped = max(int(row["cnt"] or 0) - len(selected), 0)
	try:
		attempts = max(1, min(int(max_attempts_per_job or 2), 3))
	except (TypeError, ValueError, OverflowError):
		attempts = 2
	return {
		"scope": options["scope"],
		"eligible_jobs": len(selected),
		"skipped_jobs": skipped,
		"first_attempt_requests": len(selected),
		"max_attempts_per_job": attempts,
		"max_possible_requests": len(selected) * attempts,
		"job_ids": [str(job["id"]) for job in selected],
		"note": "关键词预筛可能减少实际 AI 请求数；已进入投递链路的岗位不会重评。",
	}


def serialize_score_failure(
	kind: str, stage: str, message: str, *, retryable: bool = True, status_code: int | None = None
) -> str:
	payload = {
		"schema": "bosshunter.score_failure.v1",
		"kind": str(kind or "request_failed")[:64],
		"stage": str(stage or "score")[:64],
		"message": str(message or "AI 评分失败")[:240],
		"status_code": status_code if isinstance(status_code, int) else None,
		"retryable": bool(retryable),
	}
	return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
