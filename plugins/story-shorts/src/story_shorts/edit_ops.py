"""What a shot's "edit" in 05_prompts/shots.json may hold: the changes the cut makes to a take, never to its file.

The cut applies a shot's picture changes in this order: the range of the take it shows ("from" or the take's head and
trim, then "drop"), its direction and speed ("reverse", "speed"), what it adds at the end ("pingpong_s", then
"hold_s"), then "tone", then "reframe"; "dissolve_s" then joins the finished shot to the one before it. "tone" comes
after every change that picks or reorders frames, so what it measures is what the cut shows, and before "reframe".

Times in "from", "drop", "sfx" "in_s"/"out_s" and a shot's "beats" are seconds of the take (of the sound file, for an
"sfx" that names one); "sfx" "at_s" is seconds into the shot as the cut shows it, like a narration line's "offset_s".
`plan` says which frame of the take each frame of the shot shows, `shot_s` maps a take's second to the shot's, for
whatever was measured or planned on the take, and `planned_row` gives a shot that is not cut yet the same timeline."""
import math
import re
from pathlib import PurePosixPath
from typing import NamedTuple

from story_shorts import folders
from story_shorts.media import FPS
from story_shorts.project import ProjectError
from story_shorts.shotfile import SHOT_ID

# reframe: enlarge; from: use a range of another shot's take; reverse; speed; hold_s: freeze the last frame;
# pingpong_s: play back and forth; drop: cut out ranges; dissolve_s: into this shot from the previous one;
# sfx: added sounds; tone: match the light of a neighbouring shot, or bend it with a curve.
EDIT_KEYS = ("reframe", "from", "reverse", "speed", "hold_s", "pingpong_s", "drop", "dissolve_s", "sfx", "tone")
TONE_MODES = ("match_prev", "match_next", "match_both")
RETIMING = ("from", "drop", "reverse", "speed", "hold_s", "pingpong_s")  # these change which frames a shot shows
FROM_KEYS = ("shot", "take", "start_s", "end_s")
SFX_KEYS = ("shot", "take", "file", "in_s", "out_s", "at_s", "gain_db", "under_narration")
SFX_EXAMPLE = ('[{"shot": "S03", "in_s": 1.0, "out_s": 1.6, "at_s": 0.5, "gain_db": -6}] or [{"file": '
               f'"{folders.EDIT}/sfx/door_v1.wav", "at_s": 0.5}}] ("take", "gain_db" and "under_narration" are optional, '
               'and with a "file" so are "in_s" and "out_s")')


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _source(entry, keys, where: str, what: str, example: str) -> None:
    """Refuse an entry that is not an object of `keys` naming a shot (and optionally one of its takes)."""
    if not (isinstance(entry, dict) and set(entry) <= set(keys)
            and isinstance(entry.get("shot"), str) and re.fullmatch(SHOT_ID, entry["shot"])
            and (entry.get("take") is None
                 or (isinstance(entry["take"], str) and re.fullmatch(r"T\d+", entry["take"])))):
        raise ProjectError(f"{where}: {what} must be like {example}")


def _span(start, end) -> bool:
    return _number(start) and _number(end) and 0 <= start < end


def check_edit(edit: dict, where: str) -> None:
    """Refuse a malformed "from", "reverse", "speed", "hold_s", "pingpong_s", "drop", "dissolve_s" or "sfx" of a shot's
    "edit" ("reframe" and "tone" have their own checks); `where` starts the message. A null value is unset."""
    if edit.get("from") is not None:
        example = '{"shot": "S02", "start_s": 1.0, "end_s": 2.5} (and optionally "take": "T02")'
        _source(edit["from"], FROM_KEYS, where, '"from"', example)
        if not _span(edit["from"].get("start_s"), edit["from"].get("end_s")):
            raise ProjectError(f'{where}: "from" must be like {example}, with 0 <= "start_s" < "end_s" in seconds')
    if edit.get("reverse") is not None and not isinstance(edit["reverse"], bool):
        raise ProjectError(f'{where}: "reverse" must be true or false')
    for key in ("speed", "hold_s", "pingpong_s", "dissolve_s"):
        if edit.get(key) is not None and not (_number(edit[key]) and edit[key] > 0):
            raise ProjectError(f'{where}: "{key}" must be a number above 0')
    drop = edit.get("drop")
    if drop is not None:
        if not (isinstance(drop, list) and drop and all(
                isinstance(d, list) and len(d) == 2 and _span(*d) for d in drop)):
            raise ProjectError(f'{where}: "drop" must be a list of [start_s, end_s] ranges of the take, '
                               "such as [[2.0, 3.0]]")
        ordered = sorted(drop)
        for a, b in zip(ordered, ordered[1:]):
            if b[0] < a[1]:
                raise ProjectError(f'{where}: "drop" ranges {a} and {b} overlap; make them one range')
    sfx = edit.get("sfx")
    if sfx is None:
        return
    if not isinstance(sfx, list):
        raise ProjectError(f'{where}: "sfx" must be a list like {SFX_EXAMPLE}')
    for entry in sfx:
        check_sfx(entry, where)


def check_sfx(entry, where: str) -> None:
    """Refuse a malformed "sfx" entry: a range of a shot's take, or a sound "file" of the film (whole, or a range)."""
    if isinstance(entry, dict) and entry.get("file") is not None:
        if entry.get("shot") is not None or entry.get("take") is not None:
            raise ProjectError(f'{where}: an "sfx" entry names both a "file" and a take ("shot", "take"); give one of '
                               "the two")
        start = entry.get("in_s") or 0
        ok = (set(entry) <= set(SFX_KEYS) and isinstance(entry["file"], str) and bool(entry["file"].strip())
              and _number(start) and start >= 0
              and (entry.get("out_s") is None or _span(start, entry["out_s"])))
    else:
        _source(entry, SFX_KEYS, where, '"sfx"', SFX_EXAMPLE)
        ok = _span(entry.get("in_s"), entry.get("out_s"))
    if not (ok and _number(entry.get("at_s"))
            and (entry.get("gain_db") is None or _number(entry["gain_db"]))
            and isinstance(entry.get("under_narration", False), bool)):
        raise ProjectError(f'{where}: "sfx" must be a list like {SFX_EXAMPLE}, with 0 <= "in_s" < "out_s" in seconds')


def retimes(edit: dict) -> bool:
    """True when the shot's "edit" changes which frames of a take it shows, or how many."""
    return any(edit.get(key) not in (None, False) for key in RETIMING)


def frame_range(start_s: float, end_s: float, fps: float = FPS) -> tuple:
    """(first, end): the frames k (at k/fps s) with start_s <= k/fps < end_s, the rule of a take's head and trim. A cut
    counts a take at 24 fps (media.trim_filter); another `fps` is for a reader of the frames the take stores."""
    return math.ceil(start_s * fps - 1e-6), math.ceil(end_s * fps - 1e-6)


def take_range(total: int, trim: "float | None", head: "float | None", fps: float = FPS) -> tuple:
    """(first, end): the frames a take of `total` frames shows as its own shot, from its row's "head" to its "trim"."""
    first = frame_range(0, head, fps)[1] if head else 0  # the first frame at or after the head time
    return first, min(frame_range(0, trim, fps)[1], total) if trim else total


class Plan(NamedTuple):
    """Which frames of a take a shot shows (`plan`)."""
    frames: list   # the take's frames (0-based) after "drop" and "reverse"
    reverse: bool
    length: int    # how many frames "speed" makes of them
    tail: list     # which of those `length` frames "pingpong_s" and "hold_s" add at the end

    @property
    def slow(self) -> bool:
        """True when the speed change needs frames the take does not have."""
        return self.length > len(self.frames)

    def spread(self) -> list:
        """Where in `frames` each of the `length` frames sits (a fraction is between two); the first and last stay."""
        n = len(self.frames)
        if self.length == 1 or n == 1:
            return [0.0] * self.length
        return [j * (n - 1) / (self.length - 1) for j in range(self.length)]

    def picks(self) -> list:
        """The index into `frames` of the frame nearest each of the `length` frames."""
        return [int(x + 0.5) for x in self.spread()]

    def positions(self) -> list:
        """The take frame every frame of the shot shows; a fraction is a frame interpolated between two."""
        at = []
        for x in (self.spread() if self.slow else self.picks()):
            i = int(x + 1e-9)
            f = x - i
            at.append(self.frames[i] + f * (self.frames[i + 1] - self.frames[i]) if f > 1e-6 else self.frames[i])
        return at + [at[i] for i in self.tail]


def plan(first: int, end: int, edit: dict) -> Plan:
    """The Plan of a shot whose range is the take's frames first..end-1. "pingpong_s" plays back from the last frame
    (and forth again, if it is longer than the shot); "hold_s" then freezes the frame the shot ends on."""
    frames = list(range(first, end))
    for start_s, end_s in edit.get("drop") or []:
        a, b = frame_range(start_s, end_s)
        frames = [k for k in frames if not a <= k < b]
    reverse = bool(edit.get("reverse"))
    if reverse:
        frames.reverse()
    if not frames:
        return Plan([], reverse, 0, [])
    length = max(1, int(len(frames) / (edit.get("speed") or 1) + 0.5))
    period = max(2 * (length - 1), 1)
    back = [(length - 1 + k) % period for k in range(1, int((edit.get("pingpong_s") or 0) * FPS + 0.5) + 1)]
    tail = [i if i < length else period - i for i in back]
    tail += [tail[-1] if tail else length - 1] * int((edit.get("hold_s") or 0) * FPS + 0.5)
    return Plan(frames, reverse, length, tail)


def planned_row(edit: dict, dur_s: float) -> "dict | None":
    """The edit-list row a shot is planned to give before the cut makes it: the frames of its "from" range, else of its
    `dur_s` planned seconds, with its "edit". None when neither says which frames of a take it shows."""
    source = edit.get("from")
    if source:
        first, end = frame_range(source["start_s"], source["end_s"])
    elif dur_s:
        first, end = frame_range(0, dur_s)
    else:
        return None
    p = plan(first, end, edit)
    return {"range": [first, end], "frames": p.length + len(p.tail), "edit": edit}


def shot_s(row: dict, take_s: float) -> "float | None":
    """The second of the edit-list row `row`, as the cut shows it, at which the take's second `take_s` first appears;
    None when the shot leaves that moment out. The very end of the shot's range counts as its last frame. The shot
    starts at row["start_frame"] / 24 in the cut."""
    if "range" in row:
        p = plan(*row["range"], row.get("edit") or {})
        if not p.length:  # "drop" leaves no frame of the range, such as of a shot's planned length
            return None
        positions, step = p.positions(), max(1.0, len(p.frames) / p.length)
    else:
        first = row.get("first_frame", 0)
        positions, step = range(first, first + row["frames"]), 1.0
    want = int(take_s * FPS + 1e-6)  # the take frame on screen at take_s
    end = row["range"][1] if "range" in row else row.get("first_frame", 0) + row["frames"]
    want -= want == end
    k = min(range(len(positions)), key=lambda i: abs(positions[i] - want))
    return k / FPS if abs(positions[k] - want) <= step / 2 + 1e-6 else None


def total_frames(rows: list) -> int:
    """How many frames the edit list's cut has: a dissolve makes a shot start before the one before it ends."""
    return rows[-1]["start_frame"] + rows[-1]["frames"]


def records(edit: dict, p: Plan, first: int, end: int, source: "dict | None" = None) -> list:
    """What the edit list says of the edits that pick and reorder a shot's frames, one {"op": ...} each, in the order
    they apply. `source` is the "from" entry with the take that was used."""
    out = [{"op": "from", **source}] if source else []
    if edit.get("drop"):
        out.append({"op": "drop", "ranges": edit["drop"], "frames": end - first - len(p.frames)})
    if p.reverse:
        out.append({"op": "reverse"})
    if p.length != len(p.frames):
        out.append({"op": "speed", "speed": edit["speed"], "frames_in": len(p.frames), "frames_out": p.length,
                    "interpolated": p.slow})
    pingpong = int((edit.get("pingpong_s") or 0) * FPS + 0.5)
    for op, frames in (("pingpong", pingpong), ("hold", len(p.tail) - pingpong)):
        if frames:
            out.append({"op": op, "frames": frames})
    return out


def describe(op: dict) -> str:
    """One record of the edit list as `cut` prints it."""
    kind = op["op"]
    if kind == "from":
        return f"from {op['shot']} {op['take']} {op['start_s']:g}-{op['end_s']:g}s"
    if kind == "drop":
        ranges = ", ".join(f"{a:g}-{b:g}s" for a, b in op["ranges"])
        return f"drop {ranges} ({op['frames']} frames)"
    if kind == "reverse":
        return "reverse (its sound is silent)"
    if kind == "speed":
        how = ", interpolated" if op["interpolated"] else ""
        return f"speed {op['speed']:g}x ({op['frames_in']} -> {op['frames_out']} frames{how})"
    if kind in ("pingpong", "hold"):
        return f"{kind} +{op['frames']} frames"
    if kind == "dissolve":
        return f"dissolve {op['frames']} frames from {op['with']}"
    under = ", under narration" if op["under_narration"] else ""
    if "file" in op:
        return (f"sfx {PurePosixPath(op['file']).name} {op['in_s']:.2f}-{op['out_s']:.2f}s at {op['at_s']:.2f}s, "
                f"{op['gain_db']:g} dB{under}, its hit at {op['hit_at_s']:.3f}s")
    return (f"sfx {op['shot']} {op['take']} {op['in_s']:g}-{op['out_s']:g}s at {op['at_s']:g}s, "
            f"{op['gain_db']:g} dB{under}")


def curve_points(points, where: str = "tone") -> tuple:
    """(in values, out values) of a tone curve [[in, out], ...] in L* (0 to 100), with [0, 0] and [100, 100] added
    where the curve does not reach them. ProjectError unless the ins rise and the outs never fall."""
    bad = (f'{where}: "tone" {{"curve": [[in, out], ...]}} takes pairs of L* values from 0 to 100, the "in" values '
           'rising and the "out" values never falling (the curve starts at [0, 0] and ends at [100, 100] unless it '
           "says otherwise)")
    if not (isinstance(points, list) and points and all(
            isinstance(p, list) and len(p) == 2 and all(_number(v) and 0 <= v <= 100 for v in p) for p in points)):
        raise ProjectError(bad)
    full = [list(p) for p in points]
    if full[0][0] > 0:
        full.insert(0, [0, 0])
    if full[-1][0] < 100:
        full.append([100, 100])
    xs, ys = [p[0] for p in full], [p[1] for p in full]
    if any(b <= a for a, b in zip(xs, xs[1:])) or any(b < a for a, b in zip(ys, ys[1:])):
        raise ProjectError(bad)
    return xs, ys


def check_tone(value, where: str) -> None:
    """Refuse a malformed "tone"; `where` starts the message."""
    if isinstance(value, str) and value in TONE_MODES:
        return
    if isinstance(value, dict) and list(value) == ["curve"]:
        curve_points(value["curve"], where)
        return
    raise ProjectError(f'{where}: "tone" is {value!r}; expected {", ".join(map(repr, TONE_MODES))} or '
                       '{"curve": [[in, out], ...]}')


def tone_at_join(a: dict, b: dict) -> bool:
    """True when a "tone" changes either side of the cut between the edit-list rows `a` and `b`: the end of a
    (match_next, match_both or a curve) or the start of b (match_prev, match_both or a curve)."""
    end, start = (a.get("edit") or {}).get("tone"), (b.get("edit") or {}).get("tone")
    return (end is not None and end != "match_prev") or (start is not None and start != "match_next")
