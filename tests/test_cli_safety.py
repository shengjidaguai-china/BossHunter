import io
from unittest.mock import patch

from click.testing import CliRunner
from rich.console import Console

from bosshunter import main as cli_main
from bosshunter.main import cli


def test_monitor_command_escapes_rich_markup_in_loop_error(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("{}\n", encoding="utf-8")
    buf = io.StringIO()
    test_console = Console(file=buf, force_terminal=False, color_system=None, width=120)
    runner = CliRunner()
    with (
        patch.object(cli_main, "console", test_console),
        patch("bosshunter.browser.configure"),
        patch("bosshunter.browser.ownership.browser_execution") as be,
        patch("bosshunter.executor.monitor.monitor_and_send_resumes", side_effect=[RuntimeError("boom [/][/]"), {"stop_reason": "done"}]),
        patch("time.sleep"),
    ):
        be.return_value.__enter__.return_value = None
        be.return_value.__exit__.return_value = False
        result = runner.invoke(cli_main.cli, ["--config", str(cfg), "monitor"])

    assert result.exit_code == 0, result.output
    assert "boom [/][/]" in buf.getvalue()


def test_cli_config_missing_directory_reports_bad_parameter(tmp_path):
    missing = tmp_path / "does-not-exist" / "config.yaml"
    runner = CliRunner()
    result = runner.invoke(cli, ["--config", str(missing), "status"])

    assert result.exit_code == 2
    assert "配置目录不存在" in result.output
