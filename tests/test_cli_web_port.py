from unittest.mock import patch

import pytest
from click.testing import CliRunner

import bosshunter.main as main


def _invoke_web(monkeypatch, tmp_path, *args):
	monkeypatch.chdir(tmp_path)
	with (
		patch.object(main, "load_config", return_value={}),
		patch.object(main, "migrate_legacy_credentials", return_value=False),
		patch.object(main, "_hint_star_support", return_value=None),
		patch("bosshunter.browser.configure", return_value=None),
		patch("bosshunter.web.server.run_server") as run_server,
	):
		result = CliRunner().invoke(main.cli, ["web", "--no-open", *args])
	return result, run_server


@pytest.mark.parametrize("port", ["0", "-1", "65536", "99999"])
def test_web_rejects_out_of_range_port(monkeypatch, tmp_path, port):
	result, run_server = _invoke_web(monkeypatch, tmp_path, "--port", port)

	assert result.exit_code == 2
	assert "Invalid value for '--port'" in result.output
	run_server.assert_not_called()


@pytest.mark.parametrize("port", ["1", "8686", "65535"])
def test_web_accepts_valid_port(monkeypatch, tmp_path, port):
	result, run_server = _invoke_web(monkeypatch, tmp_path, "--port", port)

	assert result.exit_code == 0, result.output
	run_server.assert_called_once_with(host="127.0.0.1", port=int(port), open_browser=False)
