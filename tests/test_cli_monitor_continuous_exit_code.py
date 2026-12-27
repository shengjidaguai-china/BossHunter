from types import SimpleNamespace

import pytest

from bosshunter import main


def _run_continuous(monkeypatch, summaries):
    """Invoke `monitor` (continuous mode) with scripted cycle summaries.

    Each entry is either a summary dict or an exception instance to raise.
    """
    calls = iter(summaries)

    def fake_monitor(config):
        item = next(calls)
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(
        "bosshunter.executor.monitor.monitor_and_send_resumes", fake_monitor
    )
    monkeypatch.setattr(
        "bosshunter.executor.monitor.get_effective_monitor_interval_minutes",
        lambda config, interval: 1,
    )
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    ctx = SimpleNamespace(obj={"config": {}})
    return main.monitor.callback.__wrapped__(ctx, False, None)


def test_continuous_monitor_risk_stop_exits_nonzero(monkeypatch):
    with pytest.raises(SystemExit) as excinfo:
        _run_continuous(monkeypatch, [{"stop_reason": "platform_risk"}])

    assert excinfo.value.code == 1


def test_continuous_monitor_risk_stop_after_healthy_round_exits_nonzero(monkeypatch):
    with pytest.raises(SystemExit) as excinfo:
        _run_continuous(
            monkeypatch,
            [{"replied": 1}, {"stop_reason": "platform_risk"}],
        )

    assert excinfo.value.code == 1


def test_continuous_monitor_keyboard_interrupt_stays_clean(monkeypatch):
    # Ctrl+C is a user-requested stop, not a failure: no SystemExit.
    assert _run_continuous(monkeypatch, [KeyboardInterrupt()]) is None
