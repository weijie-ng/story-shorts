"""Where each narration line starts in its shot, and whether it fits there.

A line of 01_story/narration.json starts "offset_s" seconds into its shot. It may instead be anchored to a named
action beat of that shot (shots.json "beats"):

    {"id": "N03", "shot": "S02", "anchor": {"beat": "lid", "word": "open"}, "text": "It would not open."}

and then it starts so that "word" is said on the beat (without "word", its first word is), so a rewritten line
refits by itself. `offset_s` is the one reader of both forms: every command that places a line goes through it.

A line's slot runs from its start to the next line's start, else to the shot's end less TAIL_S. The shot's length is
its planned "dur"; a line that is not recorded yet may also count on the min_s of the last timing.json. With neither,
the slot is not known and nothing is said about it."""
import json
import math
from pathlib import Path
from typing import NamedTuple

from story_shorts import folders, grouping, shot_fields, voice_onsets
from story_shorts.narrate import VO_DIR, WPS, line_hash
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

    @property
    def max_words(self) -> "int | None":
        return None if self.end_s is None else max(0, math.floor((self.end_s - self.start_s) * WPS + 1e-6))

    def overrun(self) -> "str | None":
        """The warning for a line that does not fit its slot, else None."""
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
        return (f"narration {self.id}: {what} will not fit its slot of {max(room, 0):.1f} s, from {self.start_s:.2f} s "
                f"to {self.until}: cut it to {self.max_words} words, move it or lengthen the shot")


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


def offset_s(root: Path, line: dict, *, wav: "Path | None" = None, head_s: float = 0.0) -> float:
    """The second of its shot at which `line` starts (negative: before the shot). For an anchored line the word's time
    is measured in `wav`, the line's recording, or estimated at WPS without one; `head_s` is where in the take the
    shot begins (its "head"), which moves every beat that much earlier."""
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
    return round(named[beat] - head_s - lead, 3)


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
    about to be written again, so the last timing.json counts for it as it does for an unrecorded line."""
    from story_shorts import look_light  # lazily: it pulls in the image libraries

    spec = look_light.read_spec(root)
    order = look_light.order(spec)
    planned = {sid: grouping._secs(look_light.merged(spec, sid)) for sid in order}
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
        by_shot.setdefault(x.get("shot", ""), []).append(
            (start, x["id"], words, words / WPS if dur is None else dur, dur is not None))
    out = []
    for sid, rows in by_shot.items():
        rows.sort(key=lambda r: r[0])
        for n, (start, i, words, dur, recorded) in enumerate(rows):
            end, until = None, ""
            if n + 1 < len(rows):
                end, until = rows[n + 1][0], f"the next line {rows[n + 1][1]}"
            else:
                length = planned.get(sid, 0)
                if not recorded or i in rewrite:
                    length = max(length, timed_min.get(sid, 0))
                if length:
                    end, until = length - TAIL_S, f"the end of {sid} ({length:g} s)"
                    k = order.index(sid) + 1 if sid in order else len(order)
                    early = min(by_shot.get(order[k], []), key=lambda r: r[0], default=None) if k < len(order) else None
                    if early and length + early[0] < end:  # the next shot's line starts in this one (a J-cut)
                        end, until = length + early[0], f"{early[1]}, which starts before {order[k]}"
            out.append(Slot(i, sid, start, end, until, words, dur, recorded))
    return out, errors


def report(root: Path, lines: list, takes: dict, only=None) -> list[str]:
    """One "warn" line for each line (of `only`, when given) that will not fit its slot or cannot be placed."""
    found, errors = slots(root, lines, takes)
    problems = [*errors.items(), *((s.id, s.overrun()) for s in found)]
    ids = [x["id"] for x in lines]
    return [f"warn  {text}" for i, text in sorted(problems, key=lambda p: ids.index(p[0]))
            if text and (only is None or i in only)]
