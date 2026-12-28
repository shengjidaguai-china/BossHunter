"""The sender must never open a non-BOSS job URL in the logged-in browser."""

from unittest.mock import patch

import pytest

from bosshunter.executor import sender


def _attempt(url):
    opened = []
    with (
        patch.object(sender, "get_page_targets", return_value=[]),
        patch.object(
            sender, "new_tab",
            side_effect=lambda u, background=True: opened.append(u) or None,
        ),
    ):
        result, target = sender._send_greeting_once(
            {"id": "1", "company": "示例公司", "title": "工程师", "url": url},
            "您好",
            {"browse_before_greet": False},
        )
    return result, target, opened


@pytest.mark.parametrize("url", [
    "https://evil.example/phish",
    "https://www.zhipin.com.evil.example/job_detail/abc.html",
    "https://evil.example@www.zhipin.com/job_detail/abc.html",
    "https://www.zhipin.com:8443/job_detail/abc.html",
    "javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "file:///etc/passwd",
    "//www.zhipin.com/job_detail/abc.html",
    "",
    None,
    12345,
])
def test_foreign_or_malformed_job_url_is_never_opened(url):
    result, target, opened = _attempt(url)
    assert opened == []
    assert target is None
    assert result["success"] is False
    assert result["error"] == "invalid_job_url"


@pytest.mark.parametrize("url", [
    "https://www.zhipin.com/job_detail/abc123.html",
    "https://www.zhipin.com/job_detail/abc123.html?securityId=xyz",
    "http://www.zhipin.com/job_detail/abc123.html",
])
def test_boss_job_url_still_opens(url):
    result, _target, opened = _attempt(url)
    assert opened == [url]
    # new_tab is mocked to fail, so the attempt stops at open_page_failed
    # rather than the URL guard.
    assert result["error"] == "open_page_failed"
