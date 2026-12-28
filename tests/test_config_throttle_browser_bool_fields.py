"""throttle/browser boolean switches written as quoted YAML strings."""

from __future__ import annotations

import pytest

from bosshunter.config import load_config


def _load(tmp_path, text: str) -> dict:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


@pytest.mark.parametrize(
    "raw", ['"false"', '"off"', '"no"', '"0"', '" False "', "0", "false"]
)
def test_quoted_false_switches_turn_off(tmp_path, raw):
    cfg = _load(
        tmp_path,
        f"throttle:\n  browse_before_greet: {raw}\n"
        f"browser:\n  auto_start_proxy: {raw}\n"
        f"  enable_port_guard: {raw}\n"
        f"  site_patterns: {raw}\n",
    )
    assert cfg["throttle"]["browse_before_greet"] is False
    assert cfg["browser"]["auto_start_proxy"] is False
    assert cfg["browser"]["enable_port_guard"] is False
    assert cfg["browser"]["site_patterns"] is False


@pytest.mark.parametrize("raw", ['"true"', '"on"', '"yes"', '"1"', "1", "true"])
def test_quoted_true_switches_stay_on(tmp_path, raw):
    cfg = _load(
        tmp_path,
        f"throttle:\n  browse_before_greet: {raw}\n"
        f"browser:\n  auto_start_proxy: {raw}\n",
    )
    assert cfg["throttle"]["browse_before_greet"] is True
    assert cfg["browser"]["auto_start_proxy"] is True


@pytest.mark.parametrize("raw", ['"maybe"', "[]", "{}", "null", "2", '""'])
def test_malformed_switches_fall_back_to_default(tmp_path, raw):
    cfg = _load(
        tmp_path,
        f"throttle:\n  browse_before_greet: {raw}\n"
        f"browser:\n  enable_port_guard: {raw}\n",
    )
    assert cfg["throttle"]["browse_before_greet"] is True
    assert cfg["browser"]["enable_port_guard"] is True


def test_missing_switches_keep_defaults(tmp_path):
    cfg = _load(tmp_path, "throttle:\n  daily_limit: 10\n")
    assert cfg["throttle"]["browse_before_greet"] is True
    assert cfg["browser"]["auto_start_proxy"] is True
    assert cfg["browser"]["enable_port_guard"] is True
    assert cfg["browser"]["site_patterns"] is True
