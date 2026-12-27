"""Render failures must degrade to Markdown/render_error, not abort the save.

_render_pdf_via_cdp writes its temp HTML outside its retry try, and both
render entry points build HTML before any guard, so an OSError there escaped
_save_resume_artifacts after the .md was overwritten but before the DB
update, leaving DB paths pointing at the previous version's files.
"""

from pathlib import Path
from unittest.mock import patch

from bosshunter.ai import resume
from bosshunter.db import get_db, insert_job


def test_pdf_render_exception_returns_false(tmp_path):
    with patch.object(resume, "_render_pdf_via_cdp", side_effect=OSError("temp dir gone")):
        assert resume._render_pdf("# 张三\n内容。", tmp_path / "r.pdf") is False
    with patch.object(resume, "_resume_html", side_effect=ImportError("markdown2 missing")):
        assert resume._render_pdf("# 张三\n内容。", tmp_path / "r.pdf") is False


def test_png_render_exception_returns_false(tmp_path):
    with patch.object(resume, "_resume_html", side_effect=ImportError("markdown2 missing")):
        assert resume._render_png("# 张三\n内容。", tmp_path / "r.png") is False
    with patch.object(resume, "_render_png_via_cdp", side_effect=OSError("resolve failed")):
        assert resume._render_png("# 张三\n内容。", tmp_path / "r.png") is False


def test_save_degrades_to_markdown_when_renderers_raise(tmp_path):
    db = get_db(tmp_path / "jobs.db")
    insert_job(db, {"id": "job-1", "title": "运营", "company": "示例公司", "salary": ""})
    job = dict(db.execute("SELECT * FROM jobs WHERE id = 'job-1'").fetchone())
    config = {"profile": {"resume_output_dir": str(tmp_path / "resumes")}}
    with (
        patch.object(resume, "_render_png_via_cdp", side_effect=OSError("boom")),
        patch.object(resume, "_render_pdf_via_cdp", side_effect=OSError("boom")),
    ):
        result = resume._save_resume_artifacts(
            db, job, config, "# 张三\n## 工作经历\n内容。\n", source="human_edit"
        )
    assert result.suffix == ".md"
    assert Path(result).exists()
    row = db.execute(
        "SELECT resume_path, resume_image_path, resume_review_status FROM jobs WHERE id = 'job-1'"
    ).fetchone()
    assert row["resume_path"] == str(result)
    assert row["resume_image_path"] is None
    assert row["resume_review_status"] == "render_error"
    db.close()
