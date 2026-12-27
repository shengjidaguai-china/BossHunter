"""Provider refusals must fail fast instead of becoming answers or retries."""

from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from bosshunter.ai import credentials, greeter, scorer
from bosshunter.ai.credentials import AIRequestError

OPENAI_CONFIG = {
    "ai": {
        "service": "custom",
        "provider": "openai_compatible",
        "base_url": "https://gateway.example/v1",
        "api_key": "test-key",
        "model": "model-x",
        "thinking": "auto",
        "thinking_budget": 2048,
    }
}


def _openai_response(payload):
    return httpx.Response(
        200,
        json=payload,
        request=httpx.Request("POST", "https://gateway.example/v1/chat/completions"),
    )


@pytest.mark.parametrize(
    "choice",
    [
        # Refusal prose in content must not be returned as the answer
        # (it would be saved as a greeting / fed to the score parser).
        {
            "finish_reason": "content_filter",
            "message": {"content": "I can't help with that.", "refusal": "I can't help"},
        },
        # Empty content must not burn every thinking/token strategy and
        # then be misreported as an empty/thinking-only response.
        {
            "finish_reason": "content_filter",
            "message": {"content": None, "refusal": "I can't help"},
        },
        {
            "finish_reason": "stop",
            "message": {"content": None, "refusal": "I can't help"},
        },
    ],
)
def test_openai_refusal_raises_typed_error_after_one_request(choice):
    with patch.object(
        credentials.httpx, "post", return_value=_openai_response({"choices": [choice]})
    ) as post:
        with pytest.raises(AIRequestError) as raised:
            credentials.call_openai_compatible_text("prompt", OPENAI_CONFIG, 256)

    assert raised.value.kind == "refusal"
    assert post.call_count == 1


def test_anthropic_refusal_stop_reason_is_not_returned_as_text():
    requests = []

    class Client:
        def __init__(self, **kwargs):
            self.messages = self

        def create(self, **kwargs):
            requests.append(kwargs)
            return SimpleNamespace(
                stop_reason="refusal",
                content=[SimpleNamespace(type="text", text="I can't help with that.")],
            )

    config = {"ai": {"api_key": "key", "model": "claude-sonnet-4-6", "thinking": "auto"}}
    with (
        patch.dict("os.environ", {}, clear=True),
        patch.object(credentials, "resolve_anthropic_model", return_value="claude-sonnet-4-6"),
        patch.dict("sys.modules", {"anthropic": SimpleNamespace(Anthropic=Client)}),
    ):
        with pytest.raises(AIRequestError) as raised:
            credentials.call_anthropic_text("prompt", config, 256)

    assert raised.value.kind == "refusal"
    assert len(requests) == 1


def test_scorer_records_refusal_as_job_failure_without_retry_or_pause():
    job = {"id": "j1", "title": "工程师", "company": "示例公司", "salary": "20-30K", "experience": "3-5年"}
    refusal = AIRequestError("refusal", "AI 服务拒绝了本次请求内容")
    with patch.object(scorer, "_call_claude", side_effect=refusal) as call:
        outcome = scorer._request_score(job, "resume", {"ai": {}}, max_attempts=3)

    assert outcome.result is None
    assert outcome.pause_reason == ""
    assert "拒绝" in outcome.failure_detail
    assert call.call_count == 1


def test_greeter_skips_refused_job_instead_of_pausing_batch():
    job = {"id": "j1", "title": "工程师", "company": "示例公司"}
    refusal = AIRequestError("refusal", "AI 服务拒绝了本次请求内容")
    with patch.object(greeter, "_generate_greeting_once", side_effect=refusal) as once:
        result = greeter._generate_with_token_retry(job, "resume", {"ai": {}})

    assert result is None
    assert once.call_count == 1
