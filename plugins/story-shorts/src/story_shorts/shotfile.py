"""Shot prompt files (05_prompts/<id>.md): the prompt, the frames and the Takes table."""
import re
from dataclasses import dataclass
from pathlib import Path

from story_shorts import folders
from story_shorts.project import ProjectError

SHOT_ID = r"S\d+[a-z0-9]*"

_ROW = re.compile(r"^\|\s*(T\d+)\s*\|\s*(\S+)\s*\|\s*(✓?)\s*\|\s*(.*?)\s*\|?\s*$")
_TRIM = re.compile(r"trim (?:at )?(\d+(?:\.\d+)?)s", re.I)  # "Trim 3.2s" counts too
_HEAD = re.compile(r"\bhead (\d+(?:\.\d+)?)s", re.I)
# A Blender take's notes say "trim to 4.5s": the clay's real length it was cut to (not a cut point, so _TRIM skips it)
TRIMMED_TO = re.compile(r"\btrim to (\d+(?:\.\d+)?)s\b")
TAKES_HEADER = "## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"
CLAY_MODE = "Clay→Video"  # the header of a Blender shot: `# S04 · 5s · Clay→Video`


@dataclass
class ShotFile:
    id: str
    duration: int
    mode: str  # "i2v" or "r2v"; a Blender shot sends neither
    frames: list
    chain_from: "str | None"
    chain_end: "str | None"
    attach: list
    prompt: str
    route: str = "frames"  # "blender" (its approved clay is restyled) or "frames"


@dataclass
class Take:
    take: str
    res: str
    kept: bool
    notes: str
    trim: "float | None"
    head: "float | None"


def shot_path(root: Path, sid: str) -> Path:
    return Path(root) / folders.PROMPTS / f"{sid}.md"


def _require(root: Path, sid: str) -> Path:
    f = shot_path(root, sid)
    if not f.exists():
        raise ProjectError(f"no prompt file for {sid}: expected {folders.PROMPTS}/{sid}.md")
    return f


def parse_shot(root: Path, sid: str) -> ShotFile:
    f = _require(root, sid)
    text = f.read_text(encoding="utf-8")
    head = re.search(r"^# \S+ · (\d+)s · (.+)$", text, re.M)
    prompt = re.search(r"## Prompt[^\n]*\n\n```\n(.*?)\n```", text, re.S)
    if not head or not prompt:
        raise ProjectError(f"{folders.PROMPTS}/{sid}.md: expected a '# {sid} · Ns · …' header and a '## Prompt' code block")
    frames = re.search(r"\*\*Frames:\*\* start `([^`]+)`(?: · end `([^`]+)`)?", text)
    chained = re.search(
        rf"\*\*Frames:\*\* start = the last frame of the kept ({SHOT_ID}) take \(chained\)(?: · end `([^`]+)`)?", text
    )
    attach_line = re.search(r"^\*\*Attach:\*\* (.+)$", text, re.M)
    attach = re.findall(r"`([^`]+)`", attach_line.group(1)) if attach_line else []
    blender = head.group(2).strip() == CLAY_MODE or re.search(r"^\*\*Clay:\*\* ", text, re.M)
    return ShotFile(
        id=sid,
        duration=int(head.group(1)),
        mode="i2v" if frames or chained else "r2v",
        frames=[x for x in frames.groups() if x] if frames else [],
        chain_from=chained.group(1) if chained else None,
        chain_end=chained.group(2) if chained else None,
        attach=attach,
        prompt=prompt.group(1),
        route="blender" if blender else "frames",
    )


def takes(root: Path, sid: str) -> list:
    f = shot_path(root, sid)
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        m = _ROW.match(line)
        if not m:
            continue
        take, res, kept, notes = m.groups()
        trim, head = _TRIM.search(notes), _HEAD.search(notes)
        out.append(Take(take, res, bool(kept), notes,
                        float(trim.group(1)) if trim else None, float(head.group(1)) if head else None))
    return out


def kept_take(root: Path, sid: str):
    """The first kept (✓) take whose clip exists, as (clip path, Take); (None, None) otherwise."""
    for t in takes(root, sid):
        if t.kept:
            clip = Path(root) / folders.GENERATIONS / f"{sid}_{t.take}_{t.res}.mp4"
            if clip.exists():
                return clip, t
    return None, None


def takes_on_disk(root: Path, sid: str):
    """Each take of shot `sid` whose clip exists, kept or not, newest (highest number) first, as (clip path, Take).

    Not `kept_take`: that one is strict (the cut and chaining depend on a ticked row). This is for checks that want
    any picture of the shot, such as the previous-shot comparison while takes are still being tested."""
    for t in sorted(takes(root, sid), key=lambda t: int(t.take[1:]), reverse=True):
        clip = Path(root) / folders.GENERATIONS / f"{sid}_{t.take}_{t.res}.mp4"
        if clip.exists():
            yield clip, t


def newest_take(root: Path, sid: str):
    """The highest-numbered take whose clip exists, kept or not, as (clip path, Take); (None, None) otherwise."""
    return next(takes_on_disk(root, sid), (None, None))


def next_take_id(root: Path, sid: str) -> str:
    nums = [int(t.take[1:]) for t in takes(root, sid)]
    return f"T{max(nums, default=0) + 1:02d}"


def append_take(root: Path, sid: str, take: str, res: str, notes: str) -> None:
    """Add a row at the end of the ## Takes table (creating the section if the file has none)."""
    f = _require(root, sid)
    lines = f.read_text(encoding="utf-8").splitlines()
    row = f"| {take} | {res} |  | {notes} |"
    start = next((i for i, ln in enumerate(lines) if re.match(r"##\s+Takes\s*$", ln)), None)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", *TAKES_HEADER.rstrip("\n").splitlines(), row]
    else:
        end = start + 1
        last_row = None
        while end < len(lines) and not lines[end].startswith("#"):
            if lines[end].startswith("|"):
                last_row = end
            end += 1
        if last_row is None:  # heading without a table: add one
            lines[start + 1:start + 1] = ["", "| Take | Res | Kept | Notes |", "|---|---|---|---|", row]
        else:
            lines.insert(last_row + 1, row)
    with open(f, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def head_of(root: Path, sid: str) -> float:
    """Where the kept take starts in the edit: "head N.NNs" in its notes, else 0."""
    _require(root, sid)
    for t in takes(root, sid):
        if t.kept:
            return t.head or 0.0
    return 0.0
