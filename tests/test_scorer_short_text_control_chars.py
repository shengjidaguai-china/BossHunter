"""Model-derived score text must not persist terminal/bidi control chars."""

from bosshunter.ai.scorer import _normalize_short_text, _structured_score_result


def test_normalize_short_text_strips_ansi_nul_and_bidi_controls():
    assert _normalize_short_text("匹配\x1b[31m红色\x1b[0m", 200) == "匹配[31m红色[0m"
    assert _normalize_short_text("理由\u202e倒置\u202c文本", 200) == "理由倒置文本"
    assert _normalize_short_text("a\x00b\x07c\x7fd", 200) == "abcd"
    assert _normalize_short_text("\u2066隔离\u2069", 200) == "隔离"


def test_normalize_short_text_keeps_legitimate_text_and_whitespace_folding():
    assert _normalize_short_text("正常 理由\n换行\t制表", 200) == "正常 理由 换行 制表"
    # ZWJ emoji sequences and CJK punctuation are legitimate format text.
    assert _normalize_short_text("家庭👨\u200d👩\u200d👧，匹配。", 200) == "家庭👨\u200d👩\u200d👧，匹配。"
    assert _normalize_short_text(None, 200) == ""
    assert _normalize_short_text(123, 200) == ""


def _structured_payload(reason):
    return {
        "core_duties": {"score": 30, "evidence": "职责\x1b[31m匹配"},
        "transferable_evidence": {"score": 20, "evidence": "证据\u202e充足"},
        "hard_requirements": {"score": 10, "evidence": "本科"},
        "tools_industry": {"score": 8, "evidence": "Python"},
        "practical_fit": {"score": 8, "evidence": "成都"},
        "caps": [],
        "reason": reason,
        "missing": "缺\x00失项",
        "role_summary": "后端\u202c开发",
        "hard_gaps": ["缺\u202e口"],
    }


def test_structured_score_result_sanitizes_persisted_text_fields():
    result = _structured_score_result(_structured_payload("总体\x1b[32m匹配"))
    assert result is not None
    for text in (
        result.reason,
        result.summary_reason,
        result.missing,
        result.role_summary,
        *result.component_evidence.values(),
        *result.hard_gaps,
    ):
        assert "\x1b" not in text
        assert "\x00" not in text
        assert "\u202e" not in text
        assert "\u202c" not in text
    assert "总体[32m匹配" in result.reason


def test_reason_of_only_control_chars_is_rejected_as_empty():
    assert _structured_score_result(_structured_payload("\x1b\x00\u202e")) is None
