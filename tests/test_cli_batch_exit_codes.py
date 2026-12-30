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


def _invoke(args, target, side_effect):
    original_cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        config_path = Path(tmp) / "config.yaml"
        config_path.write_text("{}\n", encoding="utf-8")
        try:
            with (
                patch("bosshunter.browser.ownership.browser_execution", _fake_browser_execution),
                patch(target, side_effect=side_effect),
            ):
                return CliRunner().invoke(cli, ["--config", str(config_path), *args])
        finally:
            os.chdir(original_cwd)


def _with_report(key, report, result):
    def run(config, **_kwargs):
        config[key] = report
        return result

    return run


class CliBatchExitCodeTests(unittest.TestCase):
    def test_score_all_failed_exits_1_but_empty_and_partial_exit_0(self):
        cases = [
            ({"requested_count": 3, "failed_count": 3}, (0, 0), 1),
            ({"error": "无法读取简历文件"}, (0, 0), 1),
            ({"requested_count": 3, "pause_reason": "AI 服务暂停"}, (0, 0), 1),
            ({"requested_count": 0}, (0, 0), 0),
            ({"requested_count": 3, "filtered_count": 3}, (0, 3), 0),
            ({"requested_count": 3, "failed_count": 1, "pause_reason": "AI 服务暂停"}, (1, 1), 0),
        ]
        for report, result, expected in cases:
            with self.subTest(report=report, result=result):
                invoked = _invoke(
                    ["score"],
                    "bosshunter.ai.scorer.score_jobs",
                    _with_report("_workbench_score_report", report, result),
                )
                self.assertEqual(invoked.exit_code, expected, invoked.output)

    def test_greet_all_failed_exits_1_but_empty_preserved_and_partial_exit_0(self):
        cases = [
            ({"pause_reason": "AI 配置错误"}, 0, 1),
            ({"requested_count": 2, "failed_count": 2}, 0, 1),
            ({"requested_count": 0, "failed_count": 0}, 0, 0),
            ({"requested_count": 2, "skipped_existing": 2}, 0, 0),
            ({"requested_count": 2, "failed_count": 1, "pause_reason": "AI 服务暂停"}, 1, 0),
        ]
        for report, result, expected in cases:
            with self.subTest(report=report, result=result):
                invoked = _invoke(
                    ["greet"],
                    "bosshunter.ai.greeter.generate_greetings",
                    _with_report("_workbench_greeting_report", report, result),
                )
                self.assertEqual(invoked.exit_code, expected, invoked.output)

    def test_send_all_failed_exits_1_but_deferred_and_partial_exit_0(self):
        cases = [
            ({"attempted_count": 3, "failed_count": 3}, 0, 1),
            ({"attempted_count": 1, "failed_count": 0, "stop_reason": "captcha"}, 0, 1),
            ({"attempted_count": 0, "stop_reason": "daily_limit"}, 0, 0),
            ({"attempted_count": 0, "stop_reason": "outside_window"}, 0, 0),
            ({"attempted_count": 0, "stop_reason": "no_ready_jobs"}, 0, 0),
            ({"attempted_count": 3, "failed_count": 1}, 2, 0),
        ]
        for report, result, expected in cases:
            with self.subTest(report=report, result=result):
                invoked = _invoke(
                    ["send"],
                    "bosshunter.executor.sender.send_greetings",
                    _with_report("_workbench_send_report", report, result),
                )
                self.assertEqual(invoked.exit_code, expected, invoked.output)


if __name__ == "__main__":
    unittest.main()
