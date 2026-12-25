"""Bounded retention of background task objects and per-task logs."""

from datetime import datetime, timedelta
from threading import Event

import pytest

from bosshunter.web import server, tasks
from bosshunter.web.tasks import (
    DEFAULT_MAX_RETAINED_TASKS,
    MAX_TASK_LOGS,
    TaskAlreadyRunningError,
    WorkbenchTask,
    WorkbenchTaskRunner,
)


def test_terminal_tasks_and_references_are_bounded():
	runner = WorkbenchTaskRunner({"collect": lambda *_: None}, max_retained_tasks=3)
	task_ids = []
	for _ in range(7):
		task_ids.append(runner.start("collect", {})["id"])
		runner.wait(timeout=5)

	status = runner.status()
	assert status["active"] is None
	assert [item["id"] for item in status["tasks"]] == task_ids[-3:]
	assert status["last_task"]["id"] == task_ids[-1]
	for dropped in task_ids[:-3]:
		assert dropped not in runner._tasks
		assert dropped not in runner._threads
		assert dropped not in runner._deadline_timers
	assert len(runner._threads) == 0
	assert len(runner._deadline_timers) == 0


def test_default_retention_is_bounded():
	# Pin the order of magnitude so the default cannot regress to unbounded.
	assert 1 <= DEFAULT_MAX_RETAINED_TASKS <= 50
	runner = WorkbenchTaskRunner({"collect": lambda *_: None})
	for _ in range(DEFAULT_MAX_RETAINED_TASKS + 5):
		runner.start("collect", {})
		runner.wait(timeout=5)
	assert len(runner.status()["tasks"]) == DEFAULT_MAX_RETAINED_TASKS
	assert len(runner._threads) == 0
	assert len(runner._deadline_timers) == 0


def test_active_task_is_never_pruned_and_keeps_exclusivity():
	entered, release = Event(), Event()

	def blocked(task, config):
		entered.set()
		assert release.wait(timeout=5)

	runner = WorkbenchTaskRunner({"collect": lambda *_: None}, max_retained_tasks=1)
	for _ in range(3):
		runner.start("collect", {})
		runner.wait(timeout=5)
	assert len(runner.status()["tasks"]) == 1

	runner._executors["collect"] = blocked
	active_id = runner.start("collect", {})["id"]
	assert entered.wait(timeout=2)
	with pytest.raises(TaskAlreadyRunningError):
		runner.start("collect", {})
	# A prune triggered while the task is active must never drop it.
	runner._prune_locked()
	assert runner.status()["active"]["id"] == active_id
	assert active_id in runner._tasks
	assert len(runner.status()["tasks"]) == 2

	release.set()
	runner.wait(timeout=5)
	assert runner.status()["active"] is None
	assert len(runner.status()["tasks"]) == 1


def test_expired_deadline_start_is_pruned(monkeypatch):
	monkeypatch.setattr(
		tasks,
		"_deadline_from_config",
		lambda *_: datetime.now() - timedelta(seconds=1),
	)
	runner = WorkbenchTaskRunner({"monitor": lambda *_: None}, max_retained_tasks=1)
	snapshots = [runner.start("monitor", {"throttle": {"send_windows": []}}) for _ in range(3)]
	assert all(snap["status"] == "stopped" for snap in snapshots)
	assert [item["id"] for item in runner.status()["tasks"]] == [snapshots[-1]["id"]]
	assert snapshots[-1]["id"] in runner._tasks
	assert snapshots[-1]["id"] not in runner._threads


def test_task_logs_are_bounded():
	assert 1 <= MAX_TASK_LOGS <= 5000
	task = WorkbenchTask(id="t-1", mode="collect", label="单独采集")
	for index in range(MAX_TASK_LOGS + 250):
		task.append_log(f"line-{index}")
	assert len(task.logs) <= MAX_TASK_LOGS
	assert task.logs[-1] == f"line-{MAX_TASK_LOGS + 249}"
	assert any("较早日志已省略" in line for line in task.logs)


def test_server_log_uses_bounded_append():
	task = WorkbenchTask(id="t-2", mode="collect", label="单独采集")
	for index in range(MAX_TASK_LOGS + 10):
		server._log(task, f"line-{index}")
	assert len(task.logs) <= MAX_TASK_LOGS
	assert task.logs[-1] == f"line-{MAX_TASK_LOGS + 9}"
