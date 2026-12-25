"""Locks that hold between processes too: the admin commands work on the same data folder as the
running server.

A FileLock is a thread lock and an flock() on an empty file under data/locks/.
The system drops an flock when its process ends, however it ends, so a crash leaves nothing locked
(the file staying behind means nothing). git's processes don't inherit it.

The order in which locks may nest (a holder of one may take the ones after it, never one before):
publish, working copy, users file, mirror. Nobody holds two working copies.
"""

import errno
import logging
import os
import threading
import time

try:
    import fcntl
except ImportError:  # no flock here (Windows): threads only
    fcntl = None

log = logging.getLogger("docs-editor")

POLL = 0.05  # seconds between tries while waiting with a time limit
_UNSUPPORTED = {errno.ENOLCK, errno.ENOSYS, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EINVAL}
_warned = False


class FileLock:
    def __init__(self, path: str | None, reentrant: bool = False):
        """`path`: the lock file, in a folder that exists. None: between this process's threads only.
        `reentrant`: the thread that has it may take it again."""
        self.path = path
        self._threads = threading.RLock() if reentrant else threading.Lock()
        self._depth = 0  # how often the thread that has it took it
        self._fd = None
        self.version = object()  # another one after every change to what the lock guards, for caches
        self.git_version = object()  # the same, but not for files that are only written, moved or deleted

    def changed(self, files_only: bool = False) -> None:
        """What the lock guards was changed (or may have been): call it after the change and before
        telling anyone. A cache takes `version` before it looks, and holds while that is the one.
        `files_only`: a working copy's branch and commits are as they were (`git_version` stays)."""
        self.version = object()
        if not files_only:
            self.git_version = object()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        end = time.monotonic() + timeout if blocking and timeout >= 0 else None
        if not self._threads.acquire(blocking, timeout if blocking else -1):
            return False
        try:
            got = self._depth > 0 or self._lock_file(blocking, end)
        except BaseException:
            self._threads.release()
            raise
        if got:
            self._depth += 1
        else:
            self._threads.release()
        return got

    def release(self) -> None:
        if self._depth == 1 and self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)  # which unlocks it
        self._depth -= 1
        self._threads.release()

    def fileno(self) -> int | None:
        """The open lock file while it is held (None without file locks): a process that is given it
        holds the lock too, until all of them have closed it."""
        return self._fd

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()

    def _lock_file(self, blocking: bool, end: float | None) -> bool:
        if self.path is None or fcntl is None:
            return True
        while True:
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
            try:
                got = self._flock(fd, blocking, end)
                if got and not self._current(fd):
                    os.close(fd)  # deleted (delete_file) while this one waited: the lock is a new file now
                    continue
            except BaseException:
                os.close(fd)
                raise
            if got:
                self._fd = fd
            else:
                os.close(fd)
            return got

    @staticmethod
    def _flock(fd: int, blocking: bool, end: float | None) -> bool:
        global _warned
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking and end is None else fcntl.LOCK_NB))
                return True
            except BlockingIOError:
                if not blocking or time.monotonic() >= end:
                    return False
                time.sleep(min(POLL, max(0.0, end - time.monotonic())))
            except OSError as e:
                if e.errno not in _UNSUPPORTED:
                    raise
                if not _warned:  # some network file systems: as before there were lock files
                    _warned = True
                    log.warning("the data folder's file system has no file locks: don't run admin commands while the server runs")
                return True

    def _current(self, fd: int) -> bool:
        try:
            now, mine = os.stat(self.path), os.fstat(fd)
        except FileNotFoundError:
            return False
        return (now.st_dev, now.st_ino) == (mine.st_dev, mine.st_ino)

    def delete_file(self) -> None:
        """Remove the lock's file: only while holding the lock, and as the last thing done under it,
        since whoever comes next makes a new file and doesn't wait any more."""
        if self.path is not None:
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass


_locks: dict = {}
_guard = threading.Lock()


def lock_at(path: str, reentrant: bool = False) -> FileLock:
    """This process's one FileLock for a path."""
    with _guard:
        return _locks.setdefault(path, FileLock(path, reentrant))
