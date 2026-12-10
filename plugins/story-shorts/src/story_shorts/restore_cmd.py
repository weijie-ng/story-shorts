"""`story-shorts restore <file>`: put back an earlier version of a file a re-run replaced (see versions). Free."""
from pathlib import Path

from story_shorts import approvals, folders, paid_results, shotfile, versions
from story_shorts.narrate import VO_DIR
from story_shorts.project import ProjectError, find_root


def restore_file(root: Path, name: str, stamp: "str | None" = None) -> str:
    """Swap the newest earlier version of `name` (or the one with `stamp`) back; the file it replaces goes to _old/."""
    root = Path(root)
    path = Path(name)
    path = (path if path.is_absolute() else Path.cwd() / path).resolve()
    try:
        rel = path.relative_to(root.resolve()).as_posix()
    except ValueError:
        raise ProjectError(f"{name} is not inside the film at {root}") from None
    if "_old" in path.parts:
        raise ProjectError(f"{rel} is an earlier version: name the file it replaced, the one outside _old/")
    kept = Path(root).resolve() / folders.GENERATIONS
    if path.parent.parent == kept and path.parent.name in (paid_results.RAW, shotfile.GROUPS_DIR):
        raise ProjectError(f"{rel} is a paid video kept as paid for, not an earlier version: story-shorts status "
                           "lists it and says what to do with it")
    if rel.startswith(f"{VO_DIR}/") and path.suffix == ".wav" and "audition" not in path.parts:
        raise ProjectError(f"{rel} is a narration take, and takes.json records its words: use "
                           f"story-shorts narrate --restore {path.stem}")
    try:
        back, aside = versions.restore(path, stamp)
    except LookupError as e:
        raise ProjectError(str(e)) from None
    except OSError as e:
        raise ProjectError(f"could not put the earlier version back ({e}); nothing was changed") from None
    note = f"; the version it replaced is at {aside.relative_to(root.resolve()).as_posix()}" if aside else ""
    return f"{rel}: put back {back.name}{note}" + _approval_line(root, path, rel)


def _approval_line(root: Path, path: Path, rel: str) -> str:
    """What the approval of the restored file now says, on the next line; nothing for a file that is not approvable.
    A version that is not the approved one is traced to the earlier version with the approved hash, if one is kept."""
    fs = approvals.file_state(root, rel)
    if fs is None:
        return ""
    line = "\n" + approvals.describe(fs)
    if fs.state in ("changed", "rerender") and fs.approved_hash:
        try:
            same = [s for s, f in versions.earlier(path) if approvals._sha256(f) == fs.approved_hash]
        except OSError:
            same = []
        if same:
            line += f". The approved version is in _old/: story-shorts restore {rel} --take {same[-1]}"
    return line


def register(sub) -> None:
    p = sub.add_parser("restore", help="Put back an earlier version of a file a re-run moved to _old/ (free).")
    p.add_argument("file", help="the file as it is now, e.g. S01_start.png in the frames folder")
    p.add_argument("--take", metavar="STAMP",
                   help="which earlier version, by the stamp in its _old file name (default: the newest)")


def run(args) -> int:
    print(restore_file(find_root(), args.file, args.take))
    return 0
