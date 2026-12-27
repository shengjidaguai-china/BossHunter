"""A worker raising BaseException must not strand the task as active."""

from __future__ import annotations

import unittest

from bosshunter.web.tasks import WorkbenchTaskRunner


class TaskBaseExceptionTests(unittest.TestCase):
    def test_system_exit_marks_task_failed_and_allows_next_start(self):
        def exit_executor(task, config):
            raise SystemExit(3)

        runner = WorkbenchTaskRunner(
            {"score": exit_executor, "greet": lambda task, config: None}
        )
        runner.start("score", {})
        runner.wait(timeout=5)

        status = runner.status()
        self.assertIsNone(status["active"])
        self.assertEqual(status["last_task"]["status"], "failed")
        self.assertIn("3", status["last_task"]["error"])

        # The dead worker must not block every later task until restart.
        runner.start("greet", {})
        runner.wait(timeout=5)
        self.assertEqual(runner.status()["last_task"]["status"], "completed")

    def test_keyboard_interrupt_marks_task_failed(self):
        def interrupt_executor(task, config):
            raise KeyboardInterrupt

        runner = WorkbenchTaskRunner({"score": interrupt_executor})
        runner.start("score", {})
        runner.wait(timeout=5)

        status = runner.status()
        self.assertIsNone(status["active"])
        self.assertEqual(status["last_task"]["status"], "failed")
        self.assertTrue(status["last_task"]["error"])

    def test_base_exception_after_stop_request_marks_task_stopped(self):
        def stopping_executor(task, config):
            task.stop_requested.set()
            raise SystemExit(0)

        runner = WorkbenchTaskRunner({"score": stopping_executor})
        runner.start("score", {})
        runner.wait(timeout=5)

        status = runner.status()
        self.assertIsNone(status["active"])
        self.assertEqual(status["last_task"]["status"], "stopped")
        self.assertIsNone(status["last_task"]["error"])


if __name__ == "__main__":
    unittest.main()
