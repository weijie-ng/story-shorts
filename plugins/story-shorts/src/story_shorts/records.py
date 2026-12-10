"""Record files (takes.json, flaws.json, frames.json): one atomic write, and one read-change-write that applies a
change to the file as it is on disk just now, so a run that finished meanwhile keeps its entries.
Both hold the file's lock (see locks), so parallel runs never lose each other's entries."""
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from story_shorts import locks


@contextmanager
def locked(path: Path):
    """Hold the lock of the record `path` (a JSON or a text file) across a read, a change and a write.
    Reentrant: a writer called inside it takes no second lock."""
    with locks.file_lock(path):
        yield


def write_json(path: Path, data, *, tries: int = 5, wait: float = 0.3) -> None:
    """Write `data` as UTF-8 JSON (indent 2, LF, a final newline) by way of `<name>.part`, then replace the file.
    A lock on Windows is usually brief, so a failed replace is tried again; after `tries` it raises OSError."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with locked(path):
        _write(path, data, tries, wait)


def _write(path: Path, data, tries: int, wait: float) -> None:
    part = path.with_name(path.name + ".part")
    part.write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    for n in range(1, tries + 1):
        try:
            os.replace(part, path)
            return
        except OSError:
            if n == tries:
                raise
            time.sleep(wait * n)


def update_json(path: Path, change, *, default, kind=None):
    """Read the file (`default` when it is missing or not valid JSON), call `change(data)` and write what it
    returns, or `data` itself when it returns None. `kind` (dict or list) must match the file's content, else
    `default` is used. Returns what was written. Raises OSError when the write fails."""
    path = Path(path)
    with locked(path):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if kind is not None and not isinstance(data, kind):
                raise ValueError
        except (OSError, ValueError):
            data = default
        result = change(data)
        result = data if result is None else result
        write_json(path, result)
    return result
