"""Workers for tests/test_locks.py. They live in a module of their own so a spawned process can import them."""
import time
from pathlib import Path

from story_shorts import locks, records, shotfile


def bump(path: str, n: int) -> None:
    for _ in range(n):
        records.update_json(Path(path), lambda d: d.__setitem__("n", d.get("n", 0) + 1), default={}, kind=dict)


def add_takes(root: str, sid: str, first: int, n: int) -> None:
    for i in range(first, first + n):
        shotfile.append_take(Path(root), sid, f"T{i:03d}", "360p", f"row {i}")


def hold(path: str, ready: str) -> None:
    with locks.file_lock(Path(path)):
        Path(ready).write_text("held")
        time.sleep(60)
