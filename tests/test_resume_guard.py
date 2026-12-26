import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.ai.scorer import _load_resume
from bosshunter.resume_guard import is_allowed_resume_file, read_allowed_resume_text
from bosshunter.web.resume_info import load_resume_info


class ResumeGuardTests(unittest.TestCase):
    def test_rejects_non_resume_suffix_like_private_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "id_rsa"
            key.write_text("PRIVATE KEY MATERIAL", encoding="utf-8")
            self.assertFalse(is_allowed_resume_file(key))
            self.assertIsNone(read_allowed_resume_text(key))
            self.assertIsNone(load_resume_info(key))
            config = {"profile": {"resume_path": str(key)}}
            self.assertEqual(_load_resume(config), "")

    def test_rejects_oversized_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "resume.md"
            path.write_bytes(b"x" * 64)
            with patch("bosshunter.resume_guard.MAX_RESUME_FILE_BYTES", 32):
                self.assertFalse(is_allowed_resume_file(path))
                self.assertIsNone(read_allowed_resume_text(path))
                self.assertIsNone(load_resume_info(path))
                config = {"profile": {"resume_path": str(path)}}
                self.assertEqual(_load_resume(config), "")

    def test_allows_markdown_in_any_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("resume.md", "resume.markdown"):
                path = Path(tmp) / "nested" / name
                path.parent.mkdir(exist_ok=True)
                path.write_text("# 候选人\n", encoding="utf-8")
                self.assertTrue(is_allowed_resume_file(path))
                self.assertEqual(read_allowed_resume_text(path), "# 候选人\n")
                config = {"profile": {"resume_path": str(path)}}
                self.assertEqual(_load_resume(config), "# 候选人\n")
                info = load_resume_info(path)
                self.assertIsNotNone(info)
                assert info is not None
                self.assertEqual(info["content"], "# 候选人\n")

    def test_pdf_suffix_allowed_for_file_but_not_read_as_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "resume.pdf"
            path.write_bytes(b"%PDF-1.4")
            self.assertTrue(is_allowed_resume_file(path))
            self.assertIsNone(read_allowed_resume_text(path))

    def test_missing_file_rejected(self):
        missing = Path("/tmp/does-not-exist-resume.md")
        self.assertFalse(is_allowed_resume_file(missing))
        self.assertIsNone(read_allowed_resume_text(missing))


if __name__ == "__main__":
    unittest.main()
