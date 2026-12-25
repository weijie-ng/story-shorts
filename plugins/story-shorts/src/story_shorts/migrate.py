"""`story-shorts migrate`: move a film made with story-shorts 0.2 to the 0.3 folder names.

0.3 gave every numbered folder its own number and called the Locations stage `locations` in both places it has
files. This module is the only one that still knows the old names: it renames the folders and then rewrites the
old names inside the film's text files, so every path in a JSON file, a prompt or a build script keeps pointing at
the same file. A rename changes no file's bytes, so approvals (which hash bytes) stay valid once their keys are
rewritten too.

It also adds the `.gitignore` lines a film of any version lacks (gitignore.py), at the end of the file. Files are
rewritten only when a folder is renamed, in this run or in an unfinished one: in a film already on the new names
(`init .` among the user's own files) an old name may be someone else's path, so only `.gitignore` changes.
"""
import os
import re
import stat
import time
from pathlib import Path

from story_shorts import folders, gitignore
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

_NOT_NAME = r"(?:(?<![\w-])|(?<=\\[nrtbf]))"  # not the end of a longer word; a JSON escape (\n, \t) may stand before it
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
_BARE = [(re.compile(f"(?:[\"'`]|(?<=\\.\\.[/\\\\]))(?P<w>{old.split('/')[1]})(?=[/\\\\])"), new.split("/")[1])
         for old, new in RENAMES if "/" in old]  # also after "../" and "..\": a relative path out of a folder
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


PENDING = "migrate-pending"  # a file in .story-shorts/: the folders were renamed and the rewrite has not finished


def _pending_path(root: Path) -> Path:
    return Path(root) / folders.STATE / PENDING


def unfinished(root: Path) -> bool:
    """True when an earlier `story-shorts migrate` renamed the folders and stopped before it rewrote every file."""
    return _pending_path(root).is_file()


def layout_problem(root: Path) -> str:
    """Why a film cannot be used yet (old names, or a migrate that did not finish), or "" when it can."""
    pairs = old_layout(root)
    if pairs:
        return old_layout_message(pairs)
    if unfinished(root):
        return ("an earlier `story-shorts migrate` stopped before it had rewritten every file; "
                "run `story-shorts migrate` again")
    return ""


def layout_report(root: Path) -> str:
    """For `status` and `doctor`: `layout_problem`, or a note on a pair whose old and new folder both exist (a build
    script that recreated an old folder), which no command refuses but `migrate` cannot merge."""
    both = both_exist(root)
    return layout_problem(root) or (
        "both the old and the new folder exist: " + "; ".join(f"{o} and {n}" for o, n in both)
        + ". Move what is in the old folder into the new one, point the script that made it at the new name, "
          "and remove the old one" if both else "")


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


def _files(root: Path, suffixes=TEXT_SUFFIXES):
    """Every text file the rewrite may read, in a fixed order: by extension (and the film's own `.gitignore`), never
    under a dot folder, `raw/`, a link, or `.env`."""
    real_root = os.path.realpath(root)
    for base, dirs, names in os.walk(root):
        rel = Path(base).relative_to(root)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (rel == Path(".") and d in SKIP_TOP)
                         and not _leads_out(Path(base) / d, real_root))  # a junction or symlink may lead out of the film
        for name in sorted(names):
            path = Path(base) / name
            if (name.lower().endswith(suffixes) or (name == ".gitignore" and rel == Path("."))) \
                    and not _is_link(path) and _inside(path, real_root):
                yield path


def _is_link(path: Path) -> bool:
    """True for a symlink or a Windows junction, and for nothing else. Seen without `Path.is_junction` (it exists
    only from Python 3.12, and the plugin runs on 3.10): a junction is a reparse point whose tag is
    `IO_REPARSE_TAG_MOUNT_POINT`, a symlink one whose tag is `IO_REPARSE_TAG_SYMLINK`. Any other reparse point (a
    folder kept by a cloud-sync drive, some system folders) is an ordinary folder, and so is a path on a system
    that reports no tag."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    if not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return getattr(info, "st_reparse_tag", None) in (stat.IO_REPARSE_TAG_MOUNT_POINT, stat.IO_REPARSE_TAG_SYMLINK)


def _inside(path: Path, real_root: str) -> bool:
    """True when the real path of `path` (links followed) lies inside the film's real root."""
    real = os.path.realpath(path)
    try:
        return os.path.commonpath([real, real_root]) == real_root
    except ValueError:  # another drive
        return False


def _leads_out(folder: Path, real_root: str) -> bool:
    """A folder `os.walk` must not enter: a symlink or junction (a replace would turn a link into a file), or any
    folder whose real path is not inside the film, whatever its reparse tag. A folder that is only some other kind of
    reparse point (cloud-synced) is walked."""
    return _is_link(folder) or not _inside(folder, real_root)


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


SCAN_SUFFIXES = TEXT_SUFFIXES + (".sh", ".bat", ".cmd", ".ps1", ".toml", ".yml", ".yaml", ".cfg", ".csv")
# What the rewrite may have missed: an old numbered name, or "settings"/"sets" beside a path separator.
_LEFT = re.compile("|".join([_NOT_NAME + re.escape(old) + _NOT_MORE for old, _ in RENAMES if "/" not in old]
                            + [r"(?<![\w-])(?:settings|sets)[/\\]", r"[/\\](?:settings|sets)(?![\w.-])"]))
# In a Python file a quoted "settings" or "sets" that the rewrite left in place: a bare word could be anything (a
# folder part in os.path.join(ROOT, B, "sets"), Path(B, "sets"), or not a folder at all), so it is listed, not changed.
_LEFT_PART = re.compile(f"{_Q}(?:settings|sets){_Q}")


def unresolved(root: Path, pairs=()) -> list[str]:
    """`file:line` of every line that still names an old folder after the rewrite (computed in memory, so it is the
    same before and after the files are written), for the user to check by hand."""
    root, found = Path(root), []
    for p in _files(root, SCAN_SUFFIXES):
        try:
            text = p.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if p.suffix.lower() in TEXT_SUFFIXES or p.name == ".gitignore":  # the others are only read, never rewritten
            text = rewrite_text(text, p.suffix.lower())
        for n, line in enumerate(text.splitlines(), 1):
            if _LEFT.search(line) or (p.suffix.lower() == ".py" and _LEFT_PART.search(line)):
                found.append(f"{_shown(root, p, pairs)}:{n}")
    return found


LINE_WIDTH = 100  # the stretch of a changed line that is kept around one change: half of it on each side
CONTEXT = LINE_WIDTH // 2
SHOWN_CHANGES = 2  # a line shows its first two changes with their surroundings, and counts the rest
SEGMENT_MAX = 300  # the most one stretch shows, so a line has an upper length whatever it holds
_WORD = re.compile(r"[\w-]+|\s+|[^\w\s-]")  # a name, a run of blanks, or one other character


def _changes(old: str, new: str) -> list[tuple[int, int, int, int]]:
    """(old start, old end, new start, new end) of each rewritten name: one change per path, however many letters
    differ. The rewrite only swaps one name for another, so `old` and `new` split into the same number of words and
    the words that differ are the changes. A line the rewrite changed some other way is one change."""
    a, b = list(_WORD.finditer(old)), list(_WORD.finditer(new))
    if len(a) != len(b):
        head = 0
        while head < min(len(old), len(new)) and old[head] == new[head]:
            head += 1
        tail = 0
        while tail < min(len(old), len(new)) - head and old[-1 - tail] == new[-1 - tail]:
            tail += 1
        return [(head, len(old) - tail, head, len(new) - tail)] if old != new else []
    return [(x.start(), x.end(), y.start(), y.end()) for x, y in zip(a, b) if x.group() != y.group()]


def _excerpt(old: str, new: str) -> tuple[str, str]:
    """`old` and `new` cut to the stretches around the first two changes (changes closer than the surroundings are
    one stretch); the new text ends with how many more changes there are. A line of any length gives a short text."""
    old, new = old.strip(), new.strip()
    changes = _changes(old, new)
    groups: list[list[tuple[int, int, int, int]]] = []
    for change in changes[:SHOWN_CHANGES]:
        if groups and change[0] - groups[-1][-1][1] <= 2 * CONTEXT:
            groups[-1].append(change)
        else:
            groups.append([change])
    if not groups:
        return old, new

    def cut(text: str, start: int, end: int) -> str:
        part = text[max(0, start - CONTEXT):min(len(text), end + CONTEXT)]
        if len(part) > SEGMENT_MAX:
            part = part[:SEGMENT_MAX] + "..."
        return ("..." if start - CONTEXT > 0 else "") + part + ("..." if end + CONTEXT < len(text) else "")

    before = " ".join(cut(old, g[0][0], g[-1][1]) for g in groups)
    after = " ".join(cut(new, g[0][2], g[-1][3]) for g in groups)
    rest = len(changes) - SHOWN_CHANGES
    return before, after + (f" [and {rest} more change{'s' if rest != 1 else ''} in this line]" if rest > 0 else "")


def python_changes(root: Path, changes, pairs=()) -> list[str]:
    """`file:line: old text -> new text` for every line of a `.py` file the rewrite would change. The Python rules
    also catch a path that is not the film's (os.path.join(HOME, "settings")), so the user reads each line."""
    root, shown = Path(root), []
    for p, data in changes:
        if p.suffix.lower() != ".py":
            continue
        old_lines = p.read_bytes().decode("utf-8").splitlines()
        new_lines = data.decode("utf-8").splitlines()
        for n, (old, new) in enumerate(zip(old_lines, new_lines), 1):
            if old != new:
                before, after = _excerpt(old, new)
                shown.append(f"  {_shown(root, p, pairs)}:{n}: {before} -> {after}")
    return shown


def _say_python_changes(lines, out, dry_run: bool = False) -> None:
    if not lines:
        return
    if dry_run:
        out(f"Changed lines in Python files ({len(lines)}); read them before running the real thing, "
            "a path that is not the film's is changed too:")
    else:
        out("Changed lines in Python files:")
    for line in lines:
        out(line)


def _say_unresolved(root: Path, pairs, out) -> None:
    """Every line that may still name an old folder, the file once and its lines under it."""
    found = unresolved(root, pairs)
    if not found:
        return
    out(f"Check by hand: {len(found)} lines may still name an old folder (the rewrite only changes whole paths):")
    by_file: dict[str, list[str]] = {}
    for item in found:
        name, _, n = item.rpartition(":")
        by_file.setdefault(name, []).append(n)
    for name, numbers in by_file.items():
        out(f"  {name}")
        for n in numbers:
            out(f"    line {n}")


def _shown(root: Path, path: Path, pairs) -> str:
    """The file's path as it will be once the folders are renamed."""
    rel = path.relative_to(root).as_posix()
    for old, new in pairs:
        if rel == old or rel.startswith(old + "/"):
            return new + rel[len(old):]
    return rel


def _add_ignores(root: Path, out, dry_run: bool) -> None:
    lines = gitignore.missing(root)
    if lines and (why := gitignore.unreadable(root)):
        out(f"No line added: {why}, then run `story-shorts migrate` again.")
    elif lines:
        out(f"Lines to add at the end of .gitignore ({len(lines)}):" if dry_run else
            f"Added {len(lines)} lines at the end of .gitignore:")
        for line in lines:
            out(f"  {line}")
        if not dry_run:
            try:
                gitignore.append(root, lines)
            except OSError as e:
                raise ProjectError(f"could not add the lines to .gitignore ({e}). Clear the file's read-only flag, "
                                   "then run `story-shorts migrate` again") from None
    if paths := gitignore.tracked(root):
        out(gitignore.tracked_message(paths))


def _rewrites(root: Path, todo) -> bool:
    return bool(todo) or unfinished(root)


def _say_left(root: Path, out) -> None:
    """With no folder renamed nothing is rewritten: say so when files hold the old names, for a film whose folders
    were renamed by hand."""
    left = [p for p in _files(root) if p.name != gitignore.FILE and _new_bytes(p) is not None]
    if left:
        out(f"Left as they are, since no folder is renamed: {len(left)} file(s) that name a folder of story-shorts 0.2 "
            f"({', '.join(_shown(root, p, ()) for p in left[:3])}{', ...' if len(left) > 3 else ''}). If they are the "
            "film's and you renamed the folders by hand, give one folder its old name back and run "
            "`story-shorts migrate` again.")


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
    changes = [(p, b) for p in _files(root) if (b := _new_bytes(p)) is not None] if _rewrites(root, todo) else []
    return todo, changes


def _write(path: Path, data: bytes) -> None:
    """Atomic write. Windows can briefly lock a file (an editor, antivirus, a sync client), so the replace is retried."""
    tmp = path.with_name(path.name + ".migrate-tmp")
    tmp.write_bytes(data)
    for attempt in range(1, 6):
        try:
            os.replace(tmp, path)
            return
        except OSError as e:
            if attempt == 5:
                tmp.unlink(missing_ok=True)
                raise e from None
            time.sleep(attempt * 0.2)


def _check_cwd(root: Path, todo) -> None:
    """A folder cannot be renamed while the shell stands in it: refuse before anything is renamed."""
    cwd = Path.cwd().resolve()
    for old, _ in todo:
        folder = (Path(root) / old).resolve()
        if cwd == folder or folder in cwd.parents:
            raise ProjectError(f"the current folder is inside {old}, which is to be renamed. Nothing was changed. "
                               "Run `story-shorts migrate` from the film folder")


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
    rewrites = _rewrites(root, todo)
    if todo and not dry_run:
        _check_cwd(root, todo)  # before anything is said about a rename that will not happen
    if todo:
        out(f"Folders to rename ({len(todo)}):" if dry_run else f"Renaming {len(todo)} folders:")
        for old, new in todo:
            out(f"  {old} -> {new}")
    else:
        out("No folder to rename.")
    if dry_run:
        out(f"Files to rewrite ({len(changes)}):" if changes else "No file to rewrite.")
        # no folder is renamed yet, so every list names each file by the path it has on disk now
        for p, _ in changes:
            out(f"  {_shown(root, p, ())}")
        _say_python_changes(python_changes(root, changes), out, dry_run=True)
        if rewrites:
            _say_unresolved(root, (), out)
        else:
            _say_left(root, out)
        _add_ignores(root, out, dry_run=True)
        out("Nothing was changed. If this is right and the user agrees, run `story-shorts migrate`.")
        return [f"{o} -> {n}" for o, n in todo], [p for p, _ in changes]
    python_lines = python_changes(root, changes, todo)  # read before the folders move
    marker = _pending_path(root)
    if rewrites:
        marker.parent.mkdir(exist_ok=True)
        marker.write_text("run `story-shorts migrate` again", encoding="utf-8")
    renamed = _rename_all(root, todo)
    written: list[Path] = []
    for p, data in changes:
        target = root / _shown(root, p, todo)
        try:
            _write(target, data)
        except OSError as e:
            raise ProjectError(
                f"could not rewrite {target.relative_to(root).as_posix()} ({e}). "
                f"Renamed: {', '.join(renamed) or 'nothing'}. Rewritten: {len(written)} of {len(changes)} files. "
                "Close the programs that use the file (an editor, a sync client), or clear the file's read-only flag, "
                "then run `story-shorts migrate` again: it carries on from here") from None
        written.append(target)
    marker.unlink(missing_ok=True)
    out(f"Renamed {len(renamed)} folders; rewrote paths in {len(written)} files.")
    for p in written:
        out(f"  {p.relative_to(root).as_posix()}")
    _say_python_changes(python_lines, out)
    if rewrites:
        _say_unresolved(root, (), out)
    else:
        _say_left(root, out)
    if renamed:
        out("A .blend file stores paths inside itself: one that loads an image or another .blend from a renamed folder "
            "needs its paths found again in Blender (File > External Data > Find Missing Files). The plugin's own "
            "blocking appends its sets and stand-ins, so its shot files are not affected.")
    _add_ignores(root, out, dry_run=False)
    out("Run `story-shorts status` next.")
    return renamed, written


def register(sub) -> None:
    p = sub.add_parser("migrate", help="Bring an older film up to date (free): the folder names of story-shorts 0.3, "
                                       "and the .gitignore lines it lacks.")
    p.add_argument("--dry-run", action="store_true",
                   help="list the folders it would rename, the files it would rewrite and the lines it would add, "
                        "and change nothing")


def run(args) -> int:
    run_migrate(find_root(layout=False), dry_run=args.dry_run)
    return 0
