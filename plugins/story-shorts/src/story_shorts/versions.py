"""Where a replaced file goes: _old/<name>-<YYYYMMDD-HHMMSS><suffix> beside it. Shared by the image jobs and narrate."""
import os
import time
from pathlib import Path


def old_name(out: Path) -> Path:
    """_old/<name>-<YYYYMMDD-HHMMSS><suffix> beside `out`, with -2, -3 ... added until the name is free."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    old = out.parent / "_old"
    name, n = f"{out.stem}-{stamp}{out.suffix}", 1
    while (old / name).exists():
        n += 1
        name = f"{out.stem}-{stamp}-{n}{out.suffix}"
    return old / name


def move_aside(out: Path) -> Path:
    """Move `out` to its _old/ name and return that path."""
    moved = old_name(out)
    moved.parent.mkdir(parents=True, exist_ok=True)
    os.replace(out, moved)
    return moved
