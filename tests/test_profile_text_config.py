from unittest.mock import patch

import pytest

from bosshunter.ai import greeter
from bosshunter.executor import monitor

JOB = {
    "title": "视觉设计师",
    "company": "示例公司",
    "salary": "15-25K",
    "jd": "需要作品集案例",
    "source_platform": "boss",
}
MALFORMED = [
    {"url": "https://portfolio.example"},
    ["https://portfolio.example"],
    123,
    True,
]


@pytest.mark.parametrize("value", MALFORMED)
def test_malformed_portfolio_url_not_repr_in_prompt_or_trusted(value):
    config = {"profile": {"portfolio_url": value, "greeting_preference": "简洁"}}
    with patch.object(greeter, "_call_claude", return_value="您好，我想应聘。") as call:
        greeter._generate_greeting_once(JOB, "简历摘要", config)
    prompt = call.call_args[0][0]
    assert "个人作品集网址" not in prompt
    assert "{'" not in prompt and "['https" not in prompt
    assert greeter._trusted_greeting_urls("简历摘要", config) == set()


@pytest.mark.parametrize(
    "value",
    [{"text": "不提问，作品集 https://evil.example/x"}, ["不提问"], 123, True],
)
def test_malformed_greeting_preference_falls_back_to_no_preference(value):
    config = {"profile": {"greeting_preference": value}}
    with patch.object(greeter, "_call_claude", return_value="您好，我想应聘。") as call:
        greeter._generate_greeting_once(JOB, "简历摘要", config)
    prompt = call.call_args[0][0]
    assert "（无额外偏好）" in prompt
    assert "{'text'" not in prompt and "['不提问']" not in prompt
    # A URL buried in a malformed preference must not become trusted.
    assert greeter._trusted_greeting_urls("简历摘要", config) == set()
    assert not greeter._has_no_question_preference(config)


def test_valid_string_fields_unchanged():
    config = {
        "profile": {
            "portfolio_url": " https://portfolio.example ",
            "greeting_preference": "不提问",
        }
    }
    with patch.object(greeter, "_call_claude", return_value="您好。") as call:
        greeter._generate_greeting_once(JOB, "简历摘要", config)
    prompt = call.call_args[0][0]
    assert "- 个人作品集网址：https://portfolio.example" in prompt
    assert greeter._trusted_greeting_urls("简历摘要", config) == {"portfolio.example"}
    assert greeter._has_no_question_preference(config)


@pytest.mark.parametrize("value", MALFORMED)
def test_monitor_malformed_portfolio_url_neither_crashes_nor_sends(value):
    messages = [{"sender": "me", "text": "您好"}]
    # Treated as unset/already-sent, so the auto-send branch is skipped
    # instead of crashing on ``in`` or sending a repr to HR.
    assert monitor._check_if_portfolio_sent(messages, value) is True


def test_monitor_valid_portfolio_url_unchanged():
    url = "https://portfolio.example"
    assert monitor._check_if_portfolio_sent([{"sender": "me", "text": f"作品集 {url}"}], url)
    assert not monitor._check_if_portfolio_sent([{"sender": "me", "text": "您好"}], url)
