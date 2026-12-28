import pytest

from bosshunter.config import load_config


def _load(tmp_path, profile_yaml):
    path = tmp_path / "config.yaml"
    path.write_text(f"profile:\n{profile_yaml}")
    return load_config(path)["profile"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ('"false"', False),
        ('"off"', False),
        ('"no"', False),
        ('"0"', False),
        ('"true"', True),
        ('"on"', True),
        ('"yes"', True),
        ('"1"', True),
        ("0", False),
        ("1", True),
        ("false", False),
        ("true", True),
    ],
)
def test_allow_internship_quoted_bool_parsed(tmp_path, raw, expected):
    profile = _load(tmp_path, f"  allow_internship: {raw}\n")
    assert profile["allow_internship"] is expected


def test_quoted_false_does_not_enable_switches(tmp_path):
    profile = _load(
        tmp_path,
        '  allow_internship: "false"\n'
        '  ai_greeting_enabled: "false"\n'
        '  hr_active_keep_unknown: "false"\n',
    )
    assert profile["allow_internship"] is False
    assert profile["ai_greeting_enabled"] is False
    assert profile["hr_active_keep_unknown"] is False


def test_quoted_true_internship_disables_salary_filter(tmp_path):
    profile = _load(
        tmp_path,
        '  allow_internship: "true"\n  filter_unparsed_salary: "true"\n',
    )
    assert profile["allow_internship"] is True
    # Same as a real `true`: daily internship pay must not be filtered out.
    assert profile["filter_unparsed_salary"] is False


@pytest.mark.parametrize("raw", ['"maybe"', "[]", "{}", "null", "2"])
def test_malformed_bool_falls_back_to_default(tmp_path, raw):
    profile = _load(
        tmp_path,
        f"  allow_internship: {raw}\n  ai_greeting_enabled: {raw}\n",
    )
    assert profile["allow_internship"] is False  # default off
    assert profile["ai_greeting_enabled"] is True  # default on
