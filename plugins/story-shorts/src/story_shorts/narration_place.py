"""Where each narration line starts in its shot, and whether it fits there.

A line of 01_story/narration.json starts "offset_s" seconds into its shot. It may instead be anchored to a named
action beat of that shot (shots.json "beats"):

    {"id": "N03", "shot": "S02", "anchor": {"beat": "lid", "word": "open"}, "text": "It would not open."}

and then it starts so that "word" is said on the beat (without "word", its first word is), so a rewritten line
refits by itself. `offset_s` is the one reader of both forms: every command that places a line goes through it.

A beat is a second of the take. Where the shot's "edit" picks, reorders or adds frames ("from", "drop", "reverse",
"speed", "hold_s", "pingpong_s"), the beat is heard where the cut shows it (edit_ops.shot_s).

A line's slot runs from its start to the next line's start, else to the shot's end less TAIL_S. The shot's length is
its planned "dur" as its "edit" changes it, less what the next shot dissolves over; before a shot is planned, a line
that is not recorded yet counts on the min_s of the last timing.json. With neither, the slot is not known and nothing
is said about it. Nothing is heard before the film starts, so a line of the first shot that would start there is said
so."""
import json
import math
from pathlib import Path
from typing import NamedTuple

from story_shorts import edit_ops, folders, grouping, shot_fields, voice_onsets
from story_shorts.media import FPS
from story_shorts.narrate import VO_DIR, WPS, _read_takes, line_hash
from story_shorts.project import ProjectError

TAIL_S = 0.5  # what a shot keeps after its last line
ANCHOR_KEYS = ("beat", "word", "shot")
SPARE_S = 0.05  # a recording this much over its slot still fits


class Slot(NamedTuple):
    id: str
    shot: str
    start_s: float
    end_s: "float | None"  # where what follows the line starts, in the shot's time; None when not known
    until: str  # what is at end_s, in words
    words: int
    dur_s: float  # the recorded length, or the words at WPS
    recorded: bool
    next_id: "str | None" = None  # the line that starts at end_s, when a line is what ends the slot
    early_s: float = 0.0  # how long before the film the line would start; start_s is then 0

    @property
    def max_words(self) -> "int | None":
        return None if self.end_s is None else max(0, math.floor((self.end_s - self.start_s) * WPS + 1e-6))

    def overrun(self) -> "str | None":
        """The warning for a line that does not fit its slot, else None."""
        if self.early_s:
            return (f"narration {self.id}: would start {self.early_s:.2f} s before the film does, so it starts with "
                    "the film: give it a later beat, its anchor word earlier in the line or a larger offset_s")
        if self.end_s is None:
            return None
        room = self.end_s - self.start_s
        if self.recorded:
            if self.dur_s <= room + SPARE_S:
                return None
            what = f"{self.dur_s:.1f} s recorded"
        else:
            if self.words <= self.max_words:
                return None
            what = f"{self.words} words (~{self.dur_s:.1f} s at {WPS:g} words a second)"
        cut = f"cut it to {self.max_words} word{'s' if self.max_words > 1 else ''}, " if self.max_words else ""
        return (f"narration {self.id}: {what} will not fit its slot of {max(room, 0):.1f} s, from {self.start_s:.2f} s "
                f"to {self.until}: {cut}move it or lengthen the shot")


def anchor_of(line: dict) -> "dict | None":
    """The line's "anchor", checked; None when it has none."""
    anchor = line.get("anchor")
    if anchor is None:
        return None
    if not (isinstance(anchor, dict) and "beat" in anchor and not set(anchor) - set(ANCHOR_KEYS)
            and all(isinstance(v, str) and v.strip() for v in anchor.values())):
        raise ProjectError(f'narration {line["id"]}: "anchor" must be like {{"beat": "door", "word": "opened"}} '
                           '("word" is optional)')
    if anchor.get("shot", line.get("shot")) != line.get("shot"):
        raise ProjectError(f"narration {line['id']}: its anchor names shot {anchor['shot']} but the line is in "
                           f"{line.get('shot')}. A beat is one of the line's own shot; to start the line before that "
                           "shot, keep it there: an early beat gives it a negative offset")
    return anchor


def planned(spec: dict, sid: str) -> "dict | None":
    """Shot `sid` as an edit-list row would give it, from what shots.json plans (its "dur" and "edit"): the frames it
    shows and its "edit". None when no length is planned. ProjectError on an "edit" that `cut` would refuse."""
    from story_shorts import look_light  # lazily: it pulls in the image libraries

    raw = next((s for s in spec.get("shots", []) if isinstance(s, dict) and s.get("id") == sid), None)
    if raw is None:
        return None
    edit = raw.get("edit") if isinstance(raw.get("edit"), dict) else {}
    edit_ops.check_edit(edit, f"{folders.PROMPTS}/shots.json: {sid}")
    seconds = grouping._secs(look_light.merged(spec, sid))
    if edit_ops.retimes(edit):
        return edit_ops.planned_row(edit, seconds)
    return {"frames": seconds * FPS, "edit": edit} if seconds else None


def _beat_in_shot(row: "dict | None", take_s: float) -> "float | None":
    """The second of the shot at which the take's second `take_s` is seen; None when the shot's "edit" leaves it out.
    Without an edit that changes the frames, a beat before the shot's head or past its end is simply that far out."""
    if row and edit_ops.retimes(row.get("edit") or {}):
        return edit_ops.shot_s(row, take_s)
    return take_s - (row or {}).get("first_frame", 0) / FPS


def offset_s(root: Path, line: dict, *, wav: "Path | None" = None, row: "dict | None" = None) -> float:
    """The second of its shot at which `line` starts (negative: before the shot). For an anchored line the word's time
    is measured in `wav`, the line's recording, or estimated at WPS without one. `row` is the shot's edit-list row,
    which says where the cut shows the beat; without it the shot is taken as shots.json plans it."""
    anchor = anchor_of(line)
    if anchor is None:
        try:
            return float(line.get("offset_s", 0.0))
        except (TypeError, ValueError):
            raise ProjectError(f'narration {line["id"]}: "offset_s" must be a number of seconds') from None
    shot = line.get("shot")
    named = shot_fields.beats(shot_fields.shot_entry(root, shot))
    beat = anchor["beat"]
    if beat not in named:
        has = f"its beats are {', '.join(named)}" if named else "it has no \"beats\""
        raise ProjectError(f'narration {line["id"]}: its anchor names beat "{beat}", but {shot} has no such beat in '
                           f"{folders.PROMPTS}/shots.json ({has})")
    text = line["text"]
    word = anchor.get("word") or next((w for w in text.split() if voice_onsets.bare(w)), "")
    try:
        at = voice_onsets.word_index(text, word)
        lead = voice_onsets.word_onset(wav, text, word) if wav else at / WPS
    except ProjectError as e:
        raise ProjectError(f"narration {line['id']}: {e}") from None
    if row is None:
        from story_shorts import look_light

        row = planned(look_light.read_spec(root), shot)
    at = _beat_in_shot(row, named[beat])
    if at is None:
        raise ProjectError(f'narration {line["id"]}: its anchor names beat "{beat}" ({named[beat]:g} s of the take), '
                           f'which the "edit" of {shot} leaves out of the cut: anchor it to a beat the shot shows, or '
                           'give the line an "offset_s"')
    return round(at - lead, 3)


def takes_of(root: Path) -> dict:
    """takes.json for a reader that only advises: {} when it cannot be read."""
    try:
        takes = _read_takes(Path(root) / VO_DIR)
    except (OSError, ProjectError):
        return {}
    return takes if isinstance(takes, dict) else {}


def reworded(line: dict, takes: dict) -> bool:
    """True when the line's recording is of other words (or another delivery) than the line has now."""
    said = (takes.get(line["id"]) or {}).get("text_sha1")
    return said is not None and said != line_hash(line)


def recording(root: Path, line: dict, takes: dict) -> "tuple[Path | None, float | None]":
    """(WAV, seconds) of the line's recording when it is of the words the line has now; else (None, None)."""
    take = takes.get(line["id"])
    if not take or take.get("text_sha1") != line_hash(line):
        return None, None
    wav = Path(root) / VO_DIR / f"{line['id']}.wav"
    return (wav if wav.is_file() else None), take.get("dur_s")


def resolve(root: Path, lines: list, takes: dict) -> list:
    """Copies of `lines`, each with its "offset_s" resolved against the shots' own time."""
    return [{**x, "offset_s": offset_s(root, x, wav=recording(root, x, takes)[0])} for x in lines]


def _timed_minimums(root: Path) -> dict:
    """{shot: min_s} of the last timing.json; {} when there is none to read."""
    from story_shorts.timing import TIMING_FILE  # timing imports this module

    try:
        shots = json.loads((Path(root) / TIMING_FILE).read_text(encoding="utf-8"))["shots"]
        return {sid: s["min_s"] for sid, s in shots.items() if isinstance(s.get("min_s"), (int, float))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def slots(root: Path, lines: list, takes: dict, rewrite=()) -> "tuple[list[Slot], dict]":
    """(a Slot for each line, {line id: why it could not be placed}). A line whose id is in `rewrite` is taken as
    about to be written again, so where its shot is not planned the last timing.json counts for it as it does for
    an unrecorded line."""
    from story_shorts import look_light  # lazily: it pulls in the image libraries

    spec = look_light.read_spec(root)
    order = look_light.order(spec)
    lengths, dissolves = {}, {}  # seconds each shot is planned to run, and how long it dissolves in
    for sid in order:
        try:
            row = planned(spec, sid)
        except ProjectError:  # an "edit" that `cut` refuses; the plan's own length still says something
            row = {"frames": grouping._secs(look_light.merged(spec, sid)) * FPS, "edit": {}}
        if row:
            lengths[sid] = row["frames"] / FPS
            dissolves[sid] = int((row["edit"].get("dissolve_s") or 0) * FPS + 0.5) / FPS
    timed_min = _timed_minimums(root)
    by_shot, errors = {}, {}
    for x in lines:
        wav, dur = recording(root, x, takes)
        try:
            start = offset_s(root, x, wav=wav)
        except ProjectError as e:
            errors[x["id"]] = str(e)
            continue
        words = len(x["text"].split())
        early = max(0.0, -start) if order and x.get("shot") == order[0] else 0.0
        by_shot.setdefault(x.get("shot", ""), []).append(
            (start + early, x["id"], words, words / WPS if dur is None else dur, dur is not None, early))
    out = []
    for sid, rows in by_shot.items():
        rows.sort(key=lambda r: r[0])
        for n, (start, i, words, dur, recorded, early_s) in enumerate(rows):
            end, until, next_id = None, "", None
            if n + 1 < len(rows):
                end, next_id = rows[n + 1][0], rows[n + 1][1]
                until = f"the next line {next_id}"
            else:
                length = lengths.get(sid, 0)
                if not length and (not recorded or i in rewrite):
                    length = timed_min.get(sid, 0)
                if length:
                    k = order.index(sid) + 1 if sid in order else len(order)
                    if k < len(order):
                        length -= dissolves.get(order[k], 0)  # the next shot starts that much before this one ends
                    end = length - TAIL_S
                    until = f"{TAIL_S:g} s before the end of {sid} ({round(length, 2):g} s), which is kept free"
                    early = min(by_shot.get(order[k], []), key=lambda r: r[0], default=None) if k < len(order) else None
                    if early and length + early[0] < end:  # the next shot's line starts in this one (a J-cut)
                        end, next_id = length + early[0], early[1]
                        until = f"{next_id}, which starts before {order[k]}"
            out.append(Slot(i, sid, start, end, until, words, dur, recorded, next_id, early_s))
    return out, errors


def report(root: Path, lines: list, takes: dict, only=None) -> list[str]:
    """One "warn" line for each line that will not fit its slot or cannot be placed. With `only`, those of its lines
    and those of a line one of them now runs into: an anchored line that was rewritten starts elsewhere."""
    found, errors = slots(root, lines, takes)
    problems = [(i, None, text) for i, text in errors.items()] + [(s.id, s.next_id, s.overrun()) for s in found]
    ids = [x["id"] for x in lines]
    return [f"warn  {text}" for i, after, text in sorted(problems, key=lambda p: ids.index(p[0]))
            if text and (only is None or i in only or after in only)]
