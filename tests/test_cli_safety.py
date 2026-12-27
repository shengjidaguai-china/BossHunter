from click.testing import CliRunner

from bosshunter.main import cli


def test_cli_config_missing_directory_reports_bad_parameter(tmp_path):
    missing = tmp_path / "does-not-exist" / "config.yaml"
    runner = CliRunner()
    result = runner.invoke(cli, ["--config", str(missing), "status"])

    assert result.exit_code == 2
    assert "配置目录不存在" in result.output
