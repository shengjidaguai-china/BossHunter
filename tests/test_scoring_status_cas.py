"""Scoring writes must not overwrite a status that changed mid-scoring."""

from unittest.mock import patch

import pytest

from bosshunter.ai import scorer
from bosshunter.ai.scorer import ScoreOutcome
from bosshunter.db import (
    get_db,
    get_score_trace,
    insert_job,
    persist_job_score_and_trace,
    update_job_quick_score,
    update_job_score,
    update_job_status,
)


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


def _result():
    result = scorer._structured_score_result({
        "role_summary": "负责 AI 产品规划与落地",
        "core_duties": {"score": 34, "evidence": "有产品规划和项目落地经历"},
        "transferable_evidence": {"score": 21, "evidence": "有用户研究和跨团队协作成果"},
        "hard_requirements": {"score": 12, "evidence": "年限和核心技能多数满足"},
        "tools_industry": {"score": 7, "evidence": "熟悉 SaaS 和常用数据工具"},
        "practical_fit": {"score": 8, "evidence": "城市和薪资条件匹配"},
        "caps": [],
        "hard_gaps": [],
        "reason": "产品交付经验匹配",
        "missing": "",
    })
    assert result is not None
    return result


def _row(db, job_id):
    return dict(db.execute(
        "SELECT status, score, score_reason, quick_score FROM jobs WHERE id = ?",
        (job_id,),
    ).fetchone())


def test_persist_score_cas_conflict_writes_nothing(tmp_path):
    db = get_db(tmp_path / "cas.db")
    try:
        insert_job(db, _job("sent"))
        update_job_status(db, "sent", "sent")
        persisted = persist_job_score_and_trace(
            db, "sent", 82, "匹配", scorer.build_score_trace(_result()),
            expected_status="pending", target_status="ready",
        )
        assert persisted is False
        assert _row(db, "sent")["status"] == "sent"
        assert _row(db, "sent")["score"] == 0
        assert get_score_trace(db, "sent")[0] is False

        insert_job(db, _job("pending"))
        persisted = persist_job_score_and_trace(
            db, "pending", 82, "匹配", scorer.build_score_trace(_result()),
            expected_status="pending", target_status="ready",
        )
        assert persisted is True
        assert _row(db, "pending")["status"] == "ready"
        assert _row(db, "pending")["score"] == 82

        with pytest.raises(ValueError):
            persist_job_score_and_trace(
                db, "missing", 82, "匹配", scorer.build_score_trace(_result()),
                expected_status="pending", target_status="ready",
            )
    finally:
        db.close()


def test_score_and_quick_score_cas_conflict(tmp_path):
    db = get_db(tmp_path / "cas2.db")
    try:
        insert_job(db, _job("job"))
        update_job_status(db, "job", "sent")
        assert update_job_score(
            db, "job", 0, "预筛不通过: x",
            expected_status="pending", target_status="filtered",
        ) is False
        assert update_job_quick_score(db, "job", 0, expected_status="pending") is False
        row = _row(db, "job")
        assert row["status"] == "sent"
        assert row["score_reason"] is None
    finally:
        db.close()


def test_score_jobs_skips_job_sent_while_ai_ran(tmp_path):
    db_path = tmp_path / "scoring.db"
    db = get_db(db_path)
    try:
        insert_job(db, _job("race"))
    finally:
        db.close()

    def score_then_sent(job, *_args):
        other = get_db(db_path)
        try:
            update_job_status(other, job["id"], "sent")
        finally:
            other.close()
        return ScoreOutcome(result=_result())

    with (
        patch("bosshunter.ai.scorer.get_db", side_effect=lambda: get_db(db_path)),
        patch("bosshunter.ai.scorer._load_resume", return_value="resume"),
        patch("bosshunter.ai.scorer.quick_score", return_value=(80, "通过")),
        patch("bosshunter.ai.scorer._score_job_with_ai", side_effect=score_then_sent),
    ):
        scored, filtered = scorer.score_jobs(
            {"ai": {"scoring_concurrency": 1}, "scoring": {"threshold": 55}}
        )

    assert (scored, filtered) == (0, 0)
    db = get_db(db_path)
    try:
        assert _row(db, "race")["status"] == "sent"
        assert get_score_trace(db, "race")[0] is False
    finally:
        db.close()
