"""What a shot's "edit" in 05_prompts/shots.json may hold: the changes the cut makes to a take, never to its file.

The cut applies a shot's picture changes in this order: the range of the take it shows ("from", "drop"), its direction
and speed ("reverse", "speed"), its holds ("hold_s", "pingpong_s"), then "tone", then "reframe"; "dissolve_s" then
joins the finished shot to the one before it. "tone" comes after every change that picks or reorders frames, so what it
measures is what the cut shows, and before "reframe"."""
from story_shorts.project import ProjectError

# reframe: enlarge; from: use a range of another shot's take; reverse; speed; hold_s: freeze the last frame;
# pingpong_s: play back and forth; drop: cut out ranges; dissolve_s: into this shot from the previous one;
# sfx: added sounds; tone: match the light of a neighbouring shot, or bend it with a curve.
EDIT_KEYS = ("reframe", "from", "reverse", "speed", "hold_s", "pingpong_s", "drop", "dissolve_s", "sfx", "tone")
TONE_MODES = ("match_prev", "match_next", "match_both")


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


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
