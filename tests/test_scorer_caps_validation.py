"""Unknown scoring caps must not silently disable the score ceiling."""

import pytest

from bosshunter.ai.scorer import validate_structured_score_payload


def _payload(caps):
    return {
        "core_duties": {"score": 36, "evidence": "职责匹配"},
        "transferable_evidence": {"score": 22, "evidence": "证据充分"},
        "hard_requirements": {"score": 13, "evidence": "要求满足"},
        "tools_industry": {"score": 9, "evidence": "工具匹配"},
        "practical_fit": {"score": 10, "evidence": "条件合适"},
        "reason": "整体匹配",
        "caps": caps,
        "hard_gaps": [],
    }


def test_known_cap_still_applies():
    result = validate_structured_score_payload(_payload(["technical_required"]))
    assert result is not None
    assert result.score == 55
    assert result.caps == ("technical_required",)


@pytest.mark.parametrize("cap", [
    "technical-required", " technical_required ", "TECHNICAL_REQUIRED",
])
def test_cap_spelling_variants_are_normalized_not_dropped(cap):
    result = validate_structured_score_payload(_payload([cap]))
    assert result is not None
    assert result.score == 55
    assert result.caps == ("technical_required",)


@pytest.mark.parametrize("cap", ["technical_required_v2", "unknown_cap", 123, None, ""])
def test_unknown_cap_invalidates_payload_instead_of_uncapping(cap):
    assert validate_structured_score_payload(_payload([cap])) is None


def test_empty_caps_still_valid():
    result = validate_structured_score_payload(_payload([]))
    assert result is not None
    assert result.score == 90
