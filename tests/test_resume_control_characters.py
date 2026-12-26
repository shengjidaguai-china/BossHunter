"""Model-generated resume Markdown must not carry control/bidi characters."""

from __future__ import annotations

import pytest

from bosshunter.ai.resume import (
    RESUME_COMPLETION_MARKER,
    _resume_html,
    _strip_completion_marker,
    save_resume_draft,
)


def test_model_output_strips_ansi_bidi_and_control_characters():
    raw = (
        "# 张三\x1b[31m红色\x1b[0m\n\n"
        "## 个人优势\n"
        "- 熟悉\u202e倒置\u202c文本\x00\x07\x7f\n"
        f"{RESUME_COMPLETION_MARKER}"
    )
    body, issue = _strip_completion_marker(raw)
    assert issue is None
    assert body == "# 张三红色\n\n## 个人优势\n- 熟悉倒置文本\n"
    html = _resume_html(body)
    assert "\x1b" not in html
    assert "\u202e" not in html
    assert "\x00" not in html


def test_pure_control_character_output_is_empty():
    body, issue = _strip_completion_marker(
        f"\x1b[31m\x00\u202e\x07\n{RESUME_COMPLETION_MARKER}"
    )
    assert body is None
    assert issue == "生成结果为空"


def test_legitimate_text_and_markdown_structure_kept():
    raw = (
        "# 张三 👩\u200d💻\n\n"
        "## 个人优势\n"
        "- 熟悉 Python、C++；熟悉\t制表与中文标点。\n"
        f"{RESUME_COMPLETION_MARKER}"
    )
    body, issue = _strip_completion_marker(raw)
    assert issue is None
    assert body == (
        "# 张三 👩\u200d💻\n\n"
        "## 个人优势\n"
        "- 熟悉 Python、C++；熟悉\t制表与中文标点。\n"
    )


def test_edited_draft_of_only_control_characters_is_rejected():
    with pytest.raises(ValueError, match="图片简历内容不能为空"):
        save_resume_draft("job-1", "\x1b[31m\x00\u202e", {})
