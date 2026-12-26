"""Malformed extra_highlights config must not corrupt the greeting prompt."""

from unittest.mock import patch

from bosshunter.ai import greeter

JOB = {
    "title": "工程师",
    "company": "某公司",
    "salary": "10K",
    "jd": "负责产品开发",
    "source_platform": "boss",
}


def _prompt_for(highlights):
    config = {"profile": {"extra_highlights": highlights}}
    with patch.object(greeter, "_call_claude", return_value="您好，想应聘这个岗位。") as call:
        greeting = greeter._generate_greeting_once(JOB, "简历内容", config)
    assert greeting
    return call.call_args.args[0]


def test_scalar_string_highlight_is_one_line_not_per_character():
    prompt = _prompt_for("有RAG经验")
    assert "- 有RAG经验" in prompt
    assert "- 有\n" not in prompt


def test_non_scalar_highlights_are_dropped_not_repr():
    prompt = _prompt_for([{"text": "x"}, ["y"], True, None, "真实亮点"])
    assert "- 真实亮点" in prompt
    assert "{'text'" not in prompt
    assert "['y']" not in prompt
    assert "- True" not in prompt
    assert "- None" not in prompt


def test_mapping_or_number_highlights_do_not_crash():
    for highlights in ({"text": "有RAG经验"}, 123):
        prompt = _prompt_for(highlights)
        assert "（无额外亮点配置）" in prompt


def test_valid_list_and_number_elements_preserved():
    prompt = _prompt_for(["有用户研究经验", 123])
    assert "- 有用户研究经验" in prompt
    assert "- 123" in prompt
