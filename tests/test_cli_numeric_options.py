import os
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from bosshunter.main import cli


@pytest.fixture(autouse=True)
def restore_cwd():
    cwd = Path.cwd()
    yield
    os.chdir(cwd)


@pytest.fixture
def config_path(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("{}\n", encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_scrape_limit_must_be_positive(config_path, limit):
    with patch("bosshunter.scraper.jobs.scrape_jobs") as scrape:
        result = CliRunner().invoke(cli, ["--config", config_path, "scrape", "--limit", limit])

    assert result.exit_code == 2
    scrape.assert_not_called()


def test_scrape_positive_limit_is_passed_through(config_path):
    with patch("bosshunter.scraper.jobs.scrape_jobs", return_value=0) as scrape:
        result = CliRunner().invoke(cli, ["--config", config_path, "scrape", "--limit", "5"])

    assert result.exit_code == 0, result.output
    assert scrape.call_args.args[2] == 5


@pytest.mark.parametrize("interval", ["0", "-5"])
def test_monitor_interval_must_be_positive(config_path, interval):
    with patch("bosshunter.executor.monitor.monitor_and_send_resumes") as monitor:
        result = CliRunner().invoke(
            cli, ["--config", config_path, "monitor", "--once", "--interval", interval]
        )

    assert result.exit_code == 2
    monitor.assert_not_called()


def test_monitor_positive_interval_is_accepted(config_path):
    summary = {"replied": 0, "skipped": 0}
    with patch("bosshunter.executor.monitor.monitor_and_send_resumes", return_value=summary):
        result = CliRunner().invoke(
            cli, ["--config", config_path, "monitor", "--once", "--interval", "30"]
        )

    assert result.exit_code == 0, result.output
