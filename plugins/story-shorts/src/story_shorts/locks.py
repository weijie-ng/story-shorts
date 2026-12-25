"""One cross-process lock for every read-change-write of a film file, so agents may run in parallel.

`file_lock(path)` holds an exclusive lock named after a record file (takes.json, flaws.json, a Sxx.md, ...), kept
under `.story-shorts/locks/` and never beside the content. It is reentrant for the thread that holds it, so a writer
may call another writer of the same file. The operating system drops the lock when the process dies, so a killed
command leaves none behind.

Rules for callers:
- Hold a record file's lock only around the read, the change and the write. Never across a paid call, ffmpeg or
  Blender. A lock that stands for a job itself is the exception: it is held across the paid call and taken with no wait
  (take_gate.paying, claims.working).
- When two locks are needed, take `.story-shorts/spend.lock` first, then the record locks."""
import contextlib
import errno
import hashlib
import os
import sys
import threading
import time
from pathlib import Path

from story_shorts.project import CONFIG_NAME, ProjectError

TIMEOUT_S = 60
LOCK_DIR = Path(".story-shorts") / "locks"

_held = threading.local()  # {lock file: [open fd, depth]} of the locks this thread holds


def _acquire(fd: int, timeout: float, label: str) -> None:
    if sys.platform == "win32":
        import msvcrt

        deadline = time.monotonic() + timeout
        mode = msvcrt.LK_LOCK if timeout > 0 else msvcrt.LK_NBLCK  # a timeout of 0 tries once
        while True:  # LK_LOCK gives up after ~10 s with EDEADLOCK; keep waiting up to the deadline
            try:
                msvcrt.locking(fd, mode, 1)
                return
            except OSError as e:
                if timeout > 0 and e.errno != errno.EDEADLOCK:
                    raise
                if time.monotonic() >= deadline:
                    raise ProjectError(
                        f"could not lock {label} for 60 s; is another story-shorts command stuck?"
                    ) from None
    else:
        import fcntl

        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EACCES):
                    raise
                if time.monotonic() >= deadline:
                    raise ProjectError(
                        f"could not lock {label} for 60 s; is another story-shorts command stuck?"
                    ) from None
                time.sleep(0.02)


def _release(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def hold(lock_file: Path, *, timeout: float = TIMEOUT_S, label: str | None = None):
    """Exclusive lock on the sidecar file `lock_file` (created when missing), reentrant per thread."""
    lock_file = Path(lock_file)
    key = str(lock_file.resolve())
    mine = getattr(_held, "locks", None)
    if mine is None:
        mine = _held.locks = {}
    if key in mine:
        mine[key][1] += 1
        try:
            yield
        finally:
            mine[key][1] -= 1
        return
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_file, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o666)
    try:
        _acquire(fd, timeout, label or lock_file.name)
        mine[key] = [fd, 1]
        try:
            yield
        finally:
            del mine[key]
            _release(fd)
    finally:
        os.close(fd)


def _film_root(path: Path) -> Path | None:
    for d in path.parents:
        if (d / CONFIG_NAME).is_file():
            return d
    return None


def lock_file_for(path: Path) -> Path:
    """Where the lock of the record `path` lives: `.story-shorts/locks/<name>-<hash>.lock` in its film, or
    `<name>.lock` beside it when it is in no film."""
    path = Path(path).resolve()
    root = _film_root(path)
    if root is None:
        return path.with_name(path.name + ".lock")
    rel = path.relative_to(root).as_posix()
    digest = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]
    return root / LOCK_DIR / f"{path.stem[:40]}-{digest}.lock"


def file_lock(path: Path, *, timeout: float | None = None):
    """The lock of the record file `path`: held across a read, the change and the write."""
    path = Path(path)
    return hold(lock_file_for(path), timeout=TIMEOUT_S if timeout is None else timeout, label=path.name)
