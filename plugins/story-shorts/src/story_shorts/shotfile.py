"""Shot prompt files (05_prompts/<id>.md): the prompt, the frames and the Takes table."""
import contextlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from story_shorts import folders, progress, records
from story_shorts.project import ProjectError

SHOT_ID = r"S\d+[a-z0-9]*"
GROUP_ID = r"G\d+[a-z0-9]*"
GROUPS_DIR = "_groups"  # 06_generations/_groups/: the whole video of a grouped take, outside the S*_T*_*.mp4 pattern
RAW = "_raw"  # 06_generations/_raw/: untrimmed restyles and wrong-shape videos (outside the takes' file pattern)
HELD_IDS = Path(folders.STATE) / "held_takes"  # <shot>_<take> and <group>_<run> files: the pid of the run writing it

_ROW = re.compile(r"^\|\s*(T\d+)\s*\|\s*(\S+)\s*\|\s*(✓?)\s*\|\s*(.*?)\s*\|?\s*$")
_TRIM = re.compile(r"trim (?:at )?(\d+(?:\.\d+)?)s", re.I)  # "Trim 3.2s" counts too
_HEAD = re.compile(r"\bhead (\d+(?:\.\d+)?)s", re.I)
# A Blender take's notes say "trim to 4.5s": the clay's real length it was cut to (not a cut point, so _TRIM skips it)
TRIMMED_TO = re.compile(r"\btrim to (\d+(?:\.\d+)?)s\b")
TAKES_HEADER = "## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"
CLAY_MODE = "Clay→Video"  # the header of a Blender shot: `# S04 · 5s · Clay→Video`
DRIVER_MODE = "Driver→Video"  # the header of a driver shot, which also has a **Driver:** line
RUNS_HEADER = "## Runs\n\n| Run | Res | Pieces | Notes |\n|---|---|---|---|\n"
# The marker a piece's Takes row starts its notes with. It never holds "trim" or "head" followed by a number.
GROUP_NOTE = re.compile(r"\bgroup (G\d+[a-z0-9]*) (R\d+) piece (\d+) of (\d+)\b")
_GROUP_LINE = re.compile(r"^\*\*Group:\*\* (G\d+[a-z0-9]*) · shot (\d+) of (\d+) · (\d+)-(\d+)s$", re.M)
_RUN_ROW = re.compile(r"^\|\s*(R\d+)\s*\|\s*(\S+)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|?\s*$")
_MEMBER = re.compile(rf"({SHOT_ID}) (\d+)-(\d+)s")


@dataclass
class ShotFile:
    id: str
    duration: int
    mode: str  # "i2v" or "r2v"; a Blender or driver shot sends neither
    frames: list
    chain_from: "str | None"
    chain_end: "str | None"
    attach: list
    prompt: str
    route: str = "frames"  # "blender" (its approved clay is restyled), "driver" (its driver video is edited) or "frames"
    group: "str | None" = None  # the group the shot belongs to (its **Group:** line), if any


class GroupPiece(NamedTuple):
    group: str
    run: str
    index: int  # 1-based
    of: int


class Member(NamedTuple):
    id: str
    dur: int
    start: int  # whole seconds in the call
    end: int


@dataclass
class Take:
    take: str
    res: str
    kept: bool
    notes: str
    trim: "float | None"
    head: "float | None"
    group: "GroupPiece | None" = None  # set when the row is a piece cut from a grouped take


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
    driver = head.group(2).strip() == DRIVER_MODE or re.search(r"^\*\*Driver:\*\* ", text, re.M)
    return ShotFile(
        id=sid,
        duration=int(head.group(1)),
        mode="i2v" if frames or chained else "r2v",
        frames=[x for x in frames.groups() if x] if frames else [],
        chain_from=chained.group(1) if chained else None,
        chain_end=chained.group(2) if chained else None,
        attach=attach,
        prompt=prompt.group(1),
        route="driver" if driver else "blender" if blender else "frames",
        group=group.group(1) if (group := _GROUP_LINE.search(text)) else None,
    )


def wants_audio(root: Path, *sids: str) -> bool:
    """Whether a video call for these shots should carry sound: wanted unless every one is muted in
    05_prompts/shots.json ("audio": {"mute": true}, the key `cut` reads). A grouped call passes all its shots. A
    missing or unreadable shots.json asks for sound: `cut` is the command that refuses a bad file."""
    try:
        spec = json.loads((Path(root) / folders.PROMPTS / "shots.json").read_text(encoding="utf-8"))
        rows = {r["id"]: r for r in spec["shots"] if isinstance(r, dict) and "id" in r}
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return any(not (isinstance(rows.get(sid, {}).get("audio"), dict) and rows[sid]["audio"].get("mute") is True)
               for sid in sids)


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
                        float(trim.group(1)) if trim else None, float(head.group(1)) if head else None,
                        piece_of(notes)))
    return out


def kept_take(root: Path, sid: str):
    """The first kept (✓) take whose clip exists, as (clip path, Take); (None, None) otherwise."""
    for t in takes(root, sid):
        if t.kept:
            clip = Path(root) / folders.GENERATIONS / f"{sid}_{t.take}_{t.res}.mp4"
            if clip.exists():
                return clip, t
    return None, None


def named_take(root: Path, sid: str, take: "str | None" = None):
    """(clip path, Take) of take `take` of shot `sid` whose clip exists, or of its kept take when none is named (what
    an edit's "from" and "sfx" mean); (None, None) otherwise."""
    if take is None:
        return kept_take(root, sid)
    for t in takes(root, sid):
        clip = Path(root) / folders.GENERATIONS / f"{sid}_{t.take}_{t.res}.mp4"
        if t.take == take and clip.is_file():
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


def _append_row(f: Path, heading: str, header: str, row: str) -> None:
    """Add `row` at the end of the table under `## heading` (creating the section from `header` if the file has none).
    The file is locked from the read to the write, so rows added by parallel runs all stay."""
    with records.locked(f):
        _append_row_locked(f, heading, header, row)


def _append_row_locked(f: Path, heading: str, header: str, row: str) -> None:
    lines = f.read_text(encoding="utf-8").splitlines()
    start = next((i for i, ln in enumerate(lines) if re.match(rf"##\s+{heading}\s*$", ln)), None)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", *header.rstrip("\n").splitlines(), row]
    else:
        end = start + 1
        last_row = None
        while end < len(lines) and not lines[end].startswith("#"):
            if lines[end].startswith("|"):
                last_row = end
            end += 1
        if last_row is None:  # heading without a table: add one
            lines[start + 1:start + 1] = ["", *header.rstrip("\n").splitlines()[2:], row]
        else:
            lines.insert(last_row + 1, row)
    with open(f, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def append_take(root: Path, sid: str, take: str, res: str, notes: str) -> None:
    """Add a row at the end of the ## Takes table (creating the section if the file has none)."""
    _append_row(_require(root, sid), "Takes", TAKES_HEADER, f"| {take} | {res} |  | {notes} |")


def tick_take(root: Path, sid: str, take: str, kept: bool = True) -> None:
    """Tick the take's row in the ## Takes table and untick every other one (a shot has one kept take); with
    `kept` False only untick that row."""
    f = _require(root, sid)
    with records.locked(f):
        lines = f.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            m = _ROW.match(line)
            if m and (kept or m.group(1) == take):
                mark = "✓" if kept and m.group(1) == take else ""
                lines[i] = f"{line[:m.end(2)]} | {mark} | {line[m.start(4):]}"
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")


def without_cut_points(text: str) -> str:
    """Free text made safe for a Takes row's notes: on one line, and with "trim 3s", "trim to 3s" or "head 1s"
    written "trim: 3s", so the words are never read as the row's own cut points."""
    text = " ".join(str(text).split()).replace("|", "/")
    return re.sub(r"\b(trim|head)\b(?=\s+(?:(?:at|to)\s+)?\d)", r"\1:", text, flags=re.I)


def head_of(root: Path, sid: str) -> float:
    """Where the kept take starts in the edit: "head N.NNs" in its notes, else 0."""
    _require(root, sid)
    for t in takes(root, sid):
        if t.kept:
            return t.head or 0.0
    return 0.0


# --- grouped takes: one call that holds several shots (05_prompts/G01.md, 06_generations/_groups/) ---

def _num(x) -> str:
    return f"{x:g}"


def piece_of(notes: str) -> "GroupPiece | None":
    """The group piece a Takes row's notes mark, or None for an ordinary take."""
    m = GROUP_NOTE.search(notes or "")
    return GroupPiece(m.group(1), m.group(2), int(m.group(3)), int(m.group(4))) if m else None


PIECE_SPAN = re.compile(r"\bfrom (\d+(?:\.\d+)?)s to (\d+(?:\.\d+)?)s of the group take")


def recorded_seconds(notes: str) -> "float | None":
    """The length of the clip a Takes row's notes record for the generation itself: a Blender take's "trim to X s"
    (TRIMMED_TO) or a group piece's "from A s to B s of the group take" (piece_note). None when the notes hold neither:
    a "trim at X s" is a cut point of the cut, not the clip's length."""
    m = TRIMMED_TO.search(notes or "")
    if m:
        return float(m.group(1))
    m = PIECE_SPAN.search(notes or "") if piece_of(notes) else None
    return float(m.group(2)) - float(m.group(1)) if m and float(m.group(2)) > float(m.group(1)) else None


def piece_note(group: str, run: str, index: int, of: int, from_s: float, to_s: float,
               planned_from: float, planned_to: float) -> str:
    """The marker text of a piece's notes, up to and including the plan:
    `group G01 R01 piece 2 of 3, from 7.12s to 12s of the group take (planned 7s to 12s)`."""
    return (f"group {group} {run} piece {index} of {of}, from {_num(from_s)}s to {_num(to_s)}s of the group take "
            f"(planned {_num(planned_from)}s to {_num(planned_to)}s)")


@dataclass
class GroupFile:
    id: str
    total: int
    mode: str  # "i2v" (starts from a frame) or "r2v" (sends references)
    members: list  # of Member
    frames: list
    chain_from: "str | None"
    chain_end: "str | None"  # the group's end frame when it starts from a chain frame
    attach: list
    prompt: str

    def as_shot(self) -> ShotFile:
        """The group as one ordinary shot, for the call."""
        return ShotFile(id=self.id, duration=self.total, mode=self.mode, frames=self.frames, chain_from=self.chain_from,
                        chain_end=self.chain_end, attach=self.attach, prompt=self.prompt, route="frames")


@dataclass
class GroupRun:
    run: str
    res: str
    pieces: list  # of (shot id, take id)
    notes: str


def group_path(root: Path, gid: str) -> Path:
    return Path(root) / folders.PROMPTS / f"{gid}.md"


def parse_group(root: Path, gid: str) -> GroupFile:
    f = group_path(root, gid)
    if not f.exists():
        raise ProjectError(f"{folders.PROMPTS}/{gid}.md not found: run story-shorts prompts")
    text = f.read_text(encoding="utf-8")
    head = re.search(r"^# \S+ · (\d+)s · (.+)$", text, re.M)
    prompt = re.search(r"## Prompt[^\n]*\n\n```\n(.*?)\n```", text, re.S)
    line = re.search(r"^\*\*Group:\*\* (.+)$", text, re.M)
    if not head or not prompt or not line:
        raise ProjectError(f"{folders.PROMPTS}/{gid}.md: expected a '# {gid} · Ns · …' header, a '**Group:**' line and "
                           "a '## Prompt' code block; run story-shorts prompts")
    members = [Member(m.group(1), int(m.group(3)) - int(m.group(2)), int(m.group(2)), int(m.group(3)))
               for m in _MEMBER.finditer(line.group(1))]
    frames = re.search(r"\*\*Frames:\*\* start `([^`]+)`(?: · end `([^`]+)`)?", text)
    chained = re.search(
        rf"\*\*Frames:\*\* start = the last frame of the kept ({SHOT_ID}) take \(chained\)(?: · end `([^`]+)`)?", text)
    attach_line = re.search(r"^\*\*Attach:\*\* (.+)$", text, re.M)
    return GroupFile(
        id=gid,
        total=int(head.group(1)),
        mode="i2v" if frames or chained else "r2v",
        members=members,
        frames=[x for x in frames.groups() if x] if frames else [],
        chain_from=chained.group(1) if chained else None,
        chain_end=chained.group(2) if chained else None,
        attach=re.findall(r"`([^`]+)`", attach_line.group(1)) if attach_line else [],
        prompt=prompt.group(1),
    )


def group_runs(root: Path, gid: str) -> list:
    f = group_path(root, gid)
    if not f.exists():
        return []
    out = []
    for ln in f.read_text(encoding="utf-8").splitlines():
        m = _RUN_ROW.match(ln)
        if not m:
            continue
        run, res, pieces, notes = m.groups()
        out.append(GroupRun(run, res, re.findall(rf"({SHOT_ID}) (T\d+)", pieces), notes))
    return out


def canon_run(run: str) -> str:
    """A run id as the files write it: R1 and R01 are both run 1, written R01. Anything that is not R and digits is
    returned as it is."""
    m = re.fullmatch(r"R(\d+)", run or "")
    return f"R{int(m.group(1)):02d}" if m else run


def next_free_run(root: Path, gid: str) -> str:
    """The next run id, past every row in ## Runs, every video of a run in 06_generations/_groups/ and _raw/ (a
    wrong-shape one), and every id a running command holds (a paid video is never overwritten)."""
    gen = Path(root) / folders.GENERATIONS
    used = [int(r.run[1:]) for r in group_runs(root, gid)]
    for p in [*(gen / GROUPS_DIR).glob(f"{gid}_R*_*"), *(gen / RAW).glob(f"{gid}_R*_*")]:
        m = re.match(rf"{re.escape(gid)}_R(\d+)_", p.name)
        if m:
            used.append(int(m.group(1)))
    return f"R{max(used + held_numbers(root, gid, 'R'), default=0) + 1:02d}"


def held_numbers(root: Path, head: str, letter: str) -> list:
    """The numbers of `head`'s take (letter "T") or run ("R") ids that a running command holds."""
    out = []
    for p in (Path(root) / HELD_IDS).glob(f"{head}_{letter}*"):
        try:
            pid = int(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        m = re.fullmatch(rf"{re.escape(head)}_{letter}(\d+)", p.name)
        if m and progress._alive(pid):  # a run that died holds nothing
            out.append(int(m.group(1)))
    return out


@contextlib.contextmanager
def held_id(root: Path, record: Path, head: str, next_free):
    """`next_free(root, head)`, this run's until the block ends, chosen under the lock of `record` (the prompt file of
    `head`). Keep the block open until the video is on disk: before that nothing else says the id is taken, and a
    second run would write over it."""
    with records.locked(record):
        new = next_free(root, head)
        mark = Path(root) / HELD_IDS / f"{head}_{new}"
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(str(os.getpid()), encoding="utf-8")
    try:
        yield new
    finally:
        mark.unlink(missing_ok=True)


def held_run(root: Path, gid: str):
    """The next free run id of group `gid`, held until the block ends (see held_id)."""
    return held_id(root, group_path(root, gid), gid, next_free_run)


def append_group_run(root: Path, gid: str, run: str, res: str, pieces: list, notes: str) -> None:
    """Add a row to the ## Runs table of G01.md (creating the section if the file has none). `pieces`: [(shot, take)]."""
    cell = ", ".join(f"{sid} {take}" for sid, take in pieces)
    f = group_path(root, gid)
    if not f.exists():
        raise ProjectError(f"{folders.PROMPTS}/{gid}.md not found: run story-shorts prompts")
    _append_row(f, "Runs", RUNS_HEADER, f"| {run} | {res} | {cell} | {notes} |")


def group_clip(root: Path, gid: str, run: str, res: str) -> Path:
    return Path(root) / folders.GENERATIONS / GROUPS_DIR / f"{gid}_{run}_{res}.mp4"


def group_sidecar(root: Path, gid: str, run: str, res: str) -> Path:
    return group_clip(root, gid, run, res).with_suffix(".json")
