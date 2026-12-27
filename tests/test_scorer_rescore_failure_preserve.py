"""A failed forced rescore must keep the previous score and status."""

from unittest.mock import patch

import pytest

from bosshunter.ai import scorer
from bosshunter.ai.scorer import ScoreOutcome
from bosshunter.db import get_db, insert_job, update_job_score


def _job(job_id: str) -> dict:
    return {
        "id": job_id,
        "title": "AI Product Manager",
        "company": "Example",
        "salary": "20-30K",
        "city": "Shanghai",
        "experience": "3-5 years",
        "jd": "Build AI product features",
        "url": f"https://example.com/jobs/{job_id}",
    }


@pytest.mark.parametrize(
    ("status", "score"),
    [("ready", 85), ("scored", 85), ("filtered", 42)],
)
def test_failed_forced_rescore_preserves_previous_result(tmp_path, status, score):
    db_path = tmp_path / "rescore.db"
    db = get_db(db_path)
    try:
        insert_job(db, _job("job"))
        update_job_score(db, "job", score, "旧评分理由", target_status=status)
    finally:
        db.close()

    with (
        patch("bosshunter.ai.scorer.get_db", side_effect=lambda: get_db(db_path)),
        patch("bosshunter.ai.scorer._load_resume", return_value="resume"),
        patch("bosshunter.ai.scorer.quick_score", return_value=(80, "通过")),
        patch(
            "bosshunter.ai.scorer._score_job_with_ai",
            return_value=ScoreOutcome(failure_detail="AI 评分 JSON 字段值无效"),
        ),
    ):
        scored, filtered = scorer.score_jobs(
            {"ai": {"scoring_concurrency": 1}, "scoring": {"threshold": 55}},
            scope="selected",
            job_ids=["job"],
            force_rescore=True,
        )

    assert (scored, filtered) == (0, 0)
    db = get_db(db_path)
    try:
        row = dict(db.execute(
            "SELECT status, score, score_reason FROM jobs WHERE id = 'job'"
        ).fetchone())
        history = db.execute(
            "SELECT detail FROM history WHERE job_id = 'job' AND action = 'score_failed'"
        ).fetchall()
    finally:
        db.close()
    # Not zeroed while keeping the old status (a ready job at 0 points would
    # stay sendable; a filtered job would leave every retry scope).
    assert row == {"status": status, "score": score, "score_reason": "旧评分理由"}
    assert [entry["detail"] for entry in history] == ["AI 评分 JSON 字段值无效"]


def test_failed_pending_score_still_records_retryable_failure(tmp_path):
    db_path = tmp_path / "pending.db"
    db = get_db(db_path)
    try:
        insert_job(db, _job("job"))
    finally:
        db.close()

    with (
        patch("bosshunter.ai.scorer.get_db", side_effect=lambda: get_db(db_path)),
        patch("bosshunter.ai.scorer._load_resume", return_value="resume"),
        patch("bosshunter.ai.scorer.quick_score", return_value=(80, "通过")),
        patch(
            "bosshunter.ai.scorer._score_job_with_ai",
            return_value=ScoreOutcome(failure_detail="AI 未返回评分内容"),
        ),
    ):
        scorer.score_jobs({"ai": {"scoring_concurrency": 1}, "scoring": {"threshold": 55}})

    db = get_db(db_path)
    try:
        row = dict(db.execute(
            "SELECT status, score, score_reason FROM jobs WHERE id = 'job'"
        ).fetchone())
    finally:
        db.close()
    assert row == {
        "status": "pending",
        "score": 0,
        "score_reason": "AI评分失败: AI 未返回评分内容",
    }
