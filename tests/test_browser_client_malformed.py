"""RuntimeClient degrades malformed runtime responses / unencodable input.

Complements the evaluate non-JSON / targets non-object handling: deeply
nested JSON (RecursionError), non-string targetId, and lone surrogates in
request text/params (UnicodeEncodeError) must degrade to None/False like
every other client failure instead of crashing callers.
"""

from unittest.mock import patch

import httpx
import pytest

from bosshunter.browser.client import RuntimeClient

DEEP = b"[" * 10000 + b"]" * 10000


def _client() -> RuntimeClient:
    return RuntimeClient({})


def test_evaluate_deeply_nested_json_returns_none():
    response = httpx.Response(200, content=b'{"value":' + DEEP + b"}")
    with patch("bosshunter.browser.client.httpx.post", return_value=response):
        assert _client().evaluate("target-1", "1 + 1") is None


def test_evaluate_deeply_nested_error_json_returns_none():
    response = httpx.Response(500, content=DEEP)
    with patch("bosshunter.browser.client.httpx.post", return_value=response):
        assert _client().evaluate("target-1", "1 + 1") is None


def test_targets_deeply_nested_json_returns_empty():
    response = httpx.Response(200, content=DEEP)
    with patch("bosshunter.browser.client.httpx.get", return_value=response):
        assert _client().targets() == []


def test_health_deeply_nested_json_returns_none():
    response = httpx.Response(200, content=b'{"ok":' + DEEP + b"}")
    with patch("bosshunter.browser.client.httpx.get", return_value=response):
        assert _client().health() is None


@pytest.mark.parametrize("target_id", [{"x": 1}, ["a"], 123, True, "", None])
def test_new_tab_non_string_target_id_returns_none(target_id):
    response = httpx.Response(200, json={"targetId": target_id})
    with patch("bosshunter.browser.client.httpx.get", return_value=response):
        assert _client().new_tab("https://example.com") is None


def test_new_tab_string_target_id_kept():
    response = httpx.Response(200, json={"targetId": "abc-123"})
    with patch("bosshunter.browser.client.httpx.get", return_value=response):
        assert _client().new_tab("https://example.com") == "abc-123"


def test_surrogate_expression_returns_none():
    # Real httpx encoding: lone surrogates (e.g. from model/platform JSON
    # "\ud800") raise UnicodeEncodeError before any request is sent.
    assert _client().evaluate("target-1", '"\ud800"') is None


def test_surrogate_type_text_returns_false():
    assert _client().type_text("target-1", "hi\ud800there") is False


def test_surrogate_navigate_url_returns_false():
    assert _client().navigate("target-1", "https://example.com/\ud800") is False


def test_surrogate_set_files_returns_false():
    assert _client().set_files("target-1", "input", ["/tmp/\ud800.pdf"]) is False
