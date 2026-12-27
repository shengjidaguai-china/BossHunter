"""Opening a monitor tab must not leak it when bookkeeping fails afterwards."""

from unittest.mock import patch

import pytest

from bosshunter.executor import monitor

CHAT_URL = "https://www.zhipin.com/web/geek/chat"


class _BadThrottle:
    has_marked_request = False

    def mark(self):
        raise RuntimeError("mark boom")


def test_mark_failure_closes_fresh_tab_and_reraises():
    closed = []
    with patch.object(monitor, "new_tab", return_value="t1"), patch.object(
        monitor, "close_tab", side_effect=lambda t: closed.append(t) or True
    ):
        with pytest.raises(RuntimeError, match="mark boom"):
            monitor._open_monitor_tab(
                CHAT_URL, {"_monitor_request_throttle": _BadThrottle()}
            )
    assert closed == ["t1"]


def test_mark_failure_close_error_does_not_mask_original():
    with patch.object(monitor, "new_tab", return_value="t1"), patch.object(
        monitor, "close_tab", side_effect=OSError("close boom")
    ):
        with pytest.raises(RuntimeError, match="mark boom"):
            monitor._open_monitor_tab(
                CHAT_URL, {"_monitor_request_throttle": _BadThrottle()}
            )


def test_successful_open_returns_tab_without_closing():
    closed = []
    with patch.object(monitor, "new_tab", return_value="t1"), patch.object(
        monitor, "close_tab", side_effect=lambda t: closed.append(t) or True
    ):
        assert monitor._open_monitor_tab(CHAT_URL, {}) == "t1"
    assert closed == []


@pytest.mark.parametrize("probe", [None, RuntimeError("info boom")])
def test_stale_reused_tab_is_closed_and_forgotten(probe):
    monitor._SHARED_MONITOR_TARGETS.add("old-1")
    closed = []
    config = {
        "_monitor_reuse_chat_tab": True,
        "_monitor_runtime_state": {"chat_target_id": "old-1"},
    }
    info = patch.object(
        monitor,
        "get_page_info",
        side_effect=probe if isinstance(probe, Exception) else None,
        return_value=None if probe is None else None,
    )
    try:
        with info, patch.object(monitor, "new_tab", return_value="new-1"), patch.object(
            monitor,
            "_browser_close_tab",
            side_effect=lambda t: closed.append(t) or True,
        ):
            target_id, reused = monitor._get_monitor_chat_target(CHAT_URL, config)
    finally:
        monitor._SHARED_MONITOR_TARGETS.discard("old-1")
    assert (target_id, reused) == ("new-1", False)
    assert closed == ["old-1"]
    assert "old-1" not in monitor._SHARED_MONITOR_TARGETS
    assert config["_monitor_runtime_state"] == {"chat_target_id": "new-1"}


def test_live_reused_tab_is_kept():
    config = {
        "_monitor_reuse_chat_tab": True,
        "_monitor_runtime_state": {"chat_target_id": "old-1"},
    }
    with patch.object(monitor, "get_page_info", return_value={"url": CHAT_URL}), patch.object(
        monitor, "new_tab"
    ) as new_tab:
        assert monitor._get_monitor_chat_target(CHAT_URL, config) == ("old-1", True)
    new_tab.assert_not_called()


def test_non_dict_runtime_state_is_replaced():
    config = {"_monitor_reuse_chat_tab": True, "_monitor_runtime_state": ["bogus"]}
    with patch.object(monitor, "new_tab", return_value="new-1"):
        assert monitor._get_monitor_chat_target(CHAT_URL, config) == ("new-1", False)
    assert config["_monitor_runtime_state"] == {"chat_target_id": "new-1"}
