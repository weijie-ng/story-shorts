"""`story-shorts migrate`: move a film made with story-shorts 0.2 to the 0.3 folder names.

0.3 gave every numbered folder its own number and called the Locations stage `locations` in both places it has
files. This module is the only one that still knows the old names: it renames the folders and then rewrites the
old names inside the film's text files, so every path in a JSON file, a prompt or a build script keeps pointing at
the same file. A rename changes no file's bytes, so approvals (which hash bytes) stay valid once their keys are
rewritten too.
"""
import os
import re
from pathlib import Path

from story_shorts import folders
from story_shorts.project import ProjectError, find_root

# (old folder, new folder), in the order they are renamed. No new name is the old name of another pair.
RENAMES = (
    ("03_frames", folders.FRAMES),
    ("04_prompts", folders.PROMPTS),
    ("05_generations", folders.GENERATIONS),
    ("06_edit", folders.EDIT),
    ("07_exports", folders.EXPORTS),
    ("02_references/settings", folders.LOCATIONS),
    ("03_blender/sets", folders.BLENDER_LOCATIONS),
)
TEXT_SUFFIXES = (".json", ".md", ".txt", ".py")  # the only files that are read: a film can hold gigabytes of video
SKIP_TOP = (folders.RAW,)  # at the film's root; every folder that starts with a dot is skipped at any depth
SEP = r"[/\\]+"  # a path separator as written in a file, or doubled inside JSON

_NOT_NAME = r"(?<![\w-])"  # the name is not the end of a longer word
_NOT_MORE = r"(?![\w-])"
# A numbered folder is replaced wherever it stands as a whole word: nothing else is called 03_frames.
_NUMBERED = [(re.compile(_NOT_NAME + re.escape(old) + _NOT_MORE), new) for old, new in RENAMES if "/" not in old]
# A subfolder is replaced as a path: its parent, a separator, then its name (the separator is kept as it was).
_SUBFOLDERS = [(re.compile(_NOT_NAME + re.escape(old.split("/")[0]) + "(" + SEP + ")" + re.escape(old.split("/")[1])
                           + _NOT_MORE), new.split("/")[0], new.split("/")[1])
               for old, new in RENAMES if "/" in old]
# The bare names of the two subfolders ("settings", "sets"). Each pattern has one group, `w`, the word to replace,
# so a sentence or a URL that merely uses the word is left alone. In any file, a bare name counts at the start of
# a quoted or backticked path ("settings/x" in an attach list). In a Python script it also counts as a whole path
# part: beside a / operator, after its parent in a list of parts ("02_references", "settings"), or as the second
# argument of os.path.join(BASE, "sets", ...).
_Q = "[\"']"
_BARE = [(re.compile(f"[\"'`](?P<w>{old.split('/')[1]})(?=[/\\\\])"), new.split("/")[1]) for old, new in RENAMES if "/" in old]
_PART = [(re.compile(pattern.format(q=_Q, parent=re.escape(old.split("/")[0]), name=old.split("/")[1])), new.split("/")[1])
         for old, new in RENAMES if "/" in old
         for pattern in (r"/\s*{q}(?P<w>{name}){q}", r"{q}(?P<w>{name}){q}\s*/",
                         r"{q}{parent}{q}\s*,\s*{q}(?P<w>{name}){q}", r"\bjoin\(\s*[\w.]+\s*,\s*{q}(?P<w>{name}){q}")]


def _swap_word(rx, name: str, text: str) -> str:
    """`text` with the `w` group of every match of `rx` replaced by `name`."""
    return rx.sub(lambda m: m.group(0)[:m.start("w") - m.start()] + name + m.group(0)[m.end("w") - m.start():], text)


def old_layout(root: Path) -> list[tuple[str, str]]:
    """The (old, new) pairs of folders the film still has under the old name and not yet under the new one."""
    root = Path(root)
    return [(old, new) for old, new in RENAMES if (root / old).is_dir() and not (root / new).exists()]


def old_layout_message(pairs) -> str:
    names = ", ".join(old for old, _ in pairs)
    return (f"this film uses the folder names of story-shorts 0.2 ({names}); "
            "run `story-shorts migrate --dry-run`, then `story-shorts migrate`")


def both_exist(root: Path) -> list[tuple[str, str]]:
    root = Path(root)
    return [(old, new) for old, new in RENAMES if (root / old).exists() and (root / new).exists()]


def rewrite_text(text: str, suffix: str = ".md") -> str:
    """`text` with the old folder names replaced where they are paths."""
    for rx, new in _NUMBERED:
        text = rx.sub(new, text)
    for rx, parent, name in _SUBFOLDERS:
        text = rx.sub(lambda m, p=parent, n=name: p + m.group(1) + n, text)
    for rx, name in _BARE:
        text = _swap_word(rx, name, text)
    if suffix == ".py":
        for rx, name in _PART:
            text = _swap_word(rx, name, text)
    return text


def _files(root: Path):
    """Every text file the rewrite may read, in a fixed order: by extension, never under a dot folder, `raw/`, or
    `.env`."""
    for base, dirs, names in os.walk(root):
        rel = Path(base).relative_to(root)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (rel == Path(".") and d in SKIP_TOP))
        for name in sorted(names):
            if name.lower().endswith(TEXT_SUFFIXES):
                yield Path(base) / name


def _new_bytes(path: Path) -> bytes | None:
    """The file's content after the rewrite, or None when it does not change or is not valid UTF-8. The decode keeps
    the line endings and a byte-order mark as they are."""
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    new = rewrite_text(text, path.suffix.lower())
    return new.encode("utf-8") if new != text else None


def _shown(root: Path, path: Path, pairs) -> str:
    """The file's path as it will be once the folders are renamed."""
    rel = path.relative_to(root).as_posix()
    for old, new in pairs:
        if rel == old or rel.startswith(old + "/"):
            return new + rel[len(old):]
    return rel


def plan(root: Path):
    """(renames to do, [(file, new bytes)]): nothing is changed. Raises when both folders of a pair exist."""
    root = Path(root)
    both = both_exist(root)
    if both:
        raise ProjectError("both the old and the new folder exist: "
                           + "; ".join(f"{old} and {new}" for old, new in both)
                           + ". Nothing was changed. Move what is in the old folder into the new one (or remove "
                             "the one you do not want), then run `story-shorts migrate` again")
    todo = old_layout(root)
    changes = [(p, b) for p in _files(root) if (b := _new_bytes(p)) is not None]
    return todo, changes


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".migrate-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _rename_all(root: Path, todo) -> list[str]:
    done: list[str] = []
    for i, (old, new) in enumerate(todo):
        try:
            (root / old).rename(root / new)
        except OSError as e:
            left = ", ".join(f"{o} -> {n}" for o, n in todo[i:])
            raise ProjectError(
                f"could not rename {old} to {new} ({e}). "
                f"Renamed: {', '.join(f'{o} -> {n}' for o, n in todo[:i]) or 'nothing'}. Still to do: {left}. "
                "Close the programs that use the folder (an editor, a file browser, Blender), then run "
                "`story-shorts migrate` again: it carries on from here") from None
        done.append(f"{old} -> {new}")
    return done


def run_migrate(root: Path, dry_run: bool = False, out=print) -> tuple[list[str], list[Path]]:
    """Rename the old folders and rewrite the old names in the film's text files; returns (renamed, rewritten).
    `dry_run` prints the same lists and changes nothing."""
    root = Path(root)
    todo, changes = plan(root)
    if todo:
        out(f"Folders to rename ({len(todo)}):" if dry_run else f"Renaming {len(todo)} folders:")
        for old, new in todo:
            out(f"  {old} -> {new}")
    else:
        out("No folder to rename.")
    if dry_run:
        out(f"Files to rewrite ({len(changes)}):" if changes else "No file to rewrite.")
        for p, _ in changes:
            out(f"  {_shown(root, p, todo)}")
        out("Nothing was changed. If this is right and the user agrees, run `story-shorts migrate`.")
        return [f"{o} -> {n}" for o, n in todo], [p for p, _ in changes]
    renamed = _rename_all(root, todo)
    written: list[Path] = []
    for p, data in changes:
        target = root / _shown(root, p, todo)
        _write(target, data)
        written.append(target)
    out(f"Renamed {len(renamed)} folders; rewrote paths in {len(written)} files.")
    for p in written:
        out(f"  {p.relative_to(root).as_posix()}")
    if renamed:
        out("A .blend file stores paths inside itself: one that loads an image or another .blend from a renamed folder "
            "needs its paths found again in Blender (File > External Data > Find Missing Files). The plugin's own "
            "blocking appends its sets and stand-ins, so its shot files are not affected.")
    out("Run `story-shorts status` next.")
    return renamed, written


def register(sub) -> None:
    p = sub.add_parser("migrate", help="Move a film made with story-shorts 0.2 to the 0.3 folder names (free).")
    p.add_argument("--dry-run", action="store_true",
                   help="list the folders it would rename and the files it would rewrite, and change nothing")


def run(args) -> int:
    run_migrate(find_root(layout=False), dry_run=args.dry_run)
    return 0
