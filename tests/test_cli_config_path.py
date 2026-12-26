import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from bosshunter.main import cli


@pytest.fixture(autouse=True)
def restore_cwd():
    cwd = Path.cwd()
    yield
    os.chdir(cwd)


def test_explicit_missing_config_is_a_usage_error(tmp_path):
    result = CliRunner().invoke(cli, ["--config", str(tmp_path / "config.yaml")])

    assert result.exit_code == 2
    assert "does not exist" in result.output


def test_explicit_config_in_missing_directory_is_a_usage_error(tmp_path):
    result = CliRunner().invoke(cli, ["--config", str(tmp_path / "nope" / "config.yaml")])

    assert result.exit_code == 2
    assert "does not exist" in result.output


def test_explicit_config_directory_is_a_usage_error(tmp_path):
    result = CliRunner().invoke(cli, ["--config", str(tmp_path)])

    assert result.exit_code == 2


def test_explicit_existing_config_still_loads(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("{}\n", encoding="utf-8")

    result = CliRunner().invoke(cli, ["--config", str(config_path)])

    assert result.exit_code == 0, result.output
