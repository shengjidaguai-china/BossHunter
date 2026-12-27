"""Missing AI credentials pause scoring instead of failing every job."""

from unittest.mock import patch

import pytest

from bosshunter.ai import scorer
from bosshunter.ai.credentials import AIRequestError
from bosshunter.db import get_db, insert_job


def _no_credentials():
    return (
        patch.object(scorer, "get_ai_api_key", return_value=""),
        patch.object(scorer, "ai_uses_no_auth", return_value=False),
        patch.object(scorer, "local_ai_authorized", return_value=False),
    )


def test_call_claude_without_credentials_raises_auth_error():
    patches = _no_credentials()
    with patches[0], patches[1], patches[2], pytest.raises(AIRequestError) as raised:
        scorer._call_claude("prompt", {})
    assert raised.value.kind == "auth"
    assert "API Key" in raised.value.user_message


def test_score_jobs_without_credentials_pauses_and_keeps_jobs_pending(tmp_path):
    db_path = tmp_path / "scoring.db"
    db = get_db(db_path)
    try:
        for job_id in ("job-1", "job-2"):
            insert_job(db, {
                "id": job_id,
                "title": "AI Product Manager",
                "company": "Example",
                "salary": "20-30K",
                "city": "Shanghai",
                "experience": "3-5 years",
                "jd": "Build AI product features",
                "url": f"https://example.com/jobs/{job_id}",
            })
    finally:
        db.close()

    checkpoints = []
    patches = _no_credentials()
    with (
        patches[0], patches[1], patches[2],
        patch("bosshunter.ai.scorer.get_db", side_effect=lambda: get_db(db_path)),
        patch("bosshunter.ai.scorer._load_resume", return_value="resume"),
        patch("bosshunter.ai.scorer.quick_score", return_value=(80, "通过")),
        patch.object(scorer, "call_anthropic_text") as call_ai,
    ):
        scored, filtered = scorer.score_jobs({
            "ai": {"scoring_concurrency": 1},
            "scoring": {"threshold": 55},
            "_workbench_score_checkpoint": checkpoints.append,
        })

    assert (scored, filtered) == (0, 0)
    call_ai.assert_not_called()
    assert checkpoints[-1]["status"] == "paused"
    assert "API Key" in checkpoints[-1]["pause_reason"]
    assert set(checkpoints[-1]["remaining_job_ids"]) == {"job-1", "job-2"}

    db = get_db(db_path)
    try:
        rows = [dict(row) for row in db.execute(
            "SELECT status, score, score_reason FROM jobs ORDER BY id"
        ).fetchall()]
    finally:
        db.close()
    # No misleading per-job "AI 未返回评分内容" failure is recorded.
    assert rows == [
        {"status": "pending", "score": 0, "score_reason": None},
        {"status": "pending", "score": 0, "score_reason": None},
    ]
