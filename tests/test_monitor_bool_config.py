"""Boolean monitor switches written as quoted YAML strings must not enable sending."""

from unittest.mock import MagicMock, patch

import pytest

import bosshunter.executor.monitor as monitor
from bosshunter.executor.monitor import _check_follow_ups

_config_bool = getattr(monitor, "_config_bool", lambda value, *, default: bool(value))


@pytest.mark.parametrize("value", ["false", "False", " off ", "no", "0", False, 0])
def test_config_bool_false_values(value):
    assert _config_bool(value, default=True) is False


@pytest.mark.parametrize("value", ["true", "True", " on ", "yes", "1", True, 1])
def test_config_bool_true_values(value):
    assert _config_bool(value, default=False) is True


@pytest.mark.parametrize("value", [None, "maybe", [], {}, 2])
def test_config_bool_malformed_falls_back_to_default(value):
    assert _config_bool(value, default=False) is False
    assert _config_bool(value, default=True) is True


@pytest.mark.parametrize("enabled", ["false", "off", "0", False])
def test_follow_up_disabled_string_does_not_send(enabled):
    config = {"follow_up": {"enabled": enabled, "skip_weekends": False}}
    with patch.object(monitor, "get_db") as get_db:
        assert _check_follow_ups(config, MagicMock()) == 0
    get_db.assert_not_called()


def test_follow_up_enabled_string_true_proceeds():
    config = {"follow_up": {"enabled": "true", "skip_weekends": "false"}}
    db = MagicMock()
    with patch.object(monitor, "get_db", return_value=db), patch.object(
        monitor, "get_jobs_by_status", return_value=[]
    ):
        assert _check_follow_ups(config, MagicMock()) == 0
    db.close.assert_called_once()
