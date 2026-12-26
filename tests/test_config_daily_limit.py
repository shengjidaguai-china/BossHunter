import pytest

from bosshunter.config import load_config


def _daily_limit(tmp_path, raw: str):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(f"throttle:\n  daily_limit: {raw}\n", encoding="utf-8")
    return load_config(config_path)["throttle"]["daily_limit"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("30", 30),
        ('"30"', 30),
        ('" 45 "', 45),
        ("30.9", 30),
        ("0", 0),
        ("-5", 0),
        ('"abc"', 30),
        ("null", 30),
        ("[30]", 30),
        ("{x: 1}", 30),
        ("true", 30),
        (".inf", 30),
        (".nan", 30),
    ],
)
def test_daily_limit_is_sanitized_on_load(tmp_path, raw, expected):
    daily_limit = _daily_limit(tmp_path, raw)
    assert daily_limit == expected
    # sender.py does this subtraction directly; it must never TypeError.
    assert daily_limit - 2 == expected - 2
