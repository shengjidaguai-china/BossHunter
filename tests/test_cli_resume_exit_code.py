import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from bosshunter.main import cli


@contextmanager
def _fake_browser_execution():
    yield


class CliResumeExitCodeTests(unittest.TestCase):
    def _invoke_resume(self, args, generate_result):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.yaml"
            config_path.write_text("{}\n", encoding="utf-8")
            original_cwd = os.getcwd()
            try:
                with patch(
                    "bosshunter.browser.ownership.browser_execution",
                    _fake_browser_execution,
                ), patch(
                    "bosshunter.ai.resume.generate_tailored_resume",
                    return_value=generate_result,
                ):
                    return CliRunner().invoke(
                        cli, ["--config", str(config_path), "resume", *args]
                    )
            finally:
                os.chdir(original_cwd)

    def test_failed_generation_exits_nonzero(self):
        result = self._invoke_resume(["--job-id", "missing-123"], None)
        self.assertEqual(result.exit_code, 1, result.output)

    def test_missing_job_id_exits_nonzero(self):
        result = self._invoke_resume([], None)
        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn("请指定 --job-id", result.output)

    def test_successful_generation_exits_zero(self):
        result = self._invoke_resume(["--job-id", "ok-1"], Path("out.pdf"))
        self.assertEqual(result.exit_code, 0, result.output)


if __name__ == "__main__":
    unittest.main()
