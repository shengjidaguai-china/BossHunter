"""One browser workflow across supported Web and CLI processes."""

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import threading

from bosshunter.browser.runtime import get_runtime_url

_thread_lock = threading.RLock()
_local = threading.local()


class BrowserBusyError(RuntimeError):
    pass


def _lock_path(key: str) -> Path:
    # Windows 的临时目录按用户隔离，保持原文件名；POSIX 共享 /tmp 下把
    # uid 编入文件名，避免其他本地用户预创建同名文件占位（见 _open_lock_file）。
    if os.name == "nt":
        return Path(tempfile.gettempdir()) / f"bosshunter-browser-{key}.lock"
    return Path(tempfile.gettempdir()) / f"bosshunter-browser-{os.getuid()}-{key}.lock"


def _open_lock_file(path: Path):
    if os.name == "nt":
        return path.open("a+b")
    # O_NOFOLLOW 拒绝预置的符号链接；属主校验拒绝他人预创建的普通文件
    # （否则对方持有 flock 即可长期拒绝服务，或以只读权限使 open 崩溃）；
    # nlink 校验拒绝预置的硬链接——它指向属主自己的文件，能绕过前两项，
    # 若放行，下面的 fchmod 会改动被链接文件的权限、flock 也会落在它上面。
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as exc:
        raise BrowserBusyError(f"浏览器锁文件异常（{path}），请删除该文件后重试") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise BrowserBusyError(f"浏览器锁文件异常（{path}），请删除该文件后重试")
        os.fchmod(fd, 0o600)
    except BaseException:
        os.close(fd)
        raise
    return os.fdopen(fd, "r+b")


@contextmanager
def browser_execution():
    if getattr(_local, "depth", 0):
        _local.depth += 1
        try:
            yield
        finally:
            _local.depth -= 1
        return
    if not _thread_lock.acquire(blocking=False):
        raise BrowserBusyError("浏览器正由其他后台任务使用，请先停止该任务")
    stream = None
    acquired = False
    try:
        key = hashlib.sha256(get_runtime_url().encode()).hexdigest()[:20]
        path = _lock_path(key)
        stream = _open_lock_file(path)
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            if path.stat().st_size == 0:
                stream.write(b"0")
                stream.flush()
                stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise BrowserBusyError("另一个 BossHunter 进程正在使用浏览器") from exc
        else:
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise BrowserBusyError("另一个 BossHunter 进程正在使用浏览器") from exc
        acquired = True
        _local.depth = 1
        yield
    finally:
        _local.depth = 0
        try:
            if stream is not None:
                try:
                    if acquired:
                        if os.name == "nt":
                            import msvcrt
                            stream.seek(0)
                            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                finally:
                    stream.close()
        finally:
            # A failing unlock/close must not leak the in-process lock:
            # that would report the browser busy for the rest of the process.
            _thread_lock.release()
