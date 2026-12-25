import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db


class ResumeMasterPolicyTests(unittest.TestCase):
    def test_generated_target_header_is_removed_without_touching_experience(self):
        from bosshunter.ai.resume import _remove_generated_target_header

        source = (
            "# 候选人\n\n北京｜candidate@example.com\n\n"
            "**求职方向：新媒体运营负责人｜长顺邓氏制冷**\n\n"
            "## 工作经历\n### 长顺邓氏制冷｜新媒体运营负责人\n"
            "- 参与内容制作。\n"
        )
        result = _remove_generated_target_header(source)

        self.assertNotIn("求职方向", result)
        self.assertIn("北京｜candidate@example.com", result)
        self.assertIn("### 长顺邓氏制冷｜新媒体运营负责人", result)
        self.assertEqual(_remove_generated_target_header(result), result)

    def test_full_jd_reaches_generation_prompt(self):
        from bosshunter.ai.resume import _build_resume_prompt

        jd = "岗位介绍。" * 500 + "必须提供小红书运营案例。"
        prompt = _build_resume_prompt(
            {"title": "新媒体运营负责人", "company": "招聘公司", "salary": "", "jd": jd},
            "# 候选人\n真实经历。",
            3,
        )

        self.assertIn(jd, prompt)
        self.assertNotIn("求职方向：新媒体运营负责人｜招聘公司", prompt)

    def test_case_section_projects_cannot_be_silently_dropped(self):
        from bosshunter.ai.resume import _find_project_preservation_issues

        source = "## 代表性AI传播案例\n### 社媒账号\n- 内容运营。\n### 开源社区\n- 社区协作。\n"
        candidate = "## 项目经历\n### 社媒账号\n- 内容运营。\n"

        issues = _find_project_preservation_issues(candidate, source)

        self.assertTrue(any("开源社区" in issue for issue in issues))

    def test_project_order_can_change_without_triggering_deletion(self):
        from bosshunter.ai.resume import _find_project_preservation_issues

        source = """# 候选人
## 项目经历
### BossHunter｜AI 产品经理
- 完成真实发送验证。
### 设备知识问答 Agent｜产品经理
- 完成检索评测。
"""
        reordered = """# 候选人
## 项目经历
### 设备知识问答 Agent｜产品经理
- 完成检索评测。
### BossHunter｜AI 产品经理
- 完成真实发送验证。
"""

        self.assertEqual(_find_project_preservation_issues(reordered, source), [])

    def test_missing_master_project_is_blocked(self):
        from bosshunter.ai.resume import _find_project_preservation_issues

        source = """## 项目经历
### BossHunter｜AI 产品经理
- 完成真实发送验证。
### 设备知识问答 Agent｜产品经理
- 完成检索评测。
"""
        candidate = """## 项目经历
### BossHunter｜AI 产品经理
- 完成真实发送验证。
"""

        issues = _find_project_preservation_issues(candidate, source)

        self.assertTrue(any("基础简历有 2 个项目" in issue for issue in issues))
        self.assertTrue(any("设备知识问答 Agent" in issue for issue in issues))

    def test_recruiter_placeholder_company_is_removed(self):
        from bosshunter.ai.resume import _remove_recruiter_company_references

        result = _remove_recruiter_company_references(
            "# 张三\n\n求职方向：AI 产品经理｜某大型互联网公司\n\n## 教育经历\n本科\n",
            {"company": "某大型互联网公司", "hr_title": "猎头顾问"},
        )

        self.assertNotIn("某大型互联网公司", result)
        self.assertIn("AI 产品经理", result)

    def test_image_html_has_fixed_sheet_and_end_marker(self):
        from bosshunter.ai.resume import _resume_html

        rendered = _resume_html("# 张三\n\n## 教育经历\n本科\n", image_mode=True)

        self.assertIn("data-resume-sheet", rendered)
        self.assertIn("data-resume-end", rendered)
        self.assertIn("width: 210mm", rendered)
        self.assertIn("min-height: 297mm", rendered)

    def test_resume_html_csp_blocks_remote_subresources(self):
        # Opened as file:// in the logged-in Chrome: a Markdown image
        # pointing at a tracker or intranet address must never load.
        # Only data: images and the inline template style are allowed,
        # so PDF/PNG rendering structure is unchanged.
        from bosshunter.ai.resume import _resume_html

        markdown = (
            "# 张三\n\n![x](https://tracker.example/p.gif)\n\n"
            "![y](data:image/png;base64,iVBORw0KGgo=)\n\n"
            "## 教育经历\n本科\n"
        )
        for image_mode in (False, True):
            rendered = _resume_html(markdown, image_mode=image_mode)
            self.assertIn(
                '<meta http-equiv="Content-Security-Policy" '
                "content=\"default-src 'none'; img-src data:; "
                "style-src 'unsafe-inline'\">",
                rendered,
            )
            # CSP must precede the style/body it governs.
            self.assertLess(
                rendered.index("Content-Security-Policy"), rendered.index("<style>")
            )
            # Rendering structure is otherwise unchanged.
            self.assertIn("<h1>张三</h1>", rendered)
            self.assertIn("<h2>教育背景</h2>", rendered)
            self.assertIn("font-family:", rendered)
            if image_mode:
                self.assertIn("data-resume-sheet", rendered)

    @patch("bosshunter.ai.resume.close_tab")
    @patch("bosshunter.ai.resume.screenshot")
    @patch("bosshunter.ai.resume.evaluate")
    @patch("bosshunter.ai.resume.new_tab")
    def test_png_render_requires_complete_a4_sheet(self, new_tab, evaluate, screenshot, close_tab):
        from bosshunter.ai.resume import _render_png_via_cdp

        new_tab.return_value = "target-1"
        evaluate.return_value = {"width": 794, "height": 1123, "endInside": True}

        def write_png(_target, output_path, *, selector=""):
            header = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
            Path(output_path).write_bytes(header + (794).to_bytes(4, "big") + (1123).to_bytes(4, "big"))
            return selector == "[data-resume-sheet]"

        screenshot.side_effect = write_png
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "resume.png"
            result = _render_png_via_cdp("<main data-resume-sheet></main>", output)

        self.assertTrue(result)
        close_tab.assert_called_once_with("target-1")


class ResumeSchemaTests(unittest.TestCase):
    def test_review_columns_are_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = get_db(Path(tmp) / "bosshunter.db")
            try:
                columns = {row[1] for row in db.execute("PRAGMA table_info(jobs)").fetchall()}
            finally:
                db.close()

        self.assertTrue({
            "resume_source_path",
            "resume_image_path",
            "resume_review_status",
            "resume_generation_source",
            "resume_failure_reason",
            "resume_reviewed_at",
        }.issubset(columns))


if __name__ == "__main__":
    unittest.main()
