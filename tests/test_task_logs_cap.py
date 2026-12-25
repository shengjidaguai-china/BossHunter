"""Bounds on workbench task logs and retained terminal tasks."""

from __future__ import annotations

import unittest

from bosshunter.web.tasks import (
    MAX_RETAINED_TERMINAL_TASKS,
    MAX_TASK_LOGS,
    WorkbenchTask,
    WorkbenchTaskRunner,
)


class TaskLogCapTests(unittest.TestCase):
    def test_append_log_keeps_only_most_recent_lines(self):
        task = WorkbenchTask(id="t1", mode="score", label="单独 AI 评分")
        for i in range(MAX_TASK_LOGS + 250):
            task.append_log(f"line {i}")
        self.assertEqual(len(task.logs), MAX_TASK_LOGS)
        self.assertEqual(task.logs[0], "line 250")
        self.assertEqual(task.logs[-1], f"line {MAX_TASK_LOGS + 249}")

    def test_snapshot_caps_logs_even_for_direct_appends(self):
        task = WorkbenchTask(id="t1", mode="score", label="单独 AI 评分")
        task.logs.extend(f"line {i}" for i in range(MAX_TASK_LOGS + 10))
        snapshot = task.snapshot()
        self.assertEqual(len(snapshot["logs"]), MAX_TASK_LOGS)
        self.assertEqual(snapshot["logs"][-1], f"line {MAX_TASK_LOGS + 9}")


class TerminalTaskRetentionTests(unittest.TestCase):
    def test_only_most_recent_terminal_tasks_are_retained(self):
        runner = WorkbenchTaskRunner({"score": lambda task, config: None})
        total = MAX_RETAINED_TERMINAL_TASKS + 5
        for _ in range(total):
            runner.start("score", {})
            runner.wait(timeout=5)

        status = runner.status()
        self.assertIsNone(status["active"])
        self.assertEqual(len(status["tasks"]), MAX_RETAINED_TERMINAL_TASKS)
        self.assertEqual(status["last_task"]["id"], status["tasks"][-1]["id"])
        self.assertTrue(
            all(task["status"] == "completed" for task in status["tasks"])
        )

    def test_active_task_is_never_pruned(self):
        runner = WorkbenchTaskRunner()
        for i in range(MAX_RETAINED_TERMINAL_TASKS + 3):
            done = WorkbenchTask(
                id=f"done-{i}", mode="score", label="单独 AI 评分", status="completed"
            )
            runner._tasks[done.id] = done
        active = WorkbenchTask(id="active", mode="score", label="单独 AI 评分")
        runner._tasks[active.id] = active

        with runner._lock:
            runner._prune_terminal_tasks_locked()

        status = runner.status()
        self.assertEqual(status["active"]["id"], "active")
        self.assertEqual(
            len(status["tasks"]), MAX_RETAINED_TERMINAL_TASKS + 1
        )


if __name__ == "__main__":
    unittest.main()
