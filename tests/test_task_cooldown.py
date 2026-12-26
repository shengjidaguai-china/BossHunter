import pytest

from bosshunter.web.tasks import WorkbenchTask, wait_for_initial_monitor_cooldown


def _run_cooldown(config):
    task = WorkbenchTask(id="cooldown", mode="full", label="运行全流程")
    task.stop_requested.set()
    logs = []
    cancelled = wait_for_initial_monitor_cooldown(
        task, config, lambda _task, message: logs.append(message)
    )
    return cancelled, logs


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, "abc"])
def test_malformed_cooldown_falls_back_to_default(value):
    cancelled, logs = _run_cooldown({"monitor": {"initial_cooldown_minutes": value}})

    assert cancelled is True
    assert any("10 分钟" in message for message in logs)


def test_non_dict_monitor_section_falls_back_to_default():
    cancelled, logs = _run_cooldown({"monitor": "10"})

    assert cancelled is True
    assert any("10 分钟" in message for message in logs)


def test_cooldown_is_clamped_to_schema_maximum():
    cancelled, logs = _run_cooldown({"monitor": {"initial_cooldown_minutes": 9999}})

    assert cancelled is True
    assert any("120 分钟" in message for message in logs)


@pytest.mark.parametrize("value", [0, -5])
def test_non_positive_cooldown_does_not_wait(value):
    cancelled, logs = _run_cooldown({"monitor": {"initial_cooldown_minutes": value}})

    assert cancelled is False
    assert logs == []
