"""Exclusive file locks held by the operating system.

The lock belongs to the open file, not to the file's existence. If the holder crashes, is killed
or the machine restarts, the system releases it, so no lock needs removing by hand and no age
limit is needed to guess whether a holder is still alive. The file itself stays on disk.
"""

from __future__ import annotations

import os
from pathlib import Path

if os.name == "nt":
    import msvcrt

    _LOCK_OFFSET = 1 << 30  # past the content, so the holder's details stay readable

    def _try_lock(fd: int) -> bool:
        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except PermissionError:
            return False
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
        return True

    def _unlock(fd: int) -> None:
        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class FileLock:
    """A held lock. Use ``FileLock.try_acquire``; it returns None if another holder has it."""

    def __init__(self, path: Path, fd: int):
        self.path = path
        self._fd: int | None = fd

    @classmethod
    def try_acquire(cls, path: Path, info: str = "") -> FileLock | None:
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            if not _try_lock(fd):
                os.close(fd)
                return None
        except BaseException:
            os.close(fd)
            raise
        lock = cls(Path(path), fd)
        try:
            os.ftruncate(fd, 0)
            os.write(fd, info.encode())  # for people reading the file; never used as evidence
        except BaseException:
            lock.release()
            raise
        return lock

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            _unlock(fd)
        finally:
            os.close(fd)
