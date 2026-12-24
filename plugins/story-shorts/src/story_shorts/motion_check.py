"""`story-shorts check-motion <shot>`: physics and staging checks on a shot's blocking, from the motion facts.

Blender records every frame (blender_lib/motion_facts.py, driver/measure.json); this module judges them in plain
Python, so a changed limit or a new opt-out is re-checked with no new measurement. The report goes to
qc/motion/<shot>.json and .md. `approve <shot>:driver` runs the checks again through `gate`, and a paid driver take
asks `refusal`. `check-motion` measures the blocking first when the facts on disk are missing or older than it.

The checks (CHECKS), each over every frame:

- hover: a character or prop with nothing under it and nothing holding it, outside a free flight
- gravity: a free flight that does not fall at 9.81 m/s2, or that bends in mid-air
- slide: a planted contact part that moves along its support
- contact: a contact part sunk into what it stands on
- balance: in a hold, the centre of mass outside the planted soles with nothing else to lean on (should-fix at most)
- overlap: two bodies, or a body and furniture, deeper in each other than the limit; not a thing or a character and
  whoever it is parented (or child-of) to
- rest: a prop that was at rest moves, rises or stands itself up with nothing touching it (must-fix)
- sweep: a moving set piece (a door, a lid, a drawer) goes through furniture (must-fix) or nearly does
- screen_gap: the same piece comes close to furniture as the shot camera sees it (should-fix)
- off_lens: a head turned to the lens (clay_check.lens_flag, as for the clay)

Severity is the clay checks' (share of the judged frames, and the longest run), except where the list says. A shot's
`motion_checks` in shots.json changes a limit (the LIMITS keys and "lens_deg") or leaves something out:

    {"slide_mm": 60, "skip": [{"check": "hover", "name": "balloon*", "reason": "it floats on a string"}]}

A "name" may be a pair, "ana+ben", for what is between those two alone. A "skip" without a "name" leaves out the
whole check; a reason is always needed. The limits come from one film and
are not calibrated on labelled data: they are provisional.
"""
import fnmatch
import json
import math
import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from story_shorts import clay_check, clay_geometry as geo, driver_files, folders, shot_fields
from story_shorts.characters import meant_to_look
from story_shorts.clay_check import HIGH, MEDIUM, Flag, GateResult
from story_shorts.media import FPS
from story_shorts.project import ProjectError, find_root

STEP = 1 / FPS
# the limits a shot's motion_checks may change
LIMITS = {
    "gravity_tol": 0.3,      # m/s2 either side of 9.81
    "slide_mm": 40.0,        # as the clay's skate limit; 10 mm would flag blocking that was approved
    "contact_mm": 7.0,       # how deep a contact part may sit in its support
    "hover_mm": 5.0,
    "balance_mm": 10.0,      # how far outside its soles a held body's weight may be
    "overlap_mm": 25.0,
    "clearance_mm": 20.0,    # a swinging set piece and furniture
    "screen_gap_pct": 3.0,   # the same on screen, percent of the frame's width
}
CHECKS = ("gravity", "slide", "contact", "hover", "balance", "overlap", "rest", "sweep", "screen_gap", "off_lens")
GRAVITY = 9.81
TOUCH_M = 0.007          # bodies this close hold each other up
NEAR_TOUCH_M = 0.02      # ... and this close may have pushed one another between two frames
FLIGHT_MIN_FRAMES = 4    # fewer give no parabola
FLIGHT_RESIDUAL_M = 0.03  # how far a flight's heights may be from a parabola
FLIGHT_BEND_M = 0.05     # how far a flight may stray from a straight line seen from above
FLIGHT_MOVES_M = 0.05    # less height change than this is a float, not a flight
FLIGHT_MIN_G = 1.0       # ... as is a fall this slow
HOVER_MIN_FRAMES = 6     # a shorter gap under a body is a step or a hop
SOFT_MM = 20.0           # a contact part may sink this far into a soft support (rug, bed, cushion)
_SOFT = re.compile(r"(^|_)(rug|carpet|mattress|bed|pillow|cushion|blanket|duvet)($|[_.\d])", re.IGNORECASE)
SLIDE_MIN_FRAMES = 3     # a shorter stance is a step
SLIDE_STEP_M = 0.0005    # a planted part that goes further than this from one frame to the next is moving
STEP_DOWN_M = clay_check.STEP_DOWN_M  # a contact part is planted below this height over its support
PLANTED_M = 0.012        # as motion_facts: a part this low is in the hull of the soles
REST_FRAMES = 6          # a prop this long in one place is at rest
REST_STILL_M, REST_STILL_DEG = 0.003, 1.0
REST_MOVE_M, REST_TURN_DEG = 0.01, 5.0  # further than this from where it rested is a move
MOUNT_M = 0.02           # a swinging piece this close to something on the first frame hangs on it or rests on it
# a set piece named so is what a door belongs in, not furniture it can hit
_FRAME_OF = re.compile(r"(^|_)(wall|ceiling|jamb|frame|casing|lintel|doorway|hinge|sill|trim|architrave|backdrop|sky)"
                       r"($|[_.\d])", re.IGNORECASE)
_EPS = 1e-9


# ---------------------------------------------------------------- the shot's motion_checks

def parse_limits(raw, where: str) -> tuple:
    """A shot's `motion_checks` as (limits, skips): LIMITS with its changes (and "lens_deg" when it sets one), and
    its "skip" entries as (check, name pattern or None, reason). `raw` None gives the defaults."""
    limits, skips = dict(LIMITS), []
    if raw is None:
        return limits, skips

    def bad(text: str) -> ProjectError:
        return ProjectError(f"{where}: motion_checks {text}")

    if not isinstance(raw, dict):
        raise bad("must be an object")
    for key, value in raw.items():
        if key == "skip":
            continue
        if key not in LIMITS and key != "lens_deg":
            raise bad(f'has an unknown key "{key}"; the keys are {", ".join((*LIMITS, "lens_deg", "skip"))}')
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < math.inf:
            raise bad(f'"{key}" must be a number, 0 or more')
        limits[key] = float(value)
    entries = raw.get("skip", [])
    if not isinstance(entries, list):
        raise bad('"skip" must be a list of {"check", "name", "reason"} objects')
    for n, entry in enumerate(entries, 1):
        at = f'"skip" item {n}'
        if not isinstance(entry, dict) or set(entry) - {"check", "name", "reason"}:
            raise bad(f'{at} must be an object with "check", "reason" and, optionally, "name"')
        if entry.get("check") not in CHECKS:
            raise bad(f'{at} has "check" {entry.get("check")!r}; the checks are {", ".join(CHECKS)}')
        for key in ("reason", "name"):
            text = entry.get(key)
            if (key == "reason" or key in entry) and not (isinstance(text, str) and text.strip()):
                raise bad(f'{at} needs "{key}" as text')
        skips.append((entry["check"], entry.get("name"), entry["reason"].strip()))
    return limits, skips


def settings(root, sid: str) -> tuple:
    """(limits, skips, to_camera) of shot `sid`: its motion_checks, [checks] lens_deg and to_camera."""
    row = shot_fields.shot_entry(Path(root), sid)
    limits, skips = parse_limits(row.get("motion_checks"), f"{folders.PROMPTS}/shots.json: {sid}")
    limits.setdefault("lens_deg", clay_check.lens_limit(root))
    return limits, skips, shot_fields.to_camera_ids(row)


# ---------------------------------------------------------------- the measurement, read once

class _Facts:
    """The frames of a measure.json with what several checks ask of them."""

    def __init__(self, measure: dict):
        self.rows = measure["frames"]
        self.n = len(self.rows)
        self.entities = measure.get("entities", {})
        self.pairs = [{frozenset((a, b)): d for a, b, d in row.get("pairs", [])} for row in self.rows]
        self.bodies = {name: group for group in ("chars", "props")
                       for name in dict.fromkeys(n for row in self.rows for n in row[group])}

    def kind(self, name: str) -> "str | None":
        return self.entities.get(name, {}).get("kind")

    def series(self, group: str, name: str) -> list:
        return [row[group].get(name) for row in self.rows]

    def touching(self, i: int, name: str, within: float) -> list:
        """The other entities within `within` metres of `name` on frame index `i`."""
        return [next(iter(pair - {name})) for pair, d in self.pairs[i].items() if name in pair and d <= within]

    def supported(self, i: int, hover_m: float) -> set:
        """The entities held up on frame index `i`: the set, what has something within `hover_m` under it, and
        whatever touches or hangs from one of those."""
        row = self.rows[i]
        up = {n for n, e in self.entities.items() if e.get("kind") in ("static", "mover")}
        loose = {**row["chars"], **row["props"]}
        up |= {n for n, r in loose.items() if r.get("gap") is not None and r["gap"] <= hover_m}
        links = [tuple(pair) for pair, d in self.pairs[i].items() if d <= TOUCH_M]
        links += [(n, r[key]) for n, r in loose.items() for key in ("held_by", "in_hands") if r.get(key)]
        grew = True
        while grew:
            grew = False
            for a, b in links:
                if (a in up) != (b in up):
                    up |= {a, b}
                    grew = True
        return up


def _ranges(marks: list) -> list:
    """[(first frame, last frame)] of the runs of True; None neither extends nor breaks one."""
    return [(a + 1, b + 1) for a, b, _s in geo.runs(marks, STEP)]


def _spans(ranges: list) -> str:
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)


def _level(marks: list) -> "str | None":
    """The clay checks' severity of `marks` (per frame: True flagged, False judged and fine, None not judged)."""
    flagged, judged = sum(1 for m in marks if m), sum(1 for m in marks if m is not None)
    longest = max((s for _a, _b, s in geo.runs(marks, STEP)), default=0.0)
    return clay_check.severity(flagged, judged, longest) if flagged else None


def _flag(sid: str, check: str, what: str, marks: list, text: str, fix: str, *, level: "str | None" = None,
          worst: "dict | None" = None) -> "Flag | None":
    """A flag over `marks` (per frame: True flagged, False judged and fine, None not judged), or None when there is
    nothing to say. `level` None takes `_level`; "medium" or "high" sets it. The frames go in the text."""
    ranges = _ranges(marks)
    if not ranges:
        return None
    flagged, judged = sum(1 for m in marks if m), sum(1 for m in marks if m is not None)
    longest = max(s for _a, _b, s in geo.runs(marks, STEP))
    level = level or _level(marks)
    if level is None:
        return None
    return Flag(f"{sid}:{check}:{what}", check, level, flagged / judged, longest,
                [[(a - 1) / FPS, b / FPS] for a, b in ranges], worst or {"frame": ranges[0][0]},
                f"{sid}: {text} (frames {_spans(ranges)}).", fix)


def _capped(flag: "Flag | None") -> "Flag | None":
    if flag is not None:
        flag.severity = MEDIUM
    return flag


# ---------------------------------------------------------------- hover and gravity

def _fit(zs: list, xys: list) -> tuple:
    """(g of the parabola through the heights, its worst miss, the worst miss of a straight line seen from above)."""
    import numpy as np

    t = np.arange(len(zs)) * STEP
    c = np.polyfit(t, zs, 2)
    bend = max(float(np.abs(np.polyval(np.polyfit(t, axis, 1), t) - axis).max()) for axis in np.array(xys).T)
    return -2 * float(c[0]), float(np.abs(np.polyval(c, t) - zs).max()), bend


def check_flight(f: _Facts, sid: str, limits: dict):
    """(flags, notes) of every character and prop."""
    hover_m = limits["hover_mm"] / 1000
    up = [f.supported(i, hover_m) for i in range(f.n)]
    flags, notes = [], []
    for name, group in f.bodies.items():
        rows = f.series(group, name)
        air, unknown = [], 0
        for i, r in enumerate(rows):
            if r is None:
                air.append(None)
            elif name in up[i]:
                air.append(False)
            elif r.get("gap") is None:  # nothing under it at all: off the set, or over a void
                unknown += 1
                air.append(None)
            elif group == "props" and (r.get("held_by") or r.get("in_hands")
                                       or any(f.kind(o) == "character" for o in f.touching(i, name, TOUCH_M))):
                air.append(False)  # it goes where its carrier goes: the carrier is judged
            else:
                air.append(True)
        if unknown:
            notes.append(f"hover: {name} has nothing under it on {unknown} frames, so it is not judged there")
        floats = [None if r is None else False for r in rows]
        wrong = list(floats)
        fits: list = []
        for a, b, _s in geo.runs(air, STEP):
            idx = [i for i in range(a, b + 1) if air[i]]
            moving = False
            if len(idx) >= FLIGHT_MIN_FRAMES:
                zs = [rows[i]["com"][2] for i in idx]
                g, miss, bend = _fit(zs, [rows[i]["com"][:2] for i in idx])
                falls = abs(g - GRAVITY) <= limits["gravity_tol"] + _EPS
                if falls and miss <= FLIGHT_RESIDUAL_M and bend <= FLIGHT_BEND_M:
                    continue
                moving = max(zs) - min(zs) >= FLIGHT_MOVES_M and g >= FLIGHT_MIN_G
            if moving:
                why = (f"falls at {g:.1f} m/s2" if not falls else
                       f"bends {bend * 100:.0f} cm sideways in mid-air" if bend > FLIGHT_BEND_M else
                       f"is up to {miss * 100:.0f} cm off any parabola")
                fits.append(why)
                for i in idx:
                    wrong[i] = True
            elif len(idx) >= min(HOVER_MIN_FRAMES, f.n):
                for i in idx:
                    floats[i] = True
        if any(floats):
            gaps = [rows[i]["gap"] for i, m in enumerate(floats) if m]
            span = f"{min(gaps) * 1000:.0f} to {max(gaps) * 1000:.0f} mm"
            flags.append(_flag(sid, "hover", name, floats,
                               f"{name} floats {span} over what is under it with nothing holding it",
                               f"Seat {name} on its support, give it what holds it (a parent or a child-of), or give it "
                               "a falling arc; if it is meant to float, add a motion_checks skip with the reason.",
                               worst={"gap_mm": round(max(gaps) * 1000, 1)}))
        if any(wrong):
            flags.append(_flag(sid, "gravity", name, wrong,
                               f"{name}'s free flight {', and '.join(dict.fromkeys(fits))}; a real one falls at "
                               f"{GRAVITY} m/s2 along one line",
                               f"Key {name}'s centre of mass on a parabola, z0 + v0*t - 4.905*t*t, "
                               "with x and y in a straight line."))
    return flags, notes


# ---------------------------------------------------------------- feet, balance, overlap

def check_feet(f: _Facts, sid: str, limits: dict) -> list:
    """slide and contact, from each character's contact parts."""
    flags = []
    for name in (n for n, g in f.bodies.items() if g == "chars"):
        rows = f.series("chars", name)
        slid = [None] * f.n  # the planted stretch of a part that travels too far: how bad it is
        going: set = set()   # and the frames of it in which the part moves: where to look
        sunk = [None if r is None or not r.get("parts") else False for r in rows]
        far, deep = 0.0, 0.0
        for part in dict.fromkeys(p for r in rows if r for p in r.get("parts", {})):
            run: list = []
            for i in range(f.n + 1):
                foot = rows[i].get("parts", {}).get(part) if i < f.n and rows[i] else None
                if foot and foot["gap"] is not None:
                    soft = foot["carrier"] and _SOFT.search(foot["carrier"])
                    allowed = max(limits["contact_mm"], SOFT_MM if soft else 0.0) / 1000
                    if -foot["gap"] > allowed + _EPS:
                        sunk[i], deep = True, max(deep, -foot["gap"])
                planted = bool(foot) and foot["gap"] is not None and foot["gap"] < STEP_DOWN_M \
                    and foot["place"] is not None
                if planted and (not run or run[-1][1] == foot["carrier"]):
                    run.append((i, foot["carrier"], foot["place"]))
                    continue
                if len(run) >= SLIDE_MIN_FRAMES:
                    moved = max(math.dist(run[0][2], p) for _i, _c, p in run)
                    over = moved >= limits["slide_mm"] / 1000 - _EPS
                    for j, _c, _p in run:
                        slid[j] = slid[j] or over
                    if over:
                        steps = {k for (j, _c, p), (k, _d, q) in zip(run, run[1:]) if math.dist(p, q) > SLIDE_STEP_M
                                 for k in (j, k)}
                        going |= steps or {j for j, _c, _p in run}  # a creep has no frame that stands out
                    far = max(far, moved)
                run = [(i, foot["carrier"], foot["place"])] if planted else []
        level = _level(slid)
        if level:  # judged on the whole stretch, told by the frames that move
            flags.append(_flag(sid, "slide", name, [None if m is None else i in going for i, m in enumerate(slid)],
                               f"{name}'s planted contact part slides {far * 1000:.0f} mm along what it stands on",
                               f"Hold each planted part of {name} still until it lifts, and move the body over it.",
                               level=level, worst={"slide_mm": round(far * 1000, 1)}))
        flags.append(_flag(sid, "contact", name, sunk,
                           f"{name}'s contact part sinks {deep * 1000:.0f} mm into what it stands on",
                           f"Raise {name}'s planted parts so each sole rests on its support.",
                           worst={"sink_mm": round(deep * 1000, 1)}))
    return flags


def _margin(hull: list, point: list) -> float:
    """How far `point` is inside the counter-clockwise hull (negative: outside), in metres."""
    best = math.inf
    for (ax, ay), (bx, by) in zip(hull, hull[1:] + hull[:1]):
        ex, ey = bx - ax, by - ay
        best = min(best, (ex * (point[1] - ay) - ey * (point[0] - ax)) / max(math.hypot(ex, ey), 1e-9))
    return best


def check_balance(f: _Facts, sid: str, limits: dict) -> list:
    """In a hold, the centre of mass over the soles. A body that lies or leans on anything else is not judged."""
    flags = []
    for name in (n for n, g in f.bodies.items() if g == "chars"):
        rows = f.series("chars", name)
        held = clay_check.holds([r["com"] if r else None for r in rows], STEP, clay_check.LENS_HOLD_S)
        needed = 3 if len(f.entities.get(name, {}).get("contact_parts", ())) >= 3 else 1
        marks, worst = [None] * f.n, 0.0
        for i, r in enumerate(rows):
            if not (held[i] and r and len(r.get("hull", ())) >= 3):
                continue
            planted = sum(1 for p in r["parts"].values() if p["gap"] is not None and p["gap"] <= PLANTED_M)
            leans = (r.get("body_gap") is not None and r["body_gap"] <= TOUCH_M) or any(
                not f.entities.get(o, {}).get("ground") for o in f.touching(i, name, TOUCH_M))
            if planted < needed or leans:
                continue
            outside = -_margin(r["hull"], r["com"])
            marks[i] = outside > limits["balance_mm"] / 1000 + _EPS
            if marks[i]:
                worst = max(worst, outside)
        flags.append(_capped(_flag(sid, "balance", name, marks,
                                   f"{name} holds still with its weight {worst * 100:.0f} cm outside its planted soles",
                                   f"Move {name}'s body over its feet in the hold, or give it something to lean on.",
                                   worst={"outside_mm": round(worst * 1000, 1)})))
    return flags


def check_overlap(f: _Facts, sid: str, limits: dict) -> list:
    """Every pair with a character or prop in it, but not a thing and whoever it is parented to. Nothing else in the
    blocking says a penetration is meant: a clash moves like a grip. So a meant one is declared, by the pair."""
    flags = []
    for pair in dict.fromkeys(p for pairs in f.pairs for p in pairs):
        a, b = sorted(pair, key=lambda n: (f.kind(n) not in ("character", "prop"), n))
        if f.kind(a) not in ("character", "prop"):
            continue  # a swinging piece against the set is the sweep's
        marks, deep = [None] * f.n, 0.0
        for i, row in enumerate(f.rows):
            loose = {**row["chars"], **row["props"]}
            if a not in loose:
                continue
            d = f.pairs[i].get(pair)
            held = loose[a].get("held_by") == b or (loose.get(b) or {}).get("held_by") == a
            marks[i] = d is not None and not held and -d > limits["overlap_mm"] / 1000 + _EPS
            if marks[i]:
                deep = max(deep, -d)
        fix = f"Move {a} or {b} apart, or re-block the path so they pass clear."
        kinds = {f.kind(a), f.kind(b)}
        if "character" in kinds and kinds <= {"character", "prop"}:
            fix += (" If one holds, carries or places the other, parent what is carried to what carries it (or "
                    'give it a child-of), or declare the contact on the shot in shots.json: "motion_checks": {"skip": '
                    f'[{{"check": "overlap", "name": "{a}+{b}", "reason": "who holds, carries or places whom"}}]}}')
        flags.append(_flag(sid, "overlap", f"{a}+{b}", marks,
                           f"{a} and {b} go {deep * 1000:.0f} mm into each other", fix,
                           worst={"depth_mm": round(deep * 1000, 1)}))
    return flags


# ---------------------------------------------------------------- a resting prop

def check_rest(f: _Facts, sid: str) -> list:
    """A prop that was at rest (REST_FRAMES in one place) and then moves, rises or turns back upright while no
    character, swinging piece, moving or carried prop or holder is near it."""
    flags = []
    for name in (n for n, g in f.bodies.items() if g == "props"):
        rows = f.series("props", name)

        def woken(i: int) -> bool:
            if rows[i].get("held_by") or rows[i].get("in_hands"):
                return True
            for other in f.touching(i, name, NEAR_TOUCH_M):
                if f.kind(other) in ("character", "mover"):
                    return True
                now, was = f.rows[i]["props"].get(other), f.rows[max(i - REST_FRAMES, 0)]["props"].get(other)
                if now and (now.get("held_by") or was and math.dist(now["loc"], was["loc"]) > REST_STILL_M):
                    return True
            return False

        def same(a, b, metres: float, degrees: float) -> bool:
            return math.dist(a["loc"], b["loc"]) <= metres and abs(a["tilt_deg"] - b["tilt_deg"]) <= degrees

        marks = [None if r is None else False for r in rows]
        what: list = []
        anchor, window, going = None, [], False
        for i, r in enumerate(rows):
            if r is None or woken(i):
                anchor, window, going = None, [], False
                continue
            if anchor is None:
                window = (window + [r])[-REST_FRAMES:]
                if len(window) == REST_FRAMES and all(same(window[0], w, REST_STILL_M, REST_STILL_DEG)
                                                      for w in window):
                    anchor, window = window[0], []
                continue
            if going and same(rows[i - 1], r, REST_STILL_M, REST_STILL_DEG):
                anchor, window, going = None, [r], False  # come to rest again
            elif going or not same(anchor, r, REST_MOVE_M, REST_TURN_DEG):
                going, marks[i] = True, True
                rose = r["loc"][2] - anchor["loc"][2] > REST_MOVE_M
                upright = r["tilt_deg"] < anchor["tilt_deg"] - REST_TURN_DEG
                what.append("stands itself up" if upright else "rises" if rose else "moves")
        flags.append(_flag(sid, "rest", name, marks,
                           f"{name} {' and '.join(dict.fromkeys(what))} with nothing touching it", level=HIGH,
                           fix=f"Keep {name} where it came to rest until something visibly touches it."))
    return flags


# ---------------------------------------------------------------- swinging set pieces

def check_sweep(f: _Facts, sid: str, limits: dict):
    """(flags, notes, facts): each moving set piece against the furniture, in 3D and as the camera sees it."""
    flags, notes, facts = [], [], []
    for name in dict.fromkeys(n for row in f.rows for n in row["movers"]):
        rows = f.series("movers", name)
        first = next(r for r in rows if r)
        others = list(dict.fromkeys(o for r in rows if r for o in (*r["clearance"], *r["screen_gap"])))
        mounted = [o for o in others if _FRAME_OF.search(o) or first["clearance"].get(o, math.inf) <= MOUNT_M]
        if mounted:
            notes.append(f"sweep: {name} is not judged against {', '.join(sorted(mounted))} (a wall or frame, or what "
                         "it touches on the first frame)")
        moved = [bool(r) and (r["angle_deg"] > 1 or r["shift_m"] > 0.01) for r in rows]
        near_3d, near_2d = [], []  # (distance, other)
        for other in (o for o in others if o not in mounted):
            gaps = [r["clearance"].get(other) if m else None for r, m in zip(rows, moved)]
            known = [g for g in gaps if g is not None]
            if known:
                low = min(known)
                near_3d.append((low, other))
                hit = low <= 0.001
                marks = [None if g is None else g <= (0.001 if hit else limits["clearance_mm"] / 1000) for g in gaps]
                said = "goes through" if hit else f"passes {low * 1000:.0f} mm from"
                flags.append(_flag(sid, "sweep", f"{name}+{other}", marks, f"{name} {said} {other} as it moves",
                                   f"Move {other} or the opening, or stop {name} short of it.",
                                   level=HIGH if hit else MEDIUM, worst={"clearance_mm": round(low * 1000, 1)}))
            screen = [r["screen_gap"].get(other) if m else None for r, m in zip(rows, moved)]
            known = [g for g in screen if g is not None]
            if not known:
                continue
            low, start = min(known), first["screen_gap"].get(other)
            near_2d.append((low, other, screen.index(low) + 1))
            limit = limits["screen_gap_pct"] / 100
            if low < limit and (start is None or low < start - 0.005):  # the move brings them together on screen
                marks = [None if g is None else g < limit for g in screen]
                flags.append(_flag(sid, "screen_gap", f"{name}+{other}", marks,
                                   f"{name} comes within {low:.1%} of the frame width of {other} on screen, so it can "
                                   "read as hitting it whatever the distance in depth",
                                   "Move the opening or the furniture, or the camera, so wall shows between them.",
                                   level=MEDIUM, worst={"screen_gap": round(low, 4)}))
        parts = []
        if near_3d:
            low, other = min(near_3d)
            parts.append(f"nearest furniture in 3D is {other}, {max(low, 0) * 100:.0f} cm")
        if near_2d:
            low, other, frame = min(near_2d)
            parts.append(f"smallest gap on screen is {low:.1%} of the width, to {other} on frame {frame}")
        if parts:
            facts.append(f"{name}: {'; '.join(parts)}")
    return flags, notes, facts


# ---------------------------------------------------------------- evaluate

def _gap_facts(f: _Facts) -> list:
    out = []
    for name, group in f.bodies.items():
        gaps = [r["gap"] for r in f.series(group, name) if r and r.get("gap") is not None]
        if gaps:
            out.append(f"{name}: {min(gaps) * 1000:+.0f} to {max(gaps) * 1000:+.0f} mm over what is under it")
    return out


def _off_lens(f: _Facts, sid: str, limits: dict, to_camera):
    flags, notes = [], []
    for name in (n for n, g in f.bodies.items() if g == "chars"):
        if meant_to_look(to_camera, name):
            continue
        heads = [r.get("head") if r else None for r in f.series("chars", name)]
        if not any(heads):
            notes.append(f"off_lens: {name} not measured; it has no `{name}_head` object")
            continue
        flag = clay_check.lens_flag(sid, name, heads, list(range(1, f.n + 1)), STEP, limits["lens_deg"])
        if flag is not None:
            flags.append(flag)
    return flags, notes


def not_measured(measure: dict) -> list:
    """One line for each character the shot listed that the .blend did not hold: it has no flag because nothing of it
    was looked at, not because it passed."""
    return [f"{name}: not found in the .blend, so it has no motion checks"
            for name in measure.get("cast") or {} if name not in measure["entities"]]


def evaluate(measure: dict, sid: str, limits: dict, skips: list = (), to_camera=False) -> dict:
    """{"flags" (dicts, must-fix first), "notes", "facts", "evaluated_at"} of a measure.json. `limits` must have
    "lens_deg"."""
    f = _Facts(measure)
    flags, notes = check_flight(f, sid, limits)
    flags += check_feet(f, sid, limits) + check_balance(f, sid, limits) + check_overlap(f, sid, limits)
    flags += check_rest(f, sid)
    swept, more, facts = check_sweep(f, sid, limits)
    lens, unheard = _off_lens(f, sid, limits, to_camera)
    flags, notes = flags + swept + lens, not_measured(measure) + notes + more + unheard
    kept = []
    for flag in filter(None, flags):
        names = flag.id.split(":", 2)[-1].split("+")
        called = [*names, "+".join(names), "+".join(reversed(names))]  # one of a pair, or the pair in either order
        skip = next((s for s in skips if s[0] == flag.check
                     and (s[1] is None or any(fnmatch.fnmatchcase(n.lower(), s[1].lower()) for n in called))), None)
        if skip is None:
            kept.append(flag)
        else:
            notes.append(f"{flag.check}: {' and '.join(names)} left out by motion_checks ({skip[2]})")
    kept.sort(key=lambda x: (x.severity != HIGH, x.id))
    return {"flags": [asdict(x) for x in kept], "notes": notes, "facts": facts + _gap_facts(f),
            "evaluated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


# ---------------------------------------------------------------- the facts, the report, the approval

def load_measure(root, sid: str) -> "dict | None":
    """driver/measure.json, or None when there is none; ProjectError when it cannot be read."""
    path = driver_files.driver_paths(root, sid).measure
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path.name} cannot be read ({e}); run story-shorts check-motion {sid} again") from None
    if not isinstance(data, dict) or not data.get("frames"):
        raise ProjectError(f"{path.name} has no frames; run story-shorts check-motion {sid} again")
    return data


def qc_path(root, sid: str) -> Path:
    driver_files.driver_paths(root, sid)  # checks the shot id
    return Path(root) / folders.QC / "motion" / f"{sid}.json"


def _md(sid: str, checks: dict) -> str:
    flags = checks["flags"]
    must = sum(f["severity"] == HIGH for f in flags)
    lines = [f"# Motion checks {sid}", "", f"{must} must-fix, {len(flags) - must} should-fix.", ""]
    for f in flags:
        tag = "MUST-FIX" if f["severity"] == HIGH else "SHOULD-FIX"
        lines += [f"- **{tag}** [{f['check']}] {f['message']}", f"  Fix: {f['fix']}"]
    for title, items in (("Measured:", checks["facts"]), ("Notes:", checks["notes"])):
        if items:
            lines += ["", title, ""] + [f"- {t}" for t in items]
    return "\n".join(lines) + "\n"


def report(root, sid: str) -> dict:
    """Judge the shot's motion facts as they are and write qc/motion/<sid>.json and .md; returns the checks."""
    from story_shorts.approvals import _write_json

    measure = load_measure(root, sid)
    if measure is None:
        raise ProjectError(f"{sid} has no motion facts; run story-shorts check-motion {sid}")
    limits, skips, to_camera = settings(root, sid)
    checks = evaluate(measure, sid, limits, skips, to_camera)
    path = qc_path(root, sid)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, {"version": 1, "shot": sid, "scene_fingerprint": measure.get("scene_fingerprint"),
                       "limits": limits, "checks": checks})
    path.with_suffix(".md").write_text(_md(sid, checks), encoding="utf-8", newline="\n")
    return checks


def print_checks(root, sid: str, checks: dict) -> int:
    """Print the flags and notes of `report`; returns the number of must-fix flags."""
    flags = checks["flags"]
    must = sum(f["severity"] == HIGH for f in flags)
    print(f"Motion checks {sid}: {must} must-fix, {len(flags) - must} should-fix "
          f"({qc_path(root, sid).relative_to(root).as_posix()})")
    for f in flags:
        print(f"  {'MUST-FIX' if f['severity'] == HIGH else 'should-fix'}: {f['message']}")
        print(f"    Fix: {f['fix']}")
    for note in checks["notes"]:
        print(f"  note: {note}")
    return must


def gate(root, sid: str, override: "str | None" = None) -> GateResult:
    """What the motion checks say about approving shot `sid`'s driver, judged afresh from driver/measure.json.
    Refuses on a malformed motion_checks, on facts that are not of the video's blocking, and on must-fix flags
    without `override`. A driver with no facts at all is not refused, like a clay without checks."""
    try:
        limits, skips, to_camera = settings(root, sid)
    except ProjectError as e:
        return GateResult("invalid", message=str(e), refuse=True)
    redo = f"run story-shorts driver {sid}"
    try:
        measure = load_measure(root, sid)
    except ProjectError as e:
        return GateResult("stale", message=str(e), refuse=True)
    if measure is None:
        return GateResult("none", warnings=[f"{sid}: the motion was not measured, so the motion checks did not run; "
                                            f"{redo}, or story-shorts check-motion {sid}"])
    video = (driver_files.load(root, sid) or {}).get("scene_fingerprint")
    if video and measure.get("scene_fingerprint") != video:
        return GateResult("stale", refuse=True, message=(
            f"{sid}: the motion facts are of other blocking than the driver video, which was rendered before the last "
            f"change; {redo}"))
    flags = [Flag(**f) for f in evaluate(measure, sid, limits, skips, to_camera)["flags"]]
    must = [f for f in flags if f.must_fix]
    warnings = [f"{sid}: {line}" for line in not_measured(measure)]
    warnings += [f"{f.message} {f.fix}" for f in flags if not f.must_fix]
    if must and not override:
        lines = "\n".join(f"  {f.message} {f.fix}" for f in must)
        return GateResult("fresh", flags, refuse=True, warnings=warnings, message=(
            f"{sid}:driver has {len(must)} must-fix motion flag{'s' if len(must) != 1 else ''}:\n{lines}\n"
            f"Fix the blocking and {redo}; or, only if the user decided to accept them, approve with "
            "--override <reason>"))
    return GateResult("fresh", flags, warnings=warnings, overridden=[f.id for f in must] if override else [])


def refusal(root, sid: str) -> "str | None":
    """Why a paid take of shot `sid`'s driver must wait, or None: must-fix motion flags that the driver's approval did
    not accept with an override, or facts that cannot be judged. For the command that sends the driver."""
    result = gate(root, sid)
    if result.status in ("invalid", "stale"):
        return result.message
    left = clay_check.uncovered((driver_files.load(root, sid) or {}).get("check_override"), result.flags)
    if not left:
        return None
    return (f"{sid}: {len(left)} must-fix motion flag{'s are' if len(left) != 1 else ' is'} open:\n"
            + "\n".join(f"  {f.message} {f.fix}" for f in left)
            + f"\nFix the blocking, run story-shorts driver {sid} and approve it again; or, only if the user decided "
              f"to accept them, approve {sid}:driver with --override <reason>.")


# ---------------------------------------------------------------- CLI

def register(sub) -> None:
    p = sub.add_parser("check-motion", help="Check a shot's blocking for physics and staging faults (free).")
    p.add_argument("shot", help=f"the shot id, e.g. S04 (reads {folders.BLENDER_SHOTS}/S04/S04.blend, measuring it "
                                "first in headless Blender when it changed)")


def run(args) -> int:
    from story_shorts import driver

    root = find_root()
    sid = args.shot
    settings(root, sid)  # a malformed motion_checks fails before Blender runs
    if not driver.measure_is_current(root, sid):
        print(f"Measuring {sid}'s motion in Blender ...", flush=True)
        driver.run_measure(root, sid)
    checks = report(root, sid)
    must = print_checks(root, sid, checks)
    for line in checks["facts"]:
        print(f"  {line}")
    video = (driver_files.load(root, sid) or {}).get("scene_fingerprint")
    if video and load_measure(root, sid).get("scene_fingerprint") != video:
        print(f"The driver video was rendered from older blocking; run story-shorts driver {sid}.")
    return 1 if must else 0
