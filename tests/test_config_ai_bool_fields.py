"""Quoted ai switches ("false"/"true") must parse to real booleans.

greeting_style_suggestions is checked with ``is not False`` downstream, so
the string "false" used to enable it; scoring_second_review is checked with
``is True``, so "true"/1 never enabled it.
"""

from __future__ import annotations

import pytest

from bosshunter.config import load_config


def _load(tmp_path, body: str) -> dict:
    path = tmp_path / "config.yaml"
    path.write_text(body, encoding="utf-8")
    return load_config(path)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ('"false"', False),
        ('"off"', False),
        ('"No"', False),
        ('"0"', False),
        ("0", False),
        ("false", False),
        ('"true"', True),
        ('"on"', True),
        ('"YES"', True),
        ('"1"', True),
        ("1", True),
        ("true", True),
    ],
)
@pytest.mark.parametrize("key", ["greeting_style_suggestions", "scoring_second_review"])
def test_quoted_ai_switches_parse_to_bool(tmp_path, key, raw, expected):
    cfg = _load(tmp_path, f"ai:\n  {key}: {raw}\n")
    assert cfg["ai"][key] is expected


@pytest.mark.parametrize("raw", ['"maybe"', "[true]", "{enabled: true}", "null", "2"])
@pytest.mark.parametrize("key", ["greeting_style_suggestions", "scoring_second_review"])
def test_malformed_ai_switches_fall_back_to_default(tmp_path, key, raw):
    cfg = _load(tmp_path, f"ai:\n  {key}: {raw}\n")
    assert cfg["ai"][key] is False


def test_downstream_checks_agree_after_load(tmp_path):
    cfg = _load(
        tmp_path,
        'ai:\n  greeting_style_suggestions: "false"\n  scoring_second_review: "true"\n',
    )
    ai = cfg["ai"]
    # greeter.py: ``is not False``; scorer.py: ``is True``
    assert (ai.get("greeting_style_suggestions", False) is not False) is False
    assert (ai.get("scoring_second_review", False) is True) is True


def test_defaults_unchanged_when_absent(tmp_path):
    cfg = _load(tmp_path, "ai:\n  model: some-model\n")
    assert cfg["ai"]["greeting_style_suggestions"] is False
    assert cfg["ai"]["scoring_second_review"] is False
