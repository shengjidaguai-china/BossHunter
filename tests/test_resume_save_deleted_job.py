"""Saving resume artifacts for a deleted job must not report success."""

from unittest.mock import patch

import pytest

from bosshunter.ai import resume as resume_mod
from bosshunter.db import get_db, insert_job

JOB = {
    "id": "job-1",
    "title": "Engineer",
    "company": "Example",
    "salary": "20-30K",
    "city": "Shanghai",
    "experience": "3-5 years",
    "jd": "Build Python services",
    "hr_name": "HR",
    "hr_title": "Recruiter",
    "hr_active": "active",
    "company_size": "100-499",
    "company_industry": "Software",
    "url": "https://example.com/jobs/job-1",
}

BASE_RESUME = """# 候选人

## 基本信息

邮箱：candidate@example.com

## 个人优势

熟悉 Python 服务开发。

## 工作经历

### Example | Engineer

负责 Python 服务开发与维护。

## 教育经历

本科

## 相关技能

Python
"""

TAILORED = """# 候选人

## 基本信息

邮箱：candidate@example.com

## 个人优势

以 Python 服务开发为核心优势，注重稳定交付。

## 工作经历

### Example | Engineer

主导 Python 服务的开发、维护与稳定性改进。

## 教育经历

本科

## 相关技能

Python、服务开发
"""


def _db_with_job(tmp_path, *, deleted=False):
    db = get_db(tmp_path / "jobs.db")
    insert_job(db, JOB)
    if deleted:
        db.execute("UPDATE jobs SET deleted_at = CURRENT_TIMESTAMP WHERE id = 'job-1'")
        db.commit()
    return db


def test_save_artifacts_for_deleted_job_raises_without_writing_files(tmp_path):
    db = _db_with_job(tmp_path, deleted=True)
    job = dict(db.execute("SELECT * FROM jobs WHERE id = 'job-1'").fetchone())
    output_dir = tmp_path / "out"
    try:
        with (
            patch.object(resume_mod, "_render_png", return_value=True) as render_png,
            patch.object(resume_mod, "_render_pdf", return_value=True) as render_pdf,
        ):
            with pytest.raises(KeyError):
                resume_mod._save_resume_artifacts(
                    db,
                    job,
                    {"profile": {"resume_output_dir": str(output_dir)}},
                    TAILORED,
                    source="human_edit",
                )
    finally:
        db.close()

    render_png.assert_not_called()
    render_pdf.assert_not_called()
    assert not output_dir.exists() or not list(output_dir.iterdir())


def test_job_deleted_during_render_is_not_reported_as_saved(tmp_path):
    db = _db_with_job(tmp_path)
    job = dict(db.execute("SELECT * FROM jobs WHERE id = 'job-1'").fetchone())

    def delete_during_render(_markdown, _path):
        db.execute("UPDATE jobs SET deleted_at = CURRENT_TIMESTAMP WHERE id = 'job-1'")
        db.commit()
        return True

    try:
        with (
            patch.object(resume_mod, "_render_png", side_effect=delete_during_render),
            patch.object(resume_mod, "_render_pdf", return_value=True),
            patch.object(resume_mod, "_pdf_page_count", return_value=1),
        ):
            with pytest.raises(KeyError):
                resume_mod._save_resume_artifacts(
                    db,
                    job,
                    {"profile": {"resume_output_dir": str(tmp_path / "out")}},
                    TAILORED,
                    source="human_edit",
                )
        row = db.execute("SELECT resume_path FROM jobs WHERE id = 'job-1'").fetchone()
    finally:
        db.close()

    assert row["resume_path"] is None


def test_generate_tailored_resume_fails_cleanly_when_job_deleted_during_ai(tmp_path):
    db_path = tmp_path / "jobs.db"
    db = _db_with_job(tmp_path)
    db.close()
    resume_path = tmp_path / "resume.md"
    resume_path.write_text(BASE_RESUME, encoding="utf-8")
    output_dir = tmp_path / "out"

    def delete_and_reply(_prompt, _config):
        conn = get_db(db_path)
        try:
            conn.execute("UPDATE jobs SET deleted_at = CURRENT_TIMESTAMP WHERE id = 'job-1'")
            conn.commit()
        finally:
            conn.close()
        return TAILORED + f"\n{resume_mod.RESUME_COMPLETION_MARKER}\n"

    with (
        patch.object(resume_mod, "get_db", side_effect=lambda: get_db(db_path)),
        patch.object(resume_mod, "_call_claude", side_effect=delete_and_reply),
        patch.object(resume_mod, "_render_png", return_value=True) as render_png,
        patch.object(resume_mod, "_render_pdf", return_value=True) as render_pdf,
    ):
        result = resume_mod.generate_tailored_resume(
            "job-1",
            {
                "profile": {
                    "resume_path": str(resume_path),
                    "resume_output_dir": str(output_dir),
                }
            },
        )

    assert result is None
    assert "已删除" in resume_mod.get_last_resume_failure_reason("job-1")
    render_png.assert_not_called()
    render_pdf.assert_not_called()
    assert not output_dir.exists() or not list(output_dir.iterdir())
