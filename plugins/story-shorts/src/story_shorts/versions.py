"""Keep the old version: a paid result that is replaced moves to _old/<name>-<YYYYMMDD-HHMMSS><suffix> beside it, so a
re-run never destroys the earlier one. Shared by the image jobs, narrate, the audition takes and the review reports.
`story-shorts restore` (and `narrate --restore`, which also fixes takes.json) puts an earlier version back, free."""
import os
import re
import time
from pathlib import Path


class NotReturned(OSError):
    """`place` could not put the new file down, nor give the old one back its place; `aside` is where it is."""

    def __init__(self, aside: Path, cause: OSError):
        super().__init__(str(cause))
        self.aside = aside


def stamped(path: Path) -> Path:
    """`<name>-<YYYYMMDD-HHMMSS><suffix>` in the same folder, with -2, -3 ... added until the name is free."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name, n = f"{path.stem}-{stamp}{path.suffix}", 1
    while (path.parent / name).exists():
        n += 1
        name = f"{path.stem}-{stamp}-{n}{path.suffix}"
    return path.parent / name


def old_name(out: Path) -> Path:
    """_old/<name>-<YYYYMMDD-HHMMSS><suffix> beside `out`, with -2, -3 ... added until the name is free."""
    return stamped(out.parent / "_old" / out.name)


def move_aside(out: Path) -> Path:
    """Move `out` to its _old/ name and return that path."""
    moved = old_name(out)
    moved.parent.mkdir(parents=True, exist_ok=True)
    os.replace(out, moved)
    return moved


def place(part: Path, out: Path) -> "Path | None":
    """Put the finished file `part` at `out`. A file already there moves to _old/ first and comes back if the swap
    fails (the OSError is raised). Returns where the old file went, or None when there was none."""
    if not out.exists():
        os.replace(part, out)
        return None
    aside = move_aside(out)
    try:
        os.replace(part, out)
    except OSError as e:
        try:
            os.replace(aside, out)
        except OSError:
            raise NotReturned(aside, e) from None
        raise
    return aside


def earlier(out: Path) -> list:
    """Every earlier version of `out` in its _old/ folder, oldest first, as (stamp, path)."""
    pat = re.compile(rf"^{re.escape(out.stem)}-(\d{{8}}-\d{{6}})(?:-(\d+))?{re.escape(out.suffix)}$")
    found = []
    for f in (out.parent / "_old").glob("*"):
        m = pat.match(f.name) if f.is_file() else None
        if m:
            found.append(((m.group(1), int(m.group(2) or 1)), m.group(1) + (f"-{m.group(2)}" if m.group(2) else ""), f))
    return [(stamp, f) for _, stamp, f in sorted(found, key=lambda x: x[0])]


def restore(out: Path, stamp: "str | None" = None) -> "tuple[Path, Path | None]":
    """Put an earlier version of `out` back (the newest, or the one with `stamp`). The file it replaces goes to
    _old/ too, so restoring twice swaps back and nothing is lost. Returns (the version put back, where `out` went).
    Raises LookupError, with a message, when there is no such version."""
    options = earlier(out)
    if not options:
        raise LookupError(f"no earlier version of {out.name} in {out.parent / '_old'}")
    if stamp is None:
        chosen = options[-1]
    else:
        chosen = next((o for o in options if o[0] == stamp), None)
        if chosen is None:
            raise LookupError(f"no earlier version of {out.name} with stamp {stamp}. Earlier versions: "
                              + ", ".join(s for s, _ in options))
    aside = place(chosen[1], out)
    return chosen[1], aside
