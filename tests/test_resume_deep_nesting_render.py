"""Deeply nested model Markdown must degrade to render failure, not crash.

markdown2 recurses on nested blockquotes, so malformed model output such as
thousands of ``>`` markers raises RecursionError while building the HTML.
That step sat outside the render helpers' failure handling, so the error
escaped generate/save entirely (leaking the DB handle and skipping the
designed Markdown-only ``render_error`` fallback) instead of returning
``False`` like every other render failure.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.ai import resume

DEEP_MARKDOWN = "# 张三\n\n" + "> " * 2000 + "深嵌套引用\n"


class _FakeDb:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self.committed = False

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        return self

    def commit(self) -> None:
        self.committed = True


class ResumeDeepNestingRenderTests(unittest.TestCase):
    def test_render_pdf_degrades_on_deeply_nested_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(resume._render_pdf(DEEP_MARKDOWN, Path(tmp) / "r.pdf"))

    def test_render_png_degrades_on_deeply_nested_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(resume._render_png(DEEP_MARKDOWN, Path(tmp) / "r.png"))

    def test_normal_markdown_still_renders_via_cdp(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "r.pdf"
            with patch.object(resume, "_render_pdf_via_cdp", return_value=True) as render:
                self.assertTrue(resume._render_pdf("# 张三\n\n正常正文。\n", output))
            render.assert_called_once()
            self.assertIn("张三", render.call_args.args[0])

            image = Path(tmp) / "r.png"
            with patch.object(resume, "_render_png_via_cdp", return_value=True) as render_png:
                self.assertTrue(resume._render_png("# 张三\n\n正常正文。\n", image))
            render_png.assert_called_once()
            self.assertIn("张三", render_png.call_args.args[0])

    def test_save_artifacts_keeps_markdown_and_marks_render_error(self):
        db = _FakeDb()
        job = {"id": "job-1", "company": "示例公司", "title": "工程师"}
        with tempfile.TemporaryDirectory() as tmp:
            config = {"profile": {"resume_output_dir": tmp}}
            result = resume._save_resume_artifacts(
                db, job, config, DEEP_MARKDOWN, source="configured_ai"
            )

            self.assertEqual(result.suffix, ".md")
            self.assertTrue(result.exists())
            self.assertIn("深嵌套引用", result.read_text(encoding="utf-8"))

        self.assertTrue(db.committed)
        self.assertEqual(len(db.calls), 1)
        params = db.calls[0][1]
        # resume_path, source_path, image_path, review_status, ...
        self.assertEqual(params[0], str(result))
        self.assertIsNone(params[2])
        self.assertEqual(params[3], "render_error")


if __name__ == "__main__":
    unittest.main()
