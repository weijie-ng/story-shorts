"""What a film keeps out of git: the one list of ignore lines, and what a film's folder lacks or already tracks.

The template's `.gitignore` holds these lines. `init` never rewrites a film's own, so `doctor` says which lines an older
film lacks and `migrate` appends them. git is asked where it can answer (a parent folder's `.gitignore` counts), and the
film's own `.gitignore` is read where it cannot (no git, or no repository yet)."""
import codecs
import os
import subprocess
from fnmatch import fnmatch
from pathlib import Path

from story_shorts.folders import QC, REFERENCES, STATE

FILE = ".gitignore"
# the key, and what only means something on this machine
MACHINE = (".env", f"{STATE}/spend.lock", f"{STATE}/reservations.json", f"{STATE}/reservations.json.tmp",
           f"{STATE}/claims/", f"{STATE}/locks/", f"{STATE}/held_takes/")
# real people's photos, and every place a check writes their likeness: scores, boxes, stills, sheets, crops, caches.
# Kept out of every film's git, since a brief can name a real person after the files are already committed. A film
# that wants one in git turns its line into `!<line>`, which is then left alone.
LIKENESS = (f"{REFERENCES}/characters/*/source/", f"{STATE}/faces/",
            f"{QC}/faces/",       # check-faces
            f"{QC}/clips/",       # check-clip: reports, end and zoom sheets, last frames
            f"{QC}/groups/",      # check-clip on a grouped take
            f"{QC}/frames/",      # check-frame and fix-frame
            f"{QC}/standins/",    # check-standin: the character sheet over the renders
            f"{QC}/cuts/",        # check-cuts, and the reviewer's row of each person beside their photo
            f"{QC}/references/",  # a candidate beside the photo
            f"{QC}/patch/")       # before and after of a patched take
LINES = MACHINE + LIKENESS
HEADING = "# story-shorts: the API key, this machine's records, and real people's photos and the checks that show them"


def _git(root: Path, *args, data: "bytes | None" = None) -> "subprocess.CompletedProcess | None":
    """git run in the film folder; None when there is no git or it does not answer. Never writes."""
    try:
        return subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, timeout=10,
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.SubprocessError):
        return None


def _read(root: Path) -> bytes:
    try:
        return (Path(root) / FILE).read_bytes()
    except OSError:
        return b""


def _own_lines(root: Path) -> list:
    """The pattern lines of the film's own `.gitignore`, without comments."""
    text = _read(root).decode("utf-8-sig", errors="replace")
    return [s for line in text.splitlines() if (s := line.rstrip()) and not s.startswith("#")]


def _wanted(root: Path) -> list:
    """LINES, without the likeness lines the film's `.gitignore` turns round on purpose (`!<line>`)."""
    kept = {line[1:].strip("/") for line in _own_lines(root) if line.startswith("!")}
    return [line for line in LINES if line not in LIKENESS or line.strip("/") not in kept]


def _covered_by(path: str, patterns) -> "str | None":
    """The part of `path` (a folder above it, or itself) that the ignore `patterns` leave out, else None. git's rules
    as far as this list and an ordinary `.gitignore` need them: the last match wins, and nothing below a folder that
    is left out can be taken back."""
    parts = path.split("/")
    for n in range(1, len(parts) + 1):
        out = False
        for pattern in patterns:
            negated = pattern.startswith("!")
            body = pattern[negated:]
            if body.endswith("/") and n == len(parts):  # a folder's pattern does not match a file
                continue
            body = body.rstrip("/").removeprefix("**/")
            if "/" in body:  # held to the film folder
                names = body.lstrip("/").split("/")
                hit = len(names) == n and all(map(fnmatch, parts[:n], names))
            else:  # a name at any depth
                hit = fnmatch(parts[n - 1], body)
            if hit:
                out = not negated
        if out:
            return "/".join(parts[:n])
    return None


def _sample(line: str) -> str:
    """A path that the ignore line must leave out."""
    path = line.replace("*", "sample")
    return path + "sample" if path.endswith("/") else path


def missing(root: Path) -> list:
    """The lines of LINES whose files git would take."""
    wanted = _wanted(root)
    samples = [_sample(line) for line in wanted]
    r = _git(root, "check-ignore", "--no-index", "-z", "--stdin", data="".join(s + "\0" for s in samples).encode())
    if r is not None and r.returncode in (0, 1):
        out = set(r.stdout.decode("utf-8", errors="replace").split("\0"))
    else:
        own = _own_lines(root)
        out = {s for s in samples if _covered_by(s, own)}
    return [line for line, sample in zip(wanted, samples) if sample not in out]


def tracked(root: Path) -> list:
    """The files and folders of the film that git already holds and the list leaves out, each by the shortest path
    that covers it; [] without git or outside a repository."""
    r = _git(root, "ls-files", "-z", "--", ".")
    if r is None or r.returncode != 0:
        return []
    wanted = _wanted(root)
    names = r.stdout.decode("utf-8", errors="replace").split("\0")
    return sorted({hit for name in names if name and (hit := _covered_by(name, wanted))})


def tracked_message(paths) -> str:
    return ("git already tracks files that should be kept out, and an ignore line does not untrack them. Once the "
            "lines are in .gitignore, run this in the film folder (the files stay on disk), then commit:\n"
            "    git rm -r --cached -- " + " ".join(f'"{p}"' for p in paths) + "\n"
            "  Commits already made still hold them: if the repository was pushed, that is not enough. Rewrite its "
            "history (git filter-repo, for one) and replace any API key that was in it.")


def unreadable(root: Path) -> str:
    """Why lines added to the film's `.gitignore` would do nothing, or "": git reads no UTF-16, which is what Windows
    PowerShell's `>` writes."""
    if _read(root).startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return f"{FILE} is saved as UTF-16, which git cannot read: save it as UTF-8"
    return ""


def append(root: Path, lines) -> None:
    """Add `lines` at the end of the film's `.gitignore` (made if there is none), in its own line endings. Nothing that
    is there changes, and the lines are ASCII, so the file keeps its encoding."""
    old = _read(root)
    newline = b"\r\n" if b"\r\n" in old else b"\n"
    block = newline.join(line.encode("ascii") for line in (HEADING, *lines)) + newline
    if old and not old.endswith(b"\n"):
        block = newline + block
    with open(Path(root) / FILE, "ab") as f:
        f.write(block)
