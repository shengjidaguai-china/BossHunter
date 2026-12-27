"""Workbench background task runner."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from threading import Event, Lock, Thread, Timer
from typing import Any, Callable
from uuid import uuid4

from bosshunter.throttle import SendWindowChecker
from bosshunter.browser.ownership import browser_execution
from contextlib import nullcontext


MODE_LABELS = {
    "full": "运行全流程",
    "collect": "单独采集",
    "score": "单独 AI 评分",
    "rescore": "重新评分",
    "greet": "生成招呼语",
    "monitor": "单独监测",
    "deliver": "确认投递",
    "recontact": "未回复再次投递",
}

TERMINAL_STATUSES = {"completed", "failed", "stopped"}
ACTIVE_STATUSES = {"running", "stopping"}
DEADLINE_MODES = {"full", "monitor", "deliver", "recontact"}

# Bounds so a long-lived workbench process cannot grow without limit: each
# task keeps only its most recent log lines, and only the most recent
# terminal tasks are retained for status polling. The frontend reads the
# active/last task (and the tail of its logs), never the full history.
MAX_TASK_LOGS = 500
MAX_RETAINED_TERMINAL_TASKS = 20


class TaskAlreadyRunningError(RuntimeError):
    """Raised when a mutually exclusive workbench task is already active."""


@dataclass
class WorkbenchTask:
    id: str
    mode: str
    label: str
    status: str = "running"
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    deadline_at: str | None = None
    stop_reason: str | None = None
    stop_requested: Event = field(default_factory=Event, repr=False)
    metrics: dict[str, int] = field(default_factory=dict)
    progress: dict[str, Any] = field(default_factory=dict)
    context: dict[str, Any] = field(default_factory=dict, repr=False)

    def append_log(self, message: str) -> None:
        self.logs.append(message)
        if len(self.logs) > MAX_TASK_LOGS:
            del self.logs[: len(self.logs) - MAX_TASK_LOGS]

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "mode": self.mode,
            "label": self.label,
            "status": self.status,
            # Slice defensively: some callers still append to logs directly.
            "logs": list(self.logs[-MAX_TASK_LOGS:]),
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "deadline_at": self.deadline_at,
            "stop_reason": self.stop_reason,
            "stop_requested": self.stop_requested.is_set(),
            "metrics": dict(self.metrics),
            "progress": dict(self.progress),
        }


Executor = Callable[[WorkbenchTask, dict], None]


def wait_for_initial_monitor_cooldown(
    task: WorkbenchTask,
    config: dict,
    log: Callable[[WorkbenchTask, str], None],
) -> bool:
    """Wait for the full-flow monitor cooldown; return true when cancellation wins."""
    raw_cooldown = config.get("monitor", {}).get("initial_cooldown_minutes", 10)
    try:
        cooldown_sec = max(float(raw_cooldown), 0) * 60
    except (TypeError, ValueError):
        cooldown_sec = 10 * 60
    if cooldown_sec <= 0:
        return False
    log(task, f"发送结束，首次监测将在 {cooldown_sec / 60:g} 分钟冷却后开始")
    if task.stop_requested.wait(cooldown_sec):
        log(task, "首次监测冷却已取消")
        return True
    return False


class WorkbenchTaskRunner:
    def __init__(self, executors: dict[str, Executor] | None = None):
        self._executors = executors or {}
        self._tasks: dict[str, WorkbenchTask] = {}
        self._threads: dict[str, Thread] = {}
        self._deadline_timers: dict[str, Timer] = {}
        self._lock = Lock()

    def start(
        self,
        mode: str,
        config: dict,
        *,
        before_start: Callable[[], None] | None = None,
    ) -> dict:
        if mode not in MODE_LABELS:
            raise ValueError(f"Unsupported workbench mode: {mode}")

        with self._lock:
            active = self._active_task_locked()
            if active:
                raise TaskAlreadyRunningError(
                    f"当前已有后台任务「{active.label}」正在运行或停止中，请等待其完全结束"
                )

            task = WorkbenchTask(id=str(uuid4()), mode=mode, label=MODE_LABELS[mode])
            deadline = _deadline_from_config(mode, config)
            if deadline:
                task.deadline_at = deadline.isoformat(timespec="seconds")
            if deadline and deadline <= datetime.now():
                task.stop_requested.set()
                task.status = "stopped"
                task.stop_reason = "今日发送时间窗口已截止，后台未启动"
                task.append_log(task.stop_reason)
                task.updated_at = datetime.now().isoformat(timespec="seconds")
                self._tasks[task.id] = task
                self._prune_terminal_tasks_locked()
                return task.snapshot()

            # Persist start settings under the same lock as admission. A failed
            # callback must leave no registered task or worker behind.
            if before_start is not None:
                before_start()
            self._tasks[task.id] = task
            thread = Thread(target=self._run, args=(task, config), daemon=True)
            self._threads[task.id] = thread
            if deadline:
                delay_seconds = max((deadline - datetime.now()).total_seconds(), 0)
                timer = Timer(delay_seconds, self._stop_at_deadline, args=(task.id,))
                timer.daemon = True
                self._deadline_timers[task.id] = timer
                timer.start()
            thread.start()
            return task.snapshot()

    def status(self) -> dict:
        with self._lock:
            tasks = [task.snapshot() for task in self._tasks.values()]
            active = next(
                (snap for snap in tasks if snap["status"] in ACTIVE_STATUSES),
                None,
            )
            return {
                "active": active,
                "last_task": tasks[-1] if tasks else None,
                "tasks": tasks,
            }

    def stop(self, task_id: str, reason: str = "用户已请求停止") -> dict:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                raise KeyError(task_id)
            if task.status in TERMINAL_STATUSES:
                return task.snapshot()
            persist_stop = task.context.get("persist_stop")
            if not callable(persist_stop) or task.context.get("_persist_stop_claimed"):
                persist_stop = None
            else:
                # Claim once: a repeated stop (user + deadline timer) must
                # not run the persistence callback twice.
                task.context["_persist_stop_claimed"] = True
            task.stop_requested.set()
            task.status = "stopping"
            task.stop_reason = reason
            if reason and (not task.logs or task.logs[-1] != reason):
                task.append_log(reason)
            task.updated_at = datetime.now().isoformat(timespec="seconds")
            confirmation_event = task.context.get("confirmation_event")
            if isinstance(confirmation_event, Event):
                confirmation_event.set()
            monitor_wakeup_event = task.context.get("monitor_wakeup_event")
            if isinstance(monitor_wakeup_event, Event):
                monitor_wakeup_event.set()
            snapshot = task.snapshot()
        if persist_stop is None:
            return snapshot
        # Persist outside the registry lock: this callback writes to SQLite,
        # and a locked database must not freeze status()/start()/stop() for
        # every other request while it waits. The in-memory stop above has
        # already woken waiters; a persistence failure is logged, not fatal.
        try:
            persist_stop()
        except Exception as exc:
            with self._lock:
                task.append_log(f"停止状态持久化失败：{exc}")
                task.updated_at = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            return task.snapshot()

    def wait(self, timeout: float | None = None) -> None:
        threads = list(self._threads.values())
        for thread in threads:
            thread.join(timeout=timeout)

    def _run(self, task: WorkbenchTask, config: dict) -> None:
        try:
            executor = self._executors.get(task.mode)
            if executor:
                with browser_execution() if task.mode in {"full", "collect", "monitor", "deliver"} else nullcontext():
                    executor(task, config)
            with self._lock:
                if task.stop_requested.is_set():
                    task.status = "stopped"
                else:
                    task.status = "completed"
                task.updated_at = datetime.now().isoformat(timespec="seconds")
        except Exception as exc:
            with self._lock:
                if task.stop_requested.is_set():
                    task.status = "stopped"
                    task.error = None
                else:
                    task.status = "failed"
                    task.error = str(exc)
                task.updated_at = datetime.now().isoformat(timespec="seconds")
        finally:
            with self._lock:
                timer = self._deadline_timers.pop(task.id, None)
                self._prune_terminal_tasks_locked()
            if timer:
                timer.cancel()

    def _stop_at_deadline(self, task_id: str) -> None:
        try:
            self.stop(task_id, "已到发送时间窗口截止时间，后台自动停止")
        except KeyError:
            return

    def _prune_terminal_tasks_locked(self) -> None:
        """Drop all but the most recent terminal tasks. Caller holds _lock."""
        terminal_ids = [
            task_id
            for task_id, task in self._tasks.items()
            if task.status in TERMINAL_STATUSES
        ]
        excess = len(terminal_ids) - MAX_RETAINED_TERMINAL_TASKS
        if excess <= 0:
            return
        for task_id in terminal_ids[:excess]:
            del self._tasks[task_id]
            self._threads.pop(task_id, None)
            timer = self._deadline_timers.pop(task_id, None)
            if timer:
                timer.cancel()

    def _active_task_locked(self) -> WorkbenchTask | None:
        for task in self._tasks.values():
            if task.status in ACTIVE_STATUSES:
                return task
        return None


def _deadline_from_config(mode: str, config: dict) -> datetime | None:
    """Resolve the automatic stop deadline for long-running/send tasks."""
    if mode not in DEADLINE_MODES:
        return None
    throttle = config.get("throttle", {}) if isinstance(config, dict) else {}
    windows = throttle.get("send_windows", ["09:00-16:00"])
    return SendWindowChecker(windows).latest_end_datetime()
