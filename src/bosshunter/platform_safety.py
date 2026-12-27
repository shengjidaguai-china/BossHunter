"""Shared page-access budgets and persistent safety locks for platform workflows."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Callable

from bosshunter.db import (
    add_platform_access,
    count_platform_access_today,
    get_active_platform_safety_lock,
    set_platform_safety_lock,
)

class PlatformSafetyStop(RuntimeError):
    """Raised before another platform page is opened when a safety guard stops work."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class PlatformAccessGuard:
    conn: sqlite3.Connection
    config: dict
    stage: str
    platform: str = "boss"

    def ensure_unlocked(self) -> None:
        lock = get_active_platform_safety_lock(self.conn)
        if lock:
            raise PlatformSafetyStop("persistent_risk_lock")

    def check_available(self, action: str, *, daily_limit: int | None = None) -> None:
        """Check original access limits without consuming a page attempt."""
        self.ensure_unlocked()
        safety_cfg = self.config.get("safety", {})
        global_limit = _positive_int(safety_cfg.get("daily_platform_page_limit", 1100), 1100)
        if count_platform_access_today(self.conn, platform=self.platform) >= global_limit:
            raise PlatformSafetyStop("daily_platform_page_limit")
        if daily_limit is not None:
            stage_count = count_platform_access_today(
                self.conn,
                platform=self.platform,
                stage=self.stage,
                action=action,
            )
            if stage_count >= max(int(daily_limit), 1):
                raise PlatformSafetyStop(f"daily_{action}_limit")

    def reserve(self, action: str, *, daily_limit: int | None = None) -> None:
        """Reserve one page-open attempt before navigation.

        The count check and the insert must be atomic across connections:
        collection, sender and monitor each hold their own connection, so
        without a write transaction two workflows can both pass the check
        at limit-1 and overshoot the daily hard cap. BEGIN IMMEDIATE takes
        the SQLite write lock up front; a concurrent reserve waits, then
        re-reads the committed count. add_platform_access commits, which
        also ends this transaction. When the caller already holds a
        transaction its write lock already serializes other connections.
        """
        began = not self.conn.in_transaction
        if began:
            self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.check_available(action, daily_limit=daily_limit)
            add_platform_access(self.conn, self.stage, action, platform=self.platform)
        except BaseException:
            if began and self.conn.in_transaction:
                self.conn.rollback()
            raise

    def lock(self, reason: str, *, minutes: int | None = None) -> None:
        safety_cfg = self.config.get("safety", {})
        lock_minutes = (
            _positive_int(minutes, 1)
            if minutes is not None
            else _positive_int(safety_cfg.get("risk_lock_minutes", 10), 10)
        )
        set_platform_safety_lock(self.conn, reason, minutes=lock_minutes)


@dataclass
class TransientPlatformAccessGuard:
    """Open a short-lived DB connection for workflows without a cycle-long connection."""

    config: dict
    stage: str
    db_factory: Callable[[], sqlite3.Connection]
    platform: str = "boss"

    def ensure_unlocked(self) -> None:
        conn = self.db_factory()
        try:
            PlatformAccessGuard(conn, self.config, self.stage, self.platform).ensure_unlocked()
        finally:
            conn.close()

    def reserve(self, action: str, *, daily_limit: int | None = None) -> None:
        conn = self.db_factory()
        try:
            PlatformAccessGuard(conn, self.config, self.stage, self.platform).reserve(
                action,
                daily_limit=daily_limit,
            )
        finally:
            conn.close()


def _positive_int(value: object, default: int) -> int:
    try:
        return max(int(value), 1)
    except (TypeError, ValueError):
        return default
