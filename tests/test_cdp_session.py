from unittest.mock import Mock, patch

import pytest

from bosshunter.browser.session import CDPSession


def test_cdp_session_stops_playwright_when_connect_over_cdp_fails():
    pw = Mock()
    pw.chromium.connect_over_cdp.side_effect = RuntimeError("connection refused")
    launcher = Mock()
    launcher.start.return_value = pw

    session = CDPSession()
    with (
        patch("bosshunter.browser.session.check_chrome_connection", return_value={"Browser": "Chrome"}),
        patch("bosshunter.browser.session.sync_playwright", return_value=launcher),
    ):
        with pytest.raises(RuntimeError, match="connection refused"):
            session.connect()

    pw.stop.assert_called_once()
    assert session._pw is None


def test_cdp_session_skips_global_precheck_for_custom_url():
    pw = Mock()
    browser = Mock(contexts=[])
    pw.chromium.connect_over_cdp.return_value = browser
    launcher = Mock()
    launcher.start.return_value = pw

    session = CDPSession(cdp_url="http://127.0.0.1:9333")
    with (
        patch("bosshunter.browser.session.check_chrome_connection", return_value=None) as precheck,
        patch("bosshunter.browser.session.sync_playwright", return_value=launcher),
    ):
        assert session.connect() is True

    precheck.assert_not_called()
    pw.chromium.connect_over_cdp.assert_called_once_with("http://127.0.0.1:9333")
