"""Record files (takes.json, flaws.json, frames.json): one atomic write, and one read-change-write that applies a
change to the file as it is on disk just now, so a run that finished meanwhile keeps its entries.
This narrows a race between runs; it is not a lock."""
import json
import os
import time
from pathlib import Path


def write_json(path: Path, data, *, tries: int = 5, wait: float = 0.3) -> None:
    """Write `data` as UTF-8 JSON (indent 2, LF, a final newline) by way of `<name>.part`, then replace the file.
    A lock on Windows is usually brief, so a failed replace is tried again; after `tries` it raises OSError."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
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
