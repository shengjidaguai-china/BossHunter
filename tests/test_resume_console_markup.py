import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from rich.console import Console


class ResumeConsoleMarkupTests(unittest.TestCase):
    def test_company_title_markup_does_not_crash_generation(self):
        from bosshunter.ai import resume

        db = Mock()
        db.execute.return_value.fetchone.return_value = {
            "id": "job-markup",
            "company": "某公司[/]",
            "title": "工程师[/bold]",
            "salary": "10-20K",
            "jd": "负责开发",
        }
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = Path(tmp) / "resume.md"
            resume_path.write_text("# 候选人\n", encoding="utf-8")
            with patch.object(resume, "get_db", return_value=db), patch.object(
                resume, "_call_claude", return_value=None
            ), patch.object(resume, "console", Console(file=output, width=200)):
                result = resume.generate_tailored_resume(
                    "job-markup",
                    {"profile": {"resume_path": str(resume_path)}},
                )
        self.assertIsNone(result)
        self.assertIn("某公司[/]", output.getvalue())

    def test_api_error_markup_does_not_crash(self):
        from bosshunter.ai import resume

        output = io.StringIO()
        with patch.object(
            resume,
            "call_anthropic_text",
            side_effect=RuntimeError("bad [/] response"),
        ), patch.object(resume, "console", Console(file=output, width=200)):
            result = resume._call_claude("prompt", {})
        self.assertIsNone(result)
        self.assertIn("bad [/] response", output.getvalue())


if __name__ == "__main__":
    unittest.main()
