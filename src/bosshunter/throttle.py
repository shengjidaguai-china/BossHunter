"""Throttle module - Gaussian delay + burst penalty for anti-detection."""

import getpass
import hashlib
import random
import re
import socket
import time
from collections import deque
from datetime import date, datetime
from functools import lru_cache
from itertools import pairwise
from threading import Event


class RequestThrottle:
    """Rate limiter with Gaussian-distributed delays and burst detection."""

    def __init__(self, delay_min: float = 60.0, delay_max: float = 180.0) -> None:
        self._delay_min = delay_min
        self._delay_max = delay_max
        self._last_request_time = 0.0
        self._recent_times: deque[float] = deque(maxlen=12)

    def wait(self, stop_event: Event | None = None) -> bool:
        """Block until it's safe to send the next request."""
        elapsed = time.time() - self._last_request_time
        mean = (self._delay_min + self._delay_max) / 2
        std = (self._delay_max - self._delay_min) / 4
        base_sleep = max(0, random.gauss(mean, std) - elapsed)

        # 5% chance of a longer pause — mimics human hesitation
        if random.random() < 0.05:
            base_sleep += random.uniform(2.0, 5.0)

        burst = self._burst_penalty()
        total = max(0, base_sleep + burst)
        if total > 0:
            if stop_event and stop_event.wait(total):
                return True
            if not stop_event:
                time.sleep(total)
        return bool(stop_event and stop_event.is_set())

    def mark(self) -> None:
        """Record that a request was just sent."""
        now = time.time()
        self._last_request_time = now
        self._recent_times.append(now)

    @property
    def has_marked_request(self) -> bool:
        """Return whether at least one request has been recorded."""
        return self._last_request_time > 0

    def _burst_penalty(self) -> float:
        """Extra delay when requests arrive in bursts."""
        if not self._recent_times:
            return 0.0
        now = time.time()
        recent_15s = sum(1 for ts in self._recent_times if now - ts <= 15)
        recent_45s = sum(1 for ts in self._recent_times if now - ts <= 45)
        if recent_45s >= 6:
            return random.uniform(4.0, 7.0)
        if recent_15s >= 3:
            return random.uniform(1.2, 2.8)
        return 0.0


class PageThrottle:
    """Lighter throttle for page navigation (scraping)."""

    def __init__(self, delay_min: float = 2.0, delay_max: float = 5.0) -> None:
        self._delay_min = delay_min
        self._delay_max = delay_max

    def wait(self, stop_event: Event | None = None) -> bool:
        delay = random.uniform(self._delay_min, self._delay_max)
        if stop_event:
            return stop_event.wait(delay)
        time.sleep(delay)
        return False


def validate_send_windows(windows: object) -> list[tuple[int, int, int, int]]:
    """Validate legacy YAML string windows without silently removing restrictions."""
    if not isinstance(windows, list):
        raise ValueError("throttle.send_windows 必须是 HH:MM-HH:MM 字符串列表")  # noqa: TRY004
    parsed = []
    for window in windows:
        if not isinstance(window, str):
            raise ValueError("throttle.send_windows 中的时间段必须是字符串")  # noqa: TRY004
        match = re.fullmatch(r"\s*([0-9]{2}):([0-9]{2})\s*-\s*([0-9]{2}):([0-9]{2})\s*", window)
        if not match:
            raise ValueError("发送时间窗口格式必须为 HH:MM-HH:MM")
        start_h, start_m, end_h, end_m = map(int, match.groups())
        if start_h > 23 or end_h > 23 or start_m > 59 or end_m > 59:
            raise ValueError("发送时间窗口必须使用有效的 00:00 至 23:59 时间")
        if start_h * 60 + start_m >= end_h * 60 + end_m:
            raise ValueError("发送时间窗口的结束时间必须晚于开始时间，不支持跨午夜")
        parsed.append((start_h, start_m, end_h, end_m))
    ordered = sorted(parsed)
    for previous, current in pairwise(ordered):
        if current[0] * 60 + current[1] < previous[2] * 60 + previous[3]:
            raise ValueError("发送时间窗口不能重复或重叠；相邻时间段可以共用边界")
    return ordered


class SendWindowChecker:
    """Checks if current time falls within configured send windows."""

    def __init__(self, windows: list[str]) -> None:
        """Parse windows like ["09:00-12:00", "14:00-16:00"]."""
        self._windows = validate_send_windows(windows)

    def is_active(self) -> bool:
        """Check if current local time is within any send window."""
        if not self._windows:
            return True  # No windows configured = always active
        cur_minutes = self._current_minutes()
        for start_h, start_m, end_h, end_m in self._windows:
            start_minutes = start_h * 60 + start_m
            end_minutes = end_h * 60 + end_m
            if start_minutes <= cur_minutes < end_minutes:
                return True
        return False

    def has_valid_windows(self) -> bool:
        """Return whether at least one configured window parsed successfully."""
        return bool(self._windows)

    def latest_end_time_reached(self) -> bool:
        """Return whether local time is past the latest configured window end."""
        if not self._windows:
            return False
        latest_end = max(end_h * 60 + end_m for _, _, end_h, end_m in self._windows)
        return self._current_minutes() >= latest_end

    def latest_end_datetime(self, now: datetime | None = None) -> datetime | None:
        """Return today's latest configured window end in local time."""
        if not self._windows:
            return None
        current = now or datetime.now()
        latest_end = max(end_h * 60 + end_m for _, _, end_h, end_m in self._windows)
        end_hour, end_minute = divmod(latest_end, 60)
        return current.replace(hour=end_hour, minute=end_minute, second=0, microsecond=0)

    def next_window_info(self) -> str:
        """Describe when next window opens."""
        if not self._windows:
            return "无窗口限制"
        cur_minutes = self._current_minutes()
        # Find next window start
        for start_h, start_m, end_h, end_m in sorted(self._windows):
            start_minutes = start_h * 60 + start_m
            if cur_minutes < start_minutes:
                return f"下个窗口: {start_h:02d}:{start_m:02d}"
        # All windows have passed today
        if self._windows:
            first = self._windows[0]
            return f"今日窗口已过，明日 {first[0]:02d}:{first[1]:02d} 开始"
        return ""

    @staticmethod
    def _current_minutes() -> int:
        now = datetime.now()
        return now.hour * 60 + now.minute

    @staticmethod
    def _parse_time(s: str) -> tuple[int, int]:
        """Parse 'HH:MM' to (hour, minute)."""
        parts = s.strip().split(":")
        if len(parts) == 2:
            try:
                hour, minute = int(parts[0]), int(parts[1])
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    return hour, minute
            except ValueError:
                pass
        return -1, -1


class ProgressiveBackoff:
    """Progressive error-based backoff for send failures."""

    def __init__(self) -> None:
        self._consecutive_errors = 0

    def record_error(self) -> float:
        """Record an error and return recommended pause duration in seconds."""
        self._consecutive_errors += 1
        if self._consecutive_errors >= 3:
            return 1800.0  # 30 minutes
        elif self._consecutive_errors == 2:
            return 120.0
        else:
            return 60.0

    def record_success(self) -> None:
        """Reset error counter on success."""
        self._consecutive_errors = 0

    @property
    def should_pause_long(self) -> bool:
        """Whether we've hit too many errors and should stop."""
        return self._consecutive_errors >= 3


@lru_cache(maxsize=1)
def _day_off_salt() -> str:
    """Per-machine salt so different installations rest on different days."""
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - a missing passwd entry must not block sending
        user = ""
    return f"{socket.gethostname()}|{user}"


def _daily_day_off_uniform(day: date) -> float:
    """Stable pseudo-random draw in [0, 1) for one local calendar day."""
    digest = hashlib.sha256(
        f"bosshunter-day-off-v1|{day.isoformat()}|{_day_off_salt()}".encode()
    ).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def should_take_day_off(probability: float = 0.05) -> bool:
    """Random chance to skip a day entirely (anti-pattern detection).

    The draw is keyed by the local date (the same day boundary the send
    windows use), so every run and platform agrees on whether today is a
    rest day. Re-rolling per invocation would let a retry -- or collecting
    on another platform -- silently cancel the rest day, and would make
    the effective rest probability depend on how often the tool is run.
    Across days the draw is uniform, so the long-run share of rest days
    still matches ``probability``.
    """
    return _daily_day_off_uniform(datetime.now().date()) < probability
