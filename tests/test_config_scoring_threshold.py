import pytest

from bosshunter.config import load_config


def _threshold(tmp_path, yaml_value):
    path = tmp_path / "config.yaml"
    path.write_text(f"scoring:\n  threshold: {yaml_value}\n", encoding="utf-8")
    return load_config(path)["scoring"]["threshold"]


@pytest.mark.parametrize(
    "yaml_value",
    ["high", "true", ".nan", ".inf", "-.inf", "[71]", "{value: 71}", "null", "''"],
)
def test_malformed_threshold_falls_back_to_default(tmp_path, yaml_value):
    assert _threshold(tmp_path, yaml_value) == 71


@pytest.mark.parametrize(
    ("yaml_value", "expected"),
    [
        ("80", 80),
        ("'80'", 80),
        ("70.5", 70.5),
        ("0", 0),
        ("100", 100),
        ("999", 100),
        ("-5", 0),
    ],
)
def test_numeric_threshold_is_kept_and_clamped(tmp_path, yaml_value, expected):
    threshold = _threshold(tmp_path, yaml_value)
    assert threshold == expected
    # Downstream consumers compare and int() the value; neither may raise.
    assert (80 >= threshold) in (True, False)
    int(threshold)
