"""`story-shorts check-clay <shot>`: checks on what the clay shows, from the measurement `clay` took.

Blender records raw facts for every drawing of the clay (the boxes, heights and depths of the characters, from
`blender_lib/clay_measure.py`). `clay` stores them in `qc/clay/<shot>.json`, bound to the sha256 of the clay mp4.
The checks here run in plain Python on those facts and the shot's `clay_checks` in shots.json, so a changed
intent is re-checked with no new render. The approval gate runs them again and never trusts a stored result.
`off_lens` needs no `clay_checks`: it judges every head unless the shot's `to_camera` says the look is meant.

A drawing is one measured row: every odd frame on twos, every frame with `--ones`. Runs are counted in seconds
(drawings times the step over the frame rate), so ones and twos behave the same.

The numbers below come from one film and are not calibrated on labelled data. They are provisional: change a
constant to tune a check.
"""
import fnmatch
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from story_shorts import clay_geometry as geo
from story_shorts import clay_values
from story_shorts import folders
from story_shorts import shot_fields
from story_shorts.characters import meant_to_look
from story_shorts.project import DEFAULT_CHECKS, ProjectError, find_root, load_config

# share of a character's box inside the frame below which a drawing is not judged: a figure mostly off-screen
# cannot be compared
MIN_SEEN = 0.5
SIZE_SLACK = 0.05  # ears, hops and box noise
FACING_TOL_DEG = 25  # how far a character may turn from the planned facing (the issue's figure)
FACING_BIN_DEG = 22.5  # half-width of a facing label
FACING_TURN_DEG = 90.0  # readings further than this from their median say "turns between X and Y", not one facing
MUST_SHARE = 0.25  # share of judged drawings that makes a flag must-fix
MUST_RUN_S = 0.5  # a flagged run this long is must-fix
SHOULD_RUN_S = 0.25  # a flagged run this long is should-fix
DEPTH_GAP_M = 0.5  # two set objects closer in depth than this are not told apart by depth (the issue's example)
DEPTH_RATIO_MIN = 1.25  # 0.6 m apart at 20 m looks the same
OVERLAP_MIN = 0.15  # overlap area over the smaller box
TOUCH_MARGIN = 0.01  # frame fraction
MIN_DRAWINGS = 3  # a pair must hold on at least this many drawings
TRAVEL_BODY_LENGTHS = 1.0  # the subject travels when it moves this many body lengths
SUBJECT_MOVE_MIN = 0.25  # frame widths the subject must cross on screen
SUBJECT_SCALE_MIN = 1.4  # approaching or leaving the lens reads as travel
OBJECT_MOVE_MIN = 0.10  # frame widths a set object must cross for the travel to read
REVEAL_CHANGE = 0.20  # what moving objects hide of a still set piece grows or shrinks by more than this share of the piece (#41) ...
REVEAL_FRAME_SHARE = 0.02  # ... or this share of the frame, whichever is less: a big floor is judged by the frame
REVEAL_MIN_SHARE = 0.002  # of the frame, at least: about 21 x 21 px at 640 x 360; a smaller patch draws no new geometry
# What a mover uncovers away from itself (more than clay_ids.FAR_SHARE of the frame's long side from its own pixels)
# and along a newly shown edge (within clay_ids.EDGE_SHARE of a boundary) is reported from REVEAL_MIN_SHARE of the
# frame, as a note that is not calibrated: it never makes a flag, changes the exit code or the approval gate.
# A low step is a still piece standing on the ground that is taller than a painted line and lower than anything built
# to be seen as solid: above LOW_STEP_MIN_M (a flat floor object has no height) and up to LOW_STEP_MAX_M (a sill, a
# mat edge, a kerb, a low platform; a restyle draws a lower one as a flat line and a higher one as a solid either way,
# but one in between as a step that grows when something beside it moves).
LOW_STEP_MIN_M = 0.005
LOW_STEP_MAX_M = 0.08
LOW_STEP_REST_M = 0.02  # it stands on the ground when its bottom is within this of the ground's top
LOW_STEP_NEAR_M = 0.05  # "beside": its world box is this close (or closer) to the space a mover sweeps
# Every count threshold on the object-id pass is a share of the id frame, never a pixel count: the pass is drawn at
# 640 px on the long side at most and a small film is drawn whole, so a pixel count would judge a different share of
# the frame per film. A test fails on any module constant here or in clay_ids whose name ends in the pixel suffix.
_REF_FRAME_AREA = 640 * 360  # the frame the provisional shares below were first counted at
LOW_STEP_MIN_SHARE = 12 / _REF_FRAME_AREA  # it shows on a drawing when this share of the frame is its pixels, shown or covered (12 px at 640 x 360)
OBJ_STATIC_M = 0.02  # a set object is steady when no corner moves more than this (the Blender side's STATIC_EPS_M)
ENTRY_LIFT_M = 0.03  # a contact part coming into the frame more than this above its support ("a few cm") is flagged
ENTRY_LIFT_MUST_M = 0.08  # ... must-fix from this height, but only for a whole part (ENTRY_FULL_SEEN)
ENTRY_FULL_SEEN = 0.9  # share of the part's own box inside the frame at entry that counts as a whole part
FOOT_MIN_SHARE = 12 / _REF_FRAME_AREA  # a contact part is in frame when this share of the frame is its pixels in the id pass (3 x 4 px at 640 x 360)
STEP_UP_M = 0.008  # a contact part is airborne above this height over its support ...
STEP_DOWN_M = 0.004  # ... and has landed below this (the gap stops a chatter around one line)
STEP_WINDOW_S = 1.0  # steps are counted in a window of this length
MAX_STEPS_PER_S = 4  # for two contact parts, about 2 to 3 a second is a walk and more than this reads as a scurry
SINK_M = 0.015  # a contact part whose sole is lower than this under the surface it stands on has sunk into it
SKATE_M = 0.04  # a planted part (landed, in frame) that moves this far over its support in one stance is skating ...
SKATE_MIN_DRAWINGS = 3  # ... judged over a stance of at least this many drawings (a shorter one is a step, not a stance)
FLOOR_SHARE = 0.1  # the fallback floor (a part with nothing under it) is the median of this share of the lowest soles
TIGHT_SHARE = 0.85  # the ask is tight when it is above this share of the true ratio (stage-5 warning)
# touching or overlapping elements should differ by this much (the skills' rule); MIN_ROLE_GAP is only the floor
# check_spec enforces
CRAFT_GAP = 0.12
# the same rule for a colour-coded film: the measured edge threshold (0.14 gives no Canny edge, 0.15 a full one)
CRAFT_GAP_COLOUR = 0.15

# A look into the lens (`off_lens`), for the clay and for a driver. Judged where a look is most likely to be copied into
# the take: while the head holds its place, and at the end of the shot. A long look is flagged wherever it is.
LENS_HOLD_S = 0.5  # a head that keeps its place this long is a hold
HOLD_SPEED_M_S = 0.05  # ... keeping its place: slower than this
LENS_END_S = 1.5  # the last seconds of the shot
LENS_RUN_S = 1.0  # facing the lens this long is must-fix wherever it happens

VERSION = 1
FPS = 24
HIGH, MEDIUM = "high", "medium"  # must-fix and should-fix
_EPS = 1e-9


# ---------------------------------------------------------------- intents

# How a character's contact with the ground can be unlike walking, one row per mode: the feet checks it turns off.
# The size, facing and depth measures always keep the character. A new mode is a new row; its key joins INTENT_KEYS.
CONTACT_MODES = {
    "glide": ("slide",),                 # skates, a sled, a crawl: the contact parts travel along the surface
    "float": ("slide", "sink", "lift"),  # a ghost, a hover: no surface to rest on, so no slide, sink or entry lift
}
FEET_CHECKS = ("slide", "sink", "lift")  # what a mode may turn off

# the keys a shot's clay_checks may carry; a new kind of intent joins this table
INTENT_KEYS = ("sizes", "exclude", "facing", "depth") + tuple(CONTACT_MODES)


def _bad(where: str, text: str) -> ProjectError:
    return ProjectError(f"{where}: clay_checks {text}")


def _name(value, where: str, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _bad(where, f"{what} must be a character folder name (a non-empty string), not {value!r}")
    return value.strip().lower()


def parse_intents(raw, where: str) -> dict:
    """The shot's `clay_checks` block, checked and normalised (names lower-case); ProjectError on a malformed one.
    `raw` None gives the empty intents. `where` names the shot in the message.

    sizes: [{"bigger": "chaser", "than": "mira", "min_ratio": 1.3, "nearer": false}]
    exclude: ["mira_cup*"]  (object-name globs the measurement leaves out)
    facing: {"mira": "profile_right", "chaser": {"face": "profile_right", "tolerance_deg": 30, "from_s": 0, "to_s": 4.5}}
        (a label, a number of degrees, or an object; the window is in shot seconds)
    depth: {"subject": "mira", "travel": true}  (both optional: the character that travels, default the one that
        moves furthest; travel says the beat is travel or passing, which makes the depth findings must-fix)
    glide: ["mira", "chaser_foot_*"]  (a character folder name, meaning all its contact parts, or globs over contact
        part names, that slide on purpose: skates, a sled, a crawl; turns off the slide flag only)
    float: ["ghost"]  (the same names, for a character that rests on nothing: a ghost, a hover; turns off the slide,
        sink and entry-lift flags). The modes are CONTACT_MODES; the size, facing and depth checks keep the character,
        and, unlike `exclude`, these are read at `check-clay` with no new render."""
    out: dict = {"sizes": [], "exclude": [], "facing": {}, "depth": {"subject": None, "travel": False},
                 **{mode: [] for mode in CONTACT_MODES}}
    if raw is None:
        return out
    if not isinstance(raw, dict):
        raise _bad(where, f"must be an object, not {type(raw).__name__}")
    for key in raw:
        if key not in INTENT_KEYS:
            raise _bad(where, f'has an unknown key "{key}"; the keys are {", ".join(INTENT_KEYS)}')
    sizes = raw.get("sizes", [])
    if not isinstance(sizes, list):
        raise _bad(where, '"sizes" must be a list of {"bigger", "than", "min_ratio"} objects')
    for n, entry in enumerate(sizes, 1):
        if not isinstance(entry, dict):
            raise _bad(where, f'"sizes" item {n} must be an object with "bigger", "than" and "min_ratio"')
        for key in entry:
            if key not in ("bigger", "than", "min_ratio", "nearer"):
                raise _bad(where, f'"sizes" item {n} has an unknown key "{key}"; use bigger, than, min_ratio, nearer')
        for key in ("bigger", "than", "min_ratio"):
            if key not in entry:
                raise _bad(where, f'"sizes" item {n} has no "{key}"')
        bigger = _name(entry["bigger"], where, f'"sizes" item {n} "bigger"')
        than = _name(entry["than"], where, f'"sizes" item {n} "than"')
        if bigger == than:
            raise _bad(where, f'"sizes" item {n} compares {bigger} with itself')
        ratio = entry["min_ratio"]
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not math.isfinite(ratio) or ratio <= 1:
            raise _bad(where, f'"sizes" item {n} has "min_ratio" {ratio!r}; it must be a number above 1')
        nearer = entry.get("nearer", False)
        if not isinstance(nearer, bool):
            raise _bad(where, f'"sizes" item {n} has "nearer" {nearer!r}; it must be true or false')
        out["sizes"].append({"bigger": bigger, "than": than, "min_ratio": float(ratio), "nearer": nearer})
    exclude = raw.get("exclude", [])
    if not isinstance(exclude, list) or not all(isinstance(g, str) and g.strip() for g in exclude):
        raise _bad(where, '"exclude" must be a list of object-name globs, for example ["mira_cup*"]')
    out["exclude"] = [g.strip() for g in exclude]
    for mode in CONTACT_MODES:
        names = raw.get(mode, [])
        if not isinstance(names, list) or not all(isinstance(g, str) and g.strip() for g in names):
            raise _bad(where, f'"{mode}" must be a list of character names or contact-part globs, '
                              f'for example ["mira", "chaser_foot_*"]')
        out[mode] = [g.strip().lower() for g in names]
    out["facing"] = _parse_facing(raw.get("facing", {}), where)
    out["depth"] = _parse_depth(raw.get("depth", {}), where)
    return out


def intent_character_names(intents: dict) -> list:
    """Every character name the intents name (sizes, facing, depth subject, and the bare names of each contact
    mode; a glob names no character), lower-case, once each, in order. A new intent that names characters is
    added here, so the prompts check that they are in the shot comes with it."""
    named = [n for e in intents.get("sizes", []) for n in (e["bigger"], e["than"])]
    named += list(intents.get("facing", {}))
    subject = (intents.get("depth") or {}).get("subject")
    named += [subject] if isinstance(subject, str) else []
    for mode in CONTACT_MODES:
        named += [n for n in intents.get(mode, []) if not any(c in n for c in "*?[")]
    return list(dict.fromkeys(n.lower() for n in named))


def _modes(intents: dict, name: str, part: str) -> list:
    """The contact modes that name a character's contact part: the mode lists the character, or a glob matches the
    part's name."""
    return [mode for mode in CONTACT_MODES
            if any(g == name.lower() or fnmatch.fnmatchcase(part.lower(), g) for g in intents.get(mode, []))]


def _declared(intents: dict, name: str, part: str) -> set:
    """The feet checks (FEET_CHECKS) that the intents turn off for one contact part of a character."""
    return {c for mode in _modes(intents, name, part) for c in CONTACT_MODES[mode]}


def _parse_depth(raw, where: str) -> dict:
    """{"subject": name (lower-case) or None, "travel": bool}."""
    if not isinstance(raw, dict):
        raise _bad(where, '"depth" must be an object like {"subject": "mira", "travel": true}')
    for k in raw:
        if k not in ("subject", "travel"):
            raise _bad(where, f'"depth" has an unknown key "{k}"; use subject, travel')
    subject = raw.get("subject")
    if subject is not None:
        subject = _name(subject, where, '"depth" "subject"')
    travel = raw.get("travel", False)
    if not isinstance(travel, bool):
        raise _bad(where, f'"depth" has "travel" {travel!r}; it must be true or false')
    return {"subject": subject, "travel": travel}


def _parse_facing(raw, where: str) -> dict:
    """{name: {"face": degrees, "plan": the label or None, "tolerance_deg", "from_s", "to_s"}} (names lower-case)."""
    labels = ", ".join(geo.FACING_TARGETS)
    if not isinstance(raw, dict):
        raise _bad(where, '"facing" must be an object of character name to a label, degrees or '
                          '{"face", "tolerance_deg", "from_s", "to_s"}')
    out: dict = {}
    for key, value in raw.items():
        name = _name(key, where, '"facing" key')
        spec = value if isinstance(value, dict) else {"face": value}
        for k in spec:
            if k not in ("face", "tolerance_deg", "from_s", "to_s"):
                raise _bad(where, f'"facing" {name} has an unknown key "{k}"; use face, tolerance_deg, from_s, to_s')
        if "face" not in spec:
            raise _bad(where, f'"facing" {name} has no "face"')
        face = geo.facing_target(spec["face"])
        if face is None:
            raise _bad(where, f'"facing" {name} has "face" {spec["face"]!r}; use a label ({labels}) or degrees')
        tol = spec.get("tolerance_deg", FACING_TOL_DEG)
        if isinstance(tol, bool) or not isinstance(tol, (int, float)) or not 5 <= tol <= 90:
            raise _bad(where, f'"facing" {name} has "tolerance_deg" {tol!r}; it must be a number from 5 to 90')
        window = {}
        for k in ("from_s", "to_s"):
            v = spec.get(k)
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                                  or v < 0):
                raise _bad(where, f'"facing" {name} has "{k}" {v!r}; it must be a number of seconds, 0 or more')
            window[k] = None if v is None else float(v)
        if None not in window.values() and window["from_s"] >= window["to_s"]:
            raise _bad(where, f'"facing" {name} has "from_s" {window["from_s"]:g} not before "to_s" {window["to_s"]:g}')
        plan = None
        if isinstance(spec["face"], str):
            key = spec["face"].strip().lower().replace(" ", "_").replace("-", "_")
            plan = key if key in geo.FACING_TARGETS else None
        out[name] = {"face": face, "plan": plan, "tolerance_deg": float(tol), **window}
    return out


def _where(sid: str) -> str:
    return f"{folders.PROMPTS}/shots.json: {sid}"


def shot_intents_raw(root, sid: str):
    """The shot's raw `clay_checks` from shots.json, None when it has none."""
    from story_shorts.check_clip import _spec

    for shot in _spec(Path(root)).get("shots", []):
        if isinstance(shot, dict) and shot.get("id") == sid:
            return shot.get("clay_checks")
    return None


def shot_intents(root, sid: str) -> "dict | None":
    """The shot's parsed intents, None when it has no `clay_checks`; ProjectError when they are malformed."""
    raw = shot_intents_raw(root, sid)
    return None if raw is None else parse_intents(raw, _where(sid))


# ---------------------------------------------------------------- flags and severity

@dataclass
class Flag:
    id: str  # stable: "<shot>:<check>:<what>"; --override lists these
    check: str  # "size", ...
    severity: str  # "high" (must-fix) or "medium" (should-fix)
    share: float  # flagged drawings over judged ones
    longest_run_s: float
    ranges_s: list  # [[from_s, to_s], ...] of the flagged runs
    worst: dict  # the worst drawing: {"i", "t", ...}
    message: str
    fix: str = ""

    @property
    def must_fix(self) -> bool:
        return self.severity == HIGH


def severity(flagged: int, judged: int, longest_run_s: float) -> "str | None":
    """"high" (must-fix) when at least MUST_SHARE of the judged drawings are flagged or the longest flagged run is
    at least MUST_RUN_S; "medium" (should-fix) when the longest run is at least SHOULD_RUN_S; None otherwise
    (isolated drawings are counted in the table only)."""
    if flagged <= 0 or judged <= 0:
        return None
    if flagged / judged >= MUST_SHARE - _EPS or longest_run_s >= MUST_RUN_S - _EPS:
        return HIGH
    if longest_run_s >= SHOULD_RUN_S - _EPS:
        return MEDIUM
    return None


def _t(d: dict, step_s: float, i: int, frame_start: int) -> float:
    if isinstance(d.get("t"), (int, float)):
        return float(d["t"])
    if isinstance(d.get("frame"), (int, float)):
        return (d["frame"] - frame_start) / FPS
    return i * step_s


def _breaks(drawings: list) -> list:
    return [i for i in range(1, len(drawings)) if drawings[i].get("camera") != drawings[i - 1].get("camera")]


def run_stats(flags: list, m: dict, step_s: float) -> dict:
    """Counts for a per-drawing check. `flags` is True/False/None per drawing (None: not judged)."""
    drawings = m.get("drawings", [])
    fs = int(m.get("frame_start", 1))
    found = geo.runs(flags, step_s, _breaks(drawings))
    ranges = [[_t(drawings[a], step_s, a, fs), _t(drawings[b], step_s, b, fs) + step_s] for a, b, _s in found]
    longest = max((s for _a, _b, s in found), default=0.0)
    longest_range = ranges[max(range(len(found)), key=lambda k: found[k][2])] if found else None
    return {"flagged": sum(1 for f in flags if f), "judged": sum(1 for f in flags if f is not None),
            "longest_s": longest, "ranges": ranges, "longest_range": longest_range}


def _fmt_range(r) -> str:
    return f"{r[0]:.1f} s to {r[1]:.1f} s"


def _lower(d: dict) -> dict:
    return {str(k).lower(): v for k, v in (d or {}).items()}


def _judgeable(c) -> bool:
    return (isinstance(c, dict) and c.get("visible", True) and not c.get("behind") and c.get("box") is not None
            and (c.get("seen") or 0) >= MIN_SEEN - _EPS and (c.get("h") or 0) > 0)


def _unmeasured(m: dict, name: str) -> bool:
    info = _lower(m.get("characters")).get(name)
    if isinstance(info, dict):
        return bool(info.get("unmeasured"))
    return not any(name in _lower(d.get("chars")) for d in m.get("drawings", []))


def _never_visible(m: dict, name: str) -> bool:
    return not any(_lower(d.get("chars")).get(name, {}).get("visible", False) for d in m.get("drawings", []))


def _one_or_range(stat: dict, digits: int) -> str:
    """'0.16' when the range is one number at this precision, else '0.12-0.16'."""
    lo, hi = f"{stat['min']:.{digits}f}", f"{stat['max']:.{digits}f}"
    return lo if lo == hi else f"{lo}-{hi}"


def _stat(values: list) -> "dict | None":
    values = [v for v in values if isinstance(v, (int, float))]
    if not values:
        return None
    return {"min": min(values), "median": geo.median(values), "max": max(values)}


# ---------------------------------------------------------------- the size check (#22)

def _not_in_cast(m: dict, name: str) -> bool:
    """True when the measurement's cast does not list `name` at all (it was not asked for), as opposed to listed and
    not found in the .blend. A measurement with no cast record cannot tell, so it says False."""
    chars = m.get("characters")
    return isinstance(chars, dict) and name not in _lower(chars)


def _unmeasured_flag(sid: str, name: str, check: str, m: "dict | None" = None) -> Flag:
    """A character named in clay_checks that was not measured. Two causes, told apart: not in the shot's cast, or in
    the cast but not found in the .blend. The id carries the check that asked first; `evaluate_flags` keeps one
    flag per character."""
    if m is not None and _not_in_cast(m, name):
        text = f"{sid}: {name} is named in clay_checks but is not in the shot's cast, so it was not measured."
        fix = (f"List every character of the shot, {name} among them, in its \"characters\" list in shots.json (a "
               f"list replaces the names read from the shot's text) and check that {folders.CHARACTERS}/{name}/ "
               f"has images; then run story-shorts clay {sid} again. Or take {name} out of clay_checks.")
    else:
        text = f"{sid}: {name} is named in clay_checks but not found in the .blend."
        fix = (f"Name its collection exactly like the character folder (an object `{name}_root`, or objects named "
               f"`{name}_...`, also work): append its own collection with append_collection and rename "
               f"the appended collection to {name} in the shot script.")
    return Flag(f"{sid}:{check}:unmeasured:{name}", check, HIGH, 1.0, 0.0, [], {}, text, fix)


def _invisible_flag(sid: str, name: str, check: str) -> Flag:
    return Flag(f"{sid}:{check}:invisible:{name}", check, MEDIUM, 1.0, 0.0, [], {},
                f"{sid}: {name} is found in the .blend but is never visible on any drawing.",
                f"Check that {name} is in frame and not hidden for render, or take it out of clay_checks.")


def check_size(m: dict, intents: dict, ctx: dict):
    """Each `sizes` entry: the bigger character's box height over the other's, per drawing, against `min_ratio`."""
    sid, step_s = ctx["sid"], ctx["step_s"]
    heights = _lower(ctx.get("heights"))
    drawings = m.get("drawings", [])
    flags: list = []
    notes: list = []
    facts: list = []
    reported: set = set()
    for entry in intents["sizes"]:
        big, small, ask = entry["bigger"], entry["than"], entry["min_ratio"]
        missing = False
        for name in (big, small):
            if _unmeasured(m, name):
                missing = True
                if name not in reported:
                    reported.add(name)
                    flags.append(_unmeasured_flag(sid, name, "size", m))
            elif _never_visible(m, name):
                missing = True
                if name not in reported:
                    reported.add(name)
                    flags.append(_invisible_flag(sid, name, "size"))
        if missing:
            continue
        marks: list = []
        ratios: list = []  # (i, ratio)
        depth_ratios: list = []
        for i, d in enumerate(drawings):
            chars = _lower(d.get("chars"))
            a, b = chars.get(big), chars.get(small)
            if not (_judgeable(a) and _judgeable(b)):
                marks.append(None)
                continue
            ratio = a["h"] / b["h"]
            ratios.append((i, ratio))
            marks.append(ratio < ask * (1 - SIZE_SLACK))
            if (a.get("depth_m") or 0) > 0 and (b.get("depth_m") or 0) > 0:
                depth_ratios.append(a["depth_m"] / b["depth_m"])
        if not ratios:
            notes.append(f"size {big} over {small}: not judged; they are never both in frame and seen at once")
            flags.append(Flag(f"{sid}:size:notjudged:{big}>{small}", "size", MEDIUM, 1.0, 0.0, [], {},
                              f"{sid}: the plan's size of {big} over {small} was declared but not judged: they are "
                              "never both in frame and at least half seen on the same drawing.",
                              "Fix the framing, or take the size out of clay_checks."))
            continue
        stats = run_stats(marks, m, step_s)
        values = [r for _i, r in ratios]
        lo, mid, hi = min(values), geo.median(values), max(values)
        skipped = len(drawings) - len(ratios)
        if skipped:
            notes.append(f"size {big} over {small}: {skipped} of {len(drawings)} drawings not judged "
                         "(one of them behind the camera, unseen or mostly out of frame)")
        facts.append(f"{big} reads {mid:.2f} times {small}'s height")
        level = severity(stats["flagged"], stats["judged"], stats["longest_s"])
        if level is None:
            continue
        wi, wr = min(ratios, key=lambda p: p[1])
        fs = int(m.get("frame_start", 1))
        worst = {"i": wi, "t": _t(drawings[wi], step_s, wi, fs), "ratio": round(wr, 3)}
        true_big, true_small = heights.get(big), heights.get(small)
        if f"{lo:.2f}" != f"{hi:.2f}":
            spread = f"{lo:.2f} to {hi:.2f} times {small}'s height, {mid:.2f} at the median"
        else:
            spread = f"{mid:.2f} times {small}'s height"
        text = (f"{sid}: {big} reads {spread}, and the "
                f"plan asks for at least {ask:g}. It is under the ask on {stats['flagged']} of {stats['judged']} "
                f"drawings ({_fmt_range(stats['longest_range'])}).")
        depth = geo.median(depth_ratios)
        infeasible = False
        if true_big and true_small:
            true = true_big / true_small
            infeasible = ask > true * (1 + SIZE_SLACK)
            text += f" The true heights ({true_big:g} cm and {true_small:g} cm) give {true:.2f} at equal distance"
            text += (f"; here {big} is {depth:.2f} times {small}'s distance from the camera." if depth else ".")
            if infeasible:
                text += " The ask is above the true ratio."
        elif depth:
            text += f" Here {big} is {depth:.2f} times {small}'s distance from the camera."
        if infeasible:
            fix = (f"The clay cannot reach the ask at equal distance; the plan or the ask must change first "
                   f"(let {big} stand nearer the camera than {small}, or ask for less).")
        else:
            fix = (f"{big} is too far or its pose too low: move it nearer or change the pose, without breaking "
                   f'the "never nearer than its subject" rule.')
        flags.append(Flag(f"{sid}:size:{big}>{small}", "size", level, stats["flagged"] / stats["judged"],
                          stats["longest_s"], stats["ranges"], worst, text, fix))
    return flags, notes, facts


# ---------------------------------------------------------------- the facing check (#23)

def _words(label: str) -> str:
    return label.replace("_", " ")


def _plan_words(plan: dict) -> str:
    return _words(plan["plan"]) if plan.get("plan") else f"{plan['face']:g} degrees"


def _facing_phrase(deg: float) -> str:
    """`back (median 180 deg)`, or `about 60 deg (median, between two named directions)` when no label fits."""
    label = geo.facing_label(deg, FACING_BIN_DEG)
    if label == "unknown":
        return f"about {deg:.0f} deg (median, between two named directions)"
    return f"{_words(label)} (median {deg:.0f} deg)"


def _facing_label_word(deg: float) -> str:
    label = geo.facing_label(deg, FACING_BIN_DEG)
    return f"{deg:.0f} deg" if label == "unknown" else _words(label)


def _not_judged_flag(sid: str, name: str, check: str, plan: dict, drawings: list, step_s: float, fs: int,
                     m: dict) -> Flag:
    """A declared facing that judged no drawing: said, not passed quietly."""
    seen = [d for d in drawings
            if isinstance(_lower(d.get("chars")).get(name), dict) and _lower(d["chars"])[name].get("visible")
            and (_lower(d["chars"])[name].get("seen") or 0) >= MIN_SEEN - _EPS]
    if not seen:
        why = f"{name} is never at least half in frame"
    elif not any((plan["from_s"] is None or _t(d, step_s, i, fs) >= plan["from_s"] - _EPS)
                 and (plan["to_s"] is None or _t(d, step_s, i, fs) < plan["to_s"] - _EPS)
                 for i, d in enumerate(drawings) if d in seen):
        why = "the from_s / to_s window holds no drawing of it (it is outside the shot or nobody is in frame)"
    else:
        why = "no drawing has an angle for it (the camera is nearly overhead or its facing source nearly vertical)"
    return Flag(f"{sid}:{check}:notjudged:{name}", check, MEDIUM, 1.0, 0.0, [], {},
                f"{sid}: the plan's {check} for {name} was declared but not judged: {why}.",
                "Fix the cause (the window, the framing or the facing source), or take it out of clay_checks.")


def check_facing(m: dict, intents: dict, ctx: dict):
    """Each `facing` entry: the character's body angle against the camera on every drawing in its window. Every
    measured character also gets a fact line, with or without an intent."""
    sid, step_s = ctx["sid"], ctx["step_s"]
    drawings = m.get("drawings", [])
    fs = int(m.get("frame_start", 1))
    plans = intents.get("facing") or {}
    flags: list = []
    notes: list = []
    facts: list = []
    names: list = []
    for d in drawings:
        for n in _lower(d.get("chars")):
            if n not in names:
                names.append(n)
    for n in plans:
        if n not in names:
            names.append(n)
    for name in names:
        plan = plans.get(name)
        if plan and _unmeasured(m, name):
            flags.append(_unmeasured_flag(sid, name, "facing", m))
            continue
        if plan and _never_visible(m, name):
            flags.append(_invisible_flag(sid, name, "facing"))
            continue
        marks: list = []
        angles: list = []  # (i, degrees) of the drawings in the window
        unknown = 0
        for i, d in enumerate(drawings):
            c = _lower(d.get("chars")).get(name)
            if not (isinstance(c, dict) and c.get("visible") and (c.get("seen") or 0) >= MIN_SEEN - _EPS):
                marks.append(None)
                continue
            deg = c.get("facing_deg")
            if deg is None:
                unknown += "facing_deg" in c
                marks.append(None)
                continue
            t = _t(d, step_s, i, fs)
            inside = not plan or ((plan["from_s"] is None or t >= plan["from_s"] - _EPS)
                                  and (plan["to_s"] is None or t < plan["to_s"] - _EPS))
            if not inside:
                marks.append(None)
                continue
            angles.append((i, deg))
            marks.append(abs(geo.ang_diff(deg, plan["face"])) > plan["tolerance_deg"] if plan else None)
        info = _lower(m.get("characters")).get(name)
        no_source = isinstance(info, dict) and "facing_source" in info and info["facing_source"] is None
        if unknown and no_source and not angles:
            notes.append(f"facing {name}: not measured; no {name}_facing, {name}_body or {name}_root object, "
                         "and no parentless object in its collection")
        elif unknown:
            notes.append(f"facing {name}: {unknown} of {len(drawings)} drawings have no angle "
                         "(the camera is nearly overhead or the facing source nearly vertical)")
        stat = geo.angle_stats([deg for _i, deg in angles])
        if stat is None:
            if plan:
                flags.append(_not_judged_flag(sid, name, "facing", plan, drawings, step_s, fs, m))
            continue
        if stat["spread"] > FACING_TURN_DEG:
            facts.append(f"{name} turns between {_facing_label_word(stat['min'])} and "
                         f"{_facing_label_word(stat['max'])} (readings from {stat['min']:.0f} to {stat['max']:.0f} deg)")
        else:
            either = f", within {stat['spread']:.0f} deg either side" if stat["spread"] >= 1 else ""
            facts.append(f"{name} faces {_facing_phrase(stat['median'])}{either}")
        if not plan:
            continue
        stats = run_stats(marks, m, step_s)
        level = severity(stats["flagged"], stats["judged"], stats["longest_s"])
        if level is None:
            continue
        wi, wd = max(angles, key=lambda p: abs(geo.ang_diff(p[1], plan["face"])))
        worst = {"i": wi, "t": _t(drawings[wi], step_s, wi, fs), "deg": round(wd, 1),
                 "off_deg": round(abs(geo.ang_diff(wd, plan["face"])), 1)}
        text = (f"{sid}: {name} faces {_facing_phrase(stat['median'])} and the plan "
                f"says {_plan_words(plan)}. It is more than {plan['tolerance_deg']:g} degrees off on "
                f"{stats['flagged']} of {stats['judged']} drawings ({_fmt_range(stats['longest_range'])}).")
        fix = (f"Turn {name}'s body (or its `{name}_facing` empty) to face {_plan_words(plan)} (about "
               f"{plan['face']:g} degrees; 0 faces the camera, 90 is profile facing screen right), and render again.")
        flags.append(Flag(f"{sid}:facing:{name}", "facing", level, stats["flagged"] / stats["judged"],
                          stats["longest_s"], stats["ranges"], worst, text, fix))
    return flags, notes, facts


# ---------------------------------------------------------------- the depth checks (#24): same_grey and travel

def _worlds(m: dict, name: str) -> list:
    """[(drawing index, [x, y, z] in metres)] of the character on the drawings that have its world position."""
    out = []
    for i, d in enumerate(m.get("drawings", [])):
        w = _lower(d.get("chars")).get(name, {}).get("world")
        if isinstance(w, (list, tuple)) and len(w) >= 2:
            out.append((i, w))
    return out


def _net_move(worlds: list) -> float:
    """The most the character's ground position is from where it started, in metres."""
    if not worlds:
        return 0.0
    x0, y0 = worlds[0][1][0], worlds[0][1][1]
    return max(math.hypot(w[0] - x0, w[1] - y0) for _i, w in worlds)


def _subject(m: dict, intents: dict, sid: str):
    """`(name, flags, why)`: the character the depth checks follow. `depth.subject` when the intent names one,
    otherwise the measured character with the largest net move. `name` is None with a flag (named but not found
    in the .blend, or never visible) or a `why` note (nothing to follow)."""
    named = (intents.get("depth") or {}).get("subject")
    if named:
        if _unmeasured(m, named):
            where = "is not in the shot's cast" if _not_in_cast(m, named) else "is not found in the .blend"
            return None, [_unmeasured_flag(sid, named, "depth", m)], f"the subject {named} {where}"
        if _never_visible(m, named):
            return None, [_invisible_flag(sid, named, "depth")], f"the subject {named} is never visible"
        return named, [], None
    names: list = []
    for d in m.get("drawings", []):
        for n in _lower(d.get("chars")):
            if n not in names:
                names.append(n)
    best = None
    for n in names:
        if _unmeasured(m, n) or _never_visible(m, n):
            continue
        move = _net_move(_worlds(m, n))
        if best is None or move > best[1] + _EPS:
            best = (n, move)
    if best is None:
        return None, [], "there is no measured character to follow"
    return best[0], [], None


def _masses(m: dict) -> dict:
    """{name: set_objects entry} of the set objects that are masses and kept in the per-drawing samples."""
    return {n: v for n, v in (m.get("set_objects") or {}).items()
            if isinstance(v, dict) and v.get("kind") == "mass" and v.get("sampled", True) is not False}


def _pair_marks(m: dict, subject: str, a: str, b: str):
    """Per drawing: True when the masses `a` and `b` overlap on screen, sit at clearly different depths and the
    subject touches one of them; False when both are on screen and it does not hold; None when one is not on
    screen. Also the (near, far) depth-range centres of every drawing where it holds."""
    marks: list = []
    holding: list = []  # (i, overlap, near_centre, far_centre, near_name)
    for i, d in enumerate(m.get("drawings", [])):
        row = d.get("set") or {}
        sa, sb = row.get(a), row.get(b)
        if not all(isinstance(s, dict) and not s.get("behind") and s.get("box") is not None
                   and isinstance(s.get("depth_range"), (list, tuple)) for s in (sa, sb)):
            marks.append(None)
            continue
        ca, cb = sum(sa["depth_range"]) / 2, sum(sb["depth_range"]) / 2
        (near, nc, nr), (far, fc, fr) = sorted([(a, ca, sa["depth_range"]), (b, cb, sb["depth_range"])],
                                              key=lambda t: t[1])
        overlap = geo.box_overlap(sa["box"], sb["box"])
        gap = fr[0] - nr[1]  # near of the farther minus far of the nearer
        ok = overlap >= OVERLAP_MIN - _EPS and gap > DEPTH_GAP_M and nc > 0 and fc / nc >= DEPTH_RATIO_MIN - _EPS
        if ok:
            c = _lower(d.get("chars")).get(subject)
            sbox = c.get("box") if isinstance(c, dict) and c.get("visible", True) and not c.get("behind") else None
            ok = sbox is not None and (geo.box_touch(sbox, sa["box"], TOUCH_MARGIN)
                                       or geo.box_touch(sbox, sb["box"], TOUCH_MARGIN))
        marks.append(ok)
        if ok:
            holding.append((i, overlap, nc, fc, near))
    return marks, holding


def check_same_grey(m: dict, intents: dict, ctx: dict):
    """Pairs of set masses with the same grey (closer than the roles' minimum gap) that overlap on screen at clearly
    different depths while the subject touches one of them: they read as one flat shape. Should-fix, or must-fix
    when the shot's `depth.travel` is true and the run is long enough to be must-fix."""
    sid, step_s = ctx["sid"], ctx["step_s"]
    subject, flags, _why = _subject(m, intents, sid)
    notes: list = []
    masses = _masses(m)
    if subject is None or len(masses) < 2:
        return flags, notes, []
    travel = bool((intents.get("depth") or {}).get("travel"))
    names = sorted(masses)
    drawings = m.get("drawings", [])
    fs = int(m.get("frame_start", 1))
    for ai, a in enumerate(names):
        for b in names[ai + 1:]:
            ga, gb = masses[a].get("grey"), masses[b].get("grey")
            if not (isinstance(ga, (int, float)) and isinstance(gb, (int, float))):
                continue
            if abs(ga - gb) >= clay_values.MIN_ROLE_GAP - 1e-9:
                continue
            marks, holding = _pair_marks(m, subject, a, b)
            if len(holding) < MIN_DRAWINGS:
                continue
            stats = run_stats(marks, m, step_s)
            level = severity(stats["flagged"], stats["judged"], stats["longest_s"])
            if level is None:
                continue
            level = HIGH if travel and level == HIGH else MEDIUM
            wi, wo, _nc, _fc, wnear = max(holding, key=lambda h: h[1])
            nears = [h[2] for h in holding]
            fars = [h[3] for h in holding]
            near_name = a if wnear == a else b
            ra, rb = masses[a].get("role", ""), masses[b].get("role", "")
            ca, cb = masses[a].get("colour"), masses[b].get("colour")
            if ra == rb:
                colour = ca or cb
                same = f"share one colour (role {ra}, {colour})" if colour else f"share one grey (role {ra})"
            elif ca or cb:
                same = (f"have almost the same brightness (role {ra} {ca or format(ga, 'g')}, "
                        f"role {rb} {cb or format(gb, 'g')})")
            else:
                same = f"have almost the same grey (role {ra} {ga:g}, role {rb} {gb:g})"
            gap = CRAFT_GAP_COLOUR if clay_values.is_colour_film(ctx.get("spec") or {}) else CRAFT_GAP
            noun = "colour" if ca or cb else "grey"
            worst = {"i": wi, "t": _t(drawings[wi], step_s, wi, fs), "overlap": round(wo, 2)}
            text = (f"{sid}: {a} and {b} {same} and overlap on {stats['flagged']} drawings "
                    f"({_fmt_range(stats['longest_range'])}) at depths {geo.median(nears):.1f} m and "
                    f"{geo.median(fars):.1f} m, with the subject ({subject}) touching one. "
                    "They read as one flat shape.")
            fix = (f"Give the nearer one ({near_name}) its own role and {noun} in clay-values.json, at least "
                   f"{gap:g} from every other role it overlaps (the tool's own floor is "
                   f"{clay_values.MIN_ROLE_GAP:g}). A new role makes the other shots' approved clay stale.")
            flags.append(Flag(f"{sid}:same_grey:{a}+{b}", "same_grey", level, stats["flagged"] / stats["judged"],
                              stats["longest_s"], stats["ranges"], worst, text, fix))
    return flags, notes, []


def _segments(drawings: list) -> list:
    """Runs of drawing indexes with one camera: a camera cut ends a segment."""
    cuts = [0] + _breaks(drawings) + [len(drawings)]
    return [list(range(a, b)) for a, b in zip(cuts, cuts[1:]) if b > a]


def _centre_x(box) -> float:
    return (box[0] + box[2]) / 2


def check_travel(m: dict, intents: dict, ctx: dict):
    """When the subject travels (it moves at least TRAVEL_BODY_LENGTHS body lengths), the travel has to read on
    screen: the subject crosses SUBJECT_MOVE_MIN of the frame width, or grows or shrinks SUBJECT_SCALE_MIN times,
    or a set mass crosses OBJECT_MOVE_MIN of it. Sums break at a camera cut. Should-fix, or must-fix when the
    shot's `depth.travel` is true."""
    sid, step_s = ctx["sid"], ctx["step_s"]
    drawings = m.get("drawings", [])
    subject, _flags, why = _subject(m, intents, sid)
    declared = any((intents.get("depth") or {}).values())  # a skipped check is only worth a note when asked for
    if subject is None:
        return [], [f"travel: skipped; {why}"] if declared else [], []
    worlds = _worlds(m, subject)
    moved = _net_move(worlds)
    exts = (_lower(drawings[i].get("chars")).get(subject, {}).get("ext_m") for i, _w in worlds)
    lengths = [max(e) for e in exts if isinstance(e, (list, tuple)) and e]
    body = geo.median(lengths) or 0.0
    if body <= 0 or moved < TRAVEL_BODY_LENGTHS * body - _EPS:
        said = f"{moved:.1f} m" + (f", {moved / body:.1f} body lengths" if body > 0 else "")
        return [], [f"travel: skipped; {subject} does not travel (it moves {said})"] if declared else [], []
    facts = [f"{subject} travels {moved:.1f} m ({moved / body:.1f} body lengths)"]
    travel = bool((intents.get("depth") or {}).get("travel"))
    best_sub, best_scale, best_obj = 0.0, 1.0, 0.0
    for seg in _segments(drawings):
        xs, hs = [], []
        for i in seg:
            c = _lower(drawings[i].get("chars")).get(subject)
            if isinstance(c, dict) and c.get("visible", True) and not c.get("behind") and c.get("box") is not None \
                    and (c.get("seen") or 0) >= MIN_SEEN - _EPS and (c.get("h") or 0) > 0:
                xs.append(_centre_x(c["box"]))
                hs.append(c["h"])
        if xs:
            best_sub = max(best_sub, max(xs) - min(xs))
            best_scale = max(best_scale, max(hs) / min(hs))
    masses = _masses(m)
    for name in masses:
        for seg in _segments(drawings):
            xs = []
            for i in seg:
                r = (drawings[i].get("set") or {}).get(name)
                if isinstance(r, dict) and not r.get("behind") and r.get("box") is not None \
                        and (r.get("seen") or 0) > 0:  # a mass wider than the frame still streams past
                    xs.append(_centre_x(r["box"]))
            if len(xs) >= MIN_DRAWINGS:
                best_obj = max(best_obj, max(xs) - min(xs))
    if best_sub >= SUBJECT_MOVE_MIN - _EPS or best_scale >= SUBJECT_SCALE_MIN - _EPS \
            or best_obj >= OBJECT_MOVE_MIN - _EPS:
        return [], [], facts
    stay = (f"{sid}: {subject} travels {moved:.1f} m ({moved / body:.1f} body lengths) but stays within "
            f"{best_sub:.2f} of the frame width")
    if masses:
        text = (f"{stay}, and no set object moves more than {best_obj:.2f} of the frame width. "
                "The travel will not read.")
        fix = "Add separate masses at several depths along the path."
    else:
        text = (f"{stay}, and there are no separate set objects to measure. The travel will not read.")
        fix = "Build masses (a log, rocks, a treeline) as separate objects at several depths along the path."
    end = _t(drawings[-1], step_s, len(drawings) - 1, int(m.get("frame_start", 1))) + step_s if drawings else 0.0
    flag = Flag(f"{sid}:travel", "travel", HIGH if travel else MEDIUM, 1.0, end, [[0.0, end]],
                {"moved_m": round(moved, 2), "subject_range": round(best_sub, 3), "scale": round(best_scale, 2),
                 "set_range": round(best_obj, 3)}, text, fix)
    return [flag], [], facts


# ---------------------------------------------------------------- the reveal check (#41)

def _is_ground(v) -> bool:
    """Whether a set_objects entry is a floor (or a flat wide object), whether or not it moves. An old report has no
    `ground` flag and says it in its kind."""
    if not isinstance(v, dict):
        return False
    return bool(v["ground"]) if "ground" in v else v.get("kind") == "ground"


def _still_pieces(m: dict) -> dict:
    """{name: set_objects entry} of the set pieces that stand still (no bound_box corner travels more than
    OBJ_STATIC_M) and are a mass or ground; a backdrop is a cover, never a reveal. An old report that does not say
    how far the corners travel has none."""
    out = {}
    for n, v in (m.get("set_objects") or {}).items():
        if not isinstance(v, dict) or v.get("kind") not in ("mass", "ground") or v.get("sampled", True) is False:
            continue
        steady = v.get("corners_moved_m")
        if isinstance(steady, (int, float)) and steady <= OBJ_STATIC_M + _EPS:
            out[n] = v
    return out


def _count(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _cover_row(d: dict, name: str):
    """The measured row of a still piece on a drawing: (`held_px`, `vis_px`, {mover: pixels it covers}, {mover:
    pixels it uncovers}), or None when the pass counted no pixel of the piece there or the file has no held pass
    (an older file, which has no `held_px`)."""
    row = (d.get("cover") or {}).get(name)
    if not isinstance(row, dict) or _count(row.get("held_px")) is None or _count(row.get("vis_px")) is None:
        return None
    by, unc = ({k: v for k, v in (row.get(f) or {}).items() if _count(v)} for f in ("by", "unc"))
    return row["held_px"], row["vis_px"], by, unc


def _min_px(m: dict, share: float):
    """The pixels that make `share` of the id frame, at least 1; None when the measure has no frame size (a file
    from before the visible-area pass)."""
    size = m.get("vis_size")
    if not (isinstance(size, (list, tuple)) and len(size) == 2 and all(_count(v) for v in size)):
        return None
    return max(1, math.ceil(share * size[0] * size[1] - 1e-9))


def _shown_px(row) -> float:
    """The pixels of a piece that show on a drawing, or would show with the movers at their first pose (the larger
    of the two passes). A file from before the held pass has the full count and what the movers cover of it."""
    if not isinstance(row, dict) or _count(row.get("vis_px")) is None:
        return 0
    held = _count(row.get("held_px"))
    if held is None:
        held = row["vis_px"] + sum(v for v in (row.get("by") or {}).values() if _count(v))
    return max(row["vis_px"], held)


def _reveal_flag(m: dict, name: str, area: float, step_s: float, sid: str):
    drawings = m.get("drawings", [])
    fs = int(m.get("frame_start", 1))
    marks: list = [None] * len(drawings)
    changes: dict = {}  # drawing -> (pixels covered, pixels uncovered)
    for i, d in enumerate(drawings):
        got = _cover_row(d, name)
        if got is None:
            continue
        held, _vis, by, unc = got
        changes[i] = (sum(by.values()), sum(unc.values()))
        need = max(REVEAL_MIN_SHARE * area, min(REVEAL_CHANGE * held, REVEAL_FRAME_SHARE * area))
        marks[i] = abs(changes[i][0] - changes[i][1]) >= need - _EPS
    stats = run_stats(marks, m, step_s)
    level = severity(stats["flagged"], stats["judged"], stats["longest_s"])
    if level is None:
        return None
    first, last, _s = max(geo.runs(marks, step_s, _breaks(drawings)), key=lambda r: r[2])
    total: dict = {}
    for i in range(first, last + 1):
        got = _cover_row(drawings[i], name)
        for part in (got[2:] if got else ()):
            for mover, px in part.items():
                total[mover] = total.get(mover, 0) + px
    movers = sorted(total, key=lambda k: (-total[k], k))
    marked = [i for i, f in enumerate(marks) if f]
    wi = max(marked, key=lambda i: (abs(changes[i][0] - changes[i][1]), -i))
    cov, unc = changes[wi]
    t = _t(drawings[wi], step_s, wi, fs)
    text = (f"{sid}: {name} stands still, but at {t:.1f} s what {', '.join(movers[:3])} hides of it differs from the "
            f"same view with every moving object at its first pose: {cov / area:.1%} of the frame covered and "
            f"{unc / area:.1%} uncovered, so it shows {abs(cov - unc) / area:.1%} of the frame "
            f"{'less' if cov > unc else 'more'}. A restyle draws what a moving object uncovers as new geometry, so it can "
            "come back as a step, a ledge or a thicker edge.")
    fix = (f"Place or time {movers[0]} so that it hides none of {name} on the first drawn frames and uncovers none "
           f"later, or build {name} so it shows the same with or without {movers[0]} in front (an opening's floor "
           "level with the floor on both sides, with the same pattern). If the cover is meant, give "
           f"{name}'s rule \"measure\": false in clay-values.json.")
    worst = {"i": wi, "t": t, "covered_px": int(cov), "uncovered_px": int(unc)}
    return Flag(f"{sid}:reveal:{name}", "reveal", level, stats["flagged"] / stats["judged"], stats["longest_s"],
                stats["ranges"], worst, text, fix)


def _apart_notes(m: dict, pieces: dict, area: float) -> list:
    """One note per still piece that a mover uncovers REVEAL_MIN_SHARE of the frame or more of away from itself, or
    along a newly shown edge (the `far` and `edge` counts of the pass), on the drawing where it is most. Information
    only: the numbers are not calibrated on labelled takes, so no flag is made from them. A file without the counts
    says nothing."""
    notes = []
    for name in sorted(pieces):
        best = None  # (far total, edge total, how many movers, the mover with most) on the drawing where it is most
        for d in m.get("drawings", []):
            row = (d.get("cover") or {}).get(name)
            if not isinstance(row, dict):
                continue
            far, edge = ({k: v for k, v in (row.get(f) or {}).items() if _count(v)} for f in ("far", "edge"))
            tot = (sum(far.values()), sum(edge.values()))
            if max(tot) >= REVEAL_MIN_SHARE * area - _EPS and (best is None or max(tot) > max(best[:2])):
                mover = max(far or edge, key=lambda k: ((far or edge)[k], k))
                best = (*tot, len(set(far) | set(edge)), mover)
        if best:
            far_px, edge_px, n_movers, mover = best
            who = f"{mover} uncovers" if n_movers == 1 else f"{n_movers} movers (most: {mover}) uncover"
            notes.append(f"reveal (not calibrated): {who} {far_px / area:.1%} of the frame of {name} away "
                         f"from itself, {edge_px / area:.1%} along an edge. It is not a flag yet.")
    return notes


def _box_gap(a, b) -> float:
    """The distance between two world boxes [x0, y0, z0, x1, y1, z1]; 0 when they touch or overlap."""
    return math.sqrt(sum(max(0.0, b[k] - a[k + 3], a[k] - b[k + 3]) ** 2 for k in range(3)))


def _world_box(v):
    box = v.get("world_box") if isinstance(v, dict) else None
    return box if isinstance(box, (list, tuple)) and len(box) == 6 and all(_count(x) is not None for x in box) else None


def _step_flags(m: dict, pieces: dict, step_s: float, sid: str) -> list:
    """A still piece standing on the ground that is LOW_STEP_MIN_M to LOW_STEP_MAX_M high, whose world box comes
    within LOW_STEP_NEAR_M of the space a moving set object sweeps, and that shows on the drawings: a restyle
    redraws a low step beside something that moves as a step that grows (a raised sill beside a door that opens
    looks the same on every frame in the clay and still comes back taller). Should-fix: it is a risk, not a measured
    change. The ground is the lowest top of the still ground pieces (a floor that moves is never the reference), or the
    lowest bottom of the masses."""
    boxes = {n: _world_box(v) for n, v in pieces.items()}
    boxes = {n: b for n, b in boxes.items() if b is not None}
    swept = {n: b for n, v in (m.get("set_objects") or {}).items()
             if isinstance(v, dict) and v.get("kind") == "moving" and (b := _world_box(v)) is not None}
    if not boxes or not swept:
        return []
    tops = [b[5] for n, b in boxes.items() if _is_ground(pieces[n])]
    ground = min(tops) if tops else min(b[2] for b in boxes.values())
    drawings = m.get("drawings", [])
    flags = []
    for name, box in sorted(boxes.items()):
        height = box[5] - ground
        if not (LOW_STEP_MIN_M - _EPS <= height <= LOW_STEP_MAX_M + _EPS) or box[2] > ground + LOW_STEP_REST_M + _EPS:
            continue
        gap, mover = min((_box_gap(box, b), n) for n, b in swept.items())
        if gap > LOW_STEP_NEAR_M + _EPS:
            continue
        marks = []
        need = _min_px(m, LOW_STEP_MIN_SHARE)
        for d in drawings:
            row = (d.get("cover") or {}).get(name)
            marks.append(need is not None and _shown_px(row) >= need)
        stats = run_stats(marks, m, step_s)
        if severity(stats["flagged"], stats["judged"], stats["longest_s"]) is None:
            continue
        text = (f"{sid}: {name} is a low step ({height * 100:.1f} cm high) {gap * 100:.0f} cm from where {mover} "
                "moves. A restyle can redraw a low step beside something that moves as a step that grows.")
        fix = (f"Make {name} level with the floor around it (no height, no front face), or keep {mover} clear of it. "
               f"If it has to stand, name its height in the restyle prompt as the same from the first frame to the "
               f"last. If the step is meant, give {name}'s rule \"measure\": false in clay-values.json.")
        flags.append(Flag(f"{sid}:reveal:step:{name}", "reveal", MEDIUM, stats["flagged"] / stats["judged"],
                          stats["longest_s"], stats["ranges"],
                          {"height_cm": round(height * 100, 1), "gap_cm": round(gap * 100, 1), "mover": mover},
                          text, fix))
    return flags


def check_reveal(m: dict, intents: dict, ctx: dict):
    """A still set piece that a moving set object covers or uncovers (a floor under a door that swings, a lid, a
    curtain or a cart; a box a door hides at first), or a low step beside a moving object. The restyle draws what a
    moving object uncovers as new geometry, so it can come back as a step. It is judged on every drawing, whatever
    the camera does: the pass renders each drawing from its own view twice, as it is and with the scene at the base
    frame of its camera segment (every moving set object at its base pose, characters hidden), so a camera move
    changes both alike and only a mover's own motion shows. A drawing is flagged when what the movers hide of the piece (covered
    less uncovered) grows or shrinks by REVEAL_CHANGE of the piece (or REVEAL_FRAME_SHARE of the frame, if less; at least
    REVEAL_MIN_SHARE of the frame); the severity is the one every per-drawing check uses. A low step (see
    LOW_STEP_MIN_M) is a should-fix."""
    sid, step_s = ctx["sid"], ctx["step_s"]
    if m.get("vis_error"):
        return [], [f"reveal: not checked; the visible-area pass failed ({m['vis_error']})"], []
    size = m.get("vis_size")
    if not (isinstance(size, (list, tuple)) and len(size) == 2 and size[0] * size[1] > 0):
        return [], [], []
    area = size[0] * size[1]
    pieces = _still_pieces(m)
    flags = [f for f in (_reveal_flag(m, n, area, step_s, sid) for n in sorted(pieces)) if f is not None]
    # an object the pass gave no id (a report from before the pass counted instances has no list) is not measured
    set_objects = m.get("set_objects") if isinstance(m.get("set_objects"), dict) else {}
    uncounted = sorted(n for n in (m.get("vis_uncounted") or []) if isinstance(set_objects.get(n), dict)
                       and set_objects[n].get("kind") in ("moving", "mass", "ground"))
    notes = [f"reveal: not fully checked; {', '.join(uncounted[:3])} has no id in the pass, so what it covers or "
             "uncovers is not measured. Check it by eye."] if uncounted else []
    # a report from before the pass gave each instanced object an id has no `ground` key on its set objects; there an
    # object keyed `<instancer>/<object>` has no id, whatever the report lists
    if set_objects and not any(isinstance(v, dict) and "ground" in v for v in set_objects.values()):
        inside = sorted(n for n, v in set_objects.items() if isinstance(v, dict) and "/" in n
                        and v.get("kind") in ("moving", "mass", "ground") and n not in uncounted)
        if inside:
            notes.append(f"reveal: not fully checked; {', '.join(inside[:3])} moves inside a collection instance "
                         "(a report from before the pass measured those), so what it covers or uncovers is not "
                         "measured. Check it by eye, or run check-clay again.")
    notes += _apart_notes(m, pieces, area)
    return flags + _step_flags(m, pieces, step_s, sid), notes, []


# ---------------------------------------------------------------- the feet check (#42)

def _foot_rows(m: dict, name: str) -> dict:
    """{part: [row per drawing]} of one character's contact parts, a row being `[sole_z_m, seen, vis_px, support_z_m]`
    (the last two may be None or missing: older files have three numbers) or None where the part is not on that
    drawing. After this, element 2 is the share of the id frame the part's pixels make (None where there is no
    count or no frame size), which is what `_foot_in_frame` judges; the rows are copies."""
    drawings = m.get("drawings", [])
    area = _min_px(m, 1.0)  # the frame's own pixel count
    parts: dict = {}
    for i, d in enumerate(drawings):
        feet = (_lower(d.get("chars")).get(name) or {}).get("feet")
        for part, row in (feet.items() if isinstance(feet, dict) else ()):
            if isinstance(row, (list, tuple)) and len(row) >= 2 and isinstance(row[0], (int, float)):
                row = list(row)
                if len(row) > 2:
                    px = row[2]
                    row[2] = px / area if area and _count(px) is not None else None
                parts.setdefault(part, [None] * len(drawings))[i] = row
    return parts


def _foot_in_frame(row) -> bool:
    """True when the foot shows: its pixels make FOOT_MIN_SHARE of the frame (element 2 of a row from `_foot_rows`
    is that share), or, when the pass did not count it, any of its box in frame."""
    if row is None:
        return False
    vis = row[2] if len(row) > 2 else None
    if isinstance(vis, (int, float)) and not isinstance(vis, bool):
        return vis >= FOOT_MIN_SHARE * (1 - 1e-9)
    return isinstance(row[1], (int, float)) and row[1] > 0


def _lift(row, floor):
    """How far the part's sole is above what it stands on: its sole height less the support height under it (the
    surface a ray down from the part hit) or, where there is none (off the set, over a void), less the character's
    robust floor. None when neither is known."""
    support = row[3] if len(row) > 3 else None
    if isinstance(support, (int, float)) and not isinstance(support, bool):
        return row[0] - support
    return None if floor is None else row[0] - floor


def _support_z(row):
    """The measured support height under the part, or None (older files and off-set parts have none)."""
    z = row[3] if len(row) > 3 else None
    return z if isinstance(z, (int, float)) and not isinstance(z, bool) else None


def _place(row):
    """The part's [x, y] on the surface under it (in that surface's own space), or None."""
    p = row[4] if len(row) > 4 else None
    ok = isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p)
    return (p[0], p[1]) if ok else None


def _ends(row):
    """The part's two sole ends ((x, y), (x, y)) on the surface under it, heel and toe along the sole's long axis, in
    that surface's own space, or None (older files and parts with no support have none)."""
    e = row[5] if len(row) > 5 else None
    ok = (isinstance(e, (list, tuple)) and len(e) == 2
          and all(isinstance(p, (list, tuple)) and len(p) == 2
                  and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in p) for p in e))
    return ((e[0][0], e[0][1]), (e[1][0], e[1][1])) if ok else None


def _least_move(a0, b0, a1, b1) -> float:
    """The least distance any point of a sole segment has moved, from the segment a0-b0 to a1-b1 (the same point of
    the sole at the same share s of the way along it). A sole that turns about a point inside it leaves that point
    still, so the least move is 0; one that travels has no point still."""
    ax, ay = a1[0] - a0[0], a1[1] - a0[1]
    bx, by = (b1[0] - b0[0]) - ax, (b1[1] - b0[1]) - ay
    bb = bx * bx + by * by
    s = 0.0 if bb <= _EPS * _EPS else min(1.0, max(0.0, -(ax * bx + ay * by) / bb))
    return math.hypot(ax + s * bx, ay + s * by)


def foot_floor(parts: dict):
    """The fallback floor of a character, for a part with no support height: the median of the lowest FLOOR_SHARE (at
    least 3) of its sole heights over the shot, so one drawing where a keyed part sinks into the floor does not move
    it. None with fewer than 3 samples."""
    soles = sorted(r[0] for rows in parts.values() for r in rows if r is not None)
    if len(soles) < 3:
        return None
    return geo.median(soles[:max(3, math.ceil(FLOOR_SHARE * len(soles)))])


def foot_landings(m: dict, name: str) -> list:
    """`[(drawing index, seconds)]` of each landing of the character's feet, merged and in order. A foot is airborne
    above STEP_UP_M over the floor and lands below STEP_DOWN_M; only drawings where it shows are looked at."""
    parts = _foot_rows(m, name)
    floor = foot_floor(parts)
    drawings = m.get("drawings", [])
    step_s, fs = step_seconds(m), int(m.get("frame_start", 1))
    found: list = []
    for rows in parts.values():
        up = False
        for i, row in enumerate(rows):
            lift = _lift(row, floor) if _foot_in_frame(row) else None
            if lift is None:
                continue
            if not up and lift > STEP_UP_M + _EPS:
                up = True
            elif up and lift < STEP_DOWN_M - _EPS:
                up = False
                found.append((i, _t(drawings[i], step_s, i, fs)))
    return sorted(found)


def _foot_name(name: str, part: str) -> str:
    return part[len(name) + 1:] if part.lower().startswith(name.lower() + "_") and len(part) > len(name) + 1 else part


def _entry_flag(m: dict, name: str, parts: dict, floor, ctx: dict):
    sid, step_s = ctx["sid"], ctx["step_s"]
    drawings = m.get("drawings", [])
    fs = int(m.get("frame_start", 1))
    entries: list = []  # (i, part, lift, seen)
    for seg in _segments(drawings):
        for part, rows in sorted(parts.items()):
            shown, least = False, 1.0  # the least of its box that was in the frame since it last showed
            for i in seg:
                now = _foot_in_frame(rows[i])
                if now:
                    # it enters only when more of it is inside than before: not when it is there from the first
                    # drawing, comes out from behind something or grows past the pixel threshold
                    lift = _lift(rows[i], floor)
                    if not shown and lift is not None and rows[i][1] > least + _EPS:
                        entries.append((i, part, lift, rows[i][1]))
                    least = 1.0
                elif rows[i] is not None:
                    least = min(least, rows[i][1])
                shown = now
    events = [e for e in entries if e[2] > ENTRY_LIFT_M + _EPS]
    if not events:
        return None
    whole = [e for e in events if e[2] >= ENTRY_LIFT_MUST_M - _EPS and isinstance(e[3], (int, float))
             and e[3] >= ENTRY_FULL_SEEN - _EPS]  # any whole foot that high makes the flag must-fix
    must = bool(whole)
    wi, wpart, wlift, _seen = max(whole or events, key=lambda e: (e[2], -e[0]))
    t = _t(drawings[wi], step_s, wi, fs)
    text = (f"{sid}: {name}'s {_foot_name(name, wpart)} first shows {wlift * 100:.0f} cm above the surface under it "
            f"at {t:.1f} s, as it comes into the frame. A contact part in the air at the frame edge reads as a jump or a drop.")
    if len(entries) > 1:
        text += f" {len(entries)} entries in all."
    fix = (f"Show {name}'s contact parts (feet, paws, pads) on the surface, or sliding in along it, on the drawn "
           "frame where they first appear; keep lifts under 2 cm near the edge.")
    ranges = [[_t(drawings[i], step_s, i, fs), _t(drawings[i], step_s, i, fs) + step_s] for i, *_r in events]
    worst = {"i": wi, "t": t, "foot": wpart, "lift_cm": round(wlift * 100, 1)}
    return Flag(f"{sid}:feet:entry:{name}", "feet", HIGH if must else MEDIUM, len(events) / len(entries), step_s,
                ranges, worst, text, fix)


def _rate_flag(m: dict, name: str, parts: dict, ctx: dict):
    sid, step_s = ctx["sid"], ctx["step_s"]
    drawings = m.get("drawings", [])
    fs = int(m.get("frame_start", 1))
    window = max(1, round(STEP_WINDOW_S / step_s))  # drawings in a second: counted, so rounding in "t" cannot matter
    landed = [i for i, _t_ in foot_landings(m, name)]
    nfeet = max(2, len(parts))
    limit = MAX_STEPS_PER_S * nfeet / 2  # the limit is for two parts: more parts land more often
    marks: list = []
    counts: list = []
    for i in range(len(drawings)):
        if not any(_foot_in_frame(rows[i]) for rows in parts.values()):
            marks.append(None)
            counts.append(0)
            continue
        n = sum(1 for j in landed if i - window < j <= i)
        counts.append(n)
        marks.append(n > limit + _EPS)
    stats = run_stats(marks, m, step_s)
    level = severity(stats["flagged"], stats["judged"], stats["longest_s"])
    if level is None:
        return None
    wi = max((i for i, f in enumerate(marks) if f), key=lambda i: (counts[i], -i))
    t = _t(drawings[wi], step_s, wi, fs)
    text = (f"{sid}: {name}'s {nfeet} contact parts land {counts[wi]} times in one second at {t:.1f} s "
            f"({_fmt_range(stats['longest_range'])}); more than {limit:g} a second reads as a scurry.")
    fix = (f"Space {name}'s steps at {limit * 3 / 4:g} a second or fewer: fewer, longer strides or a slower cadence.")
    return Flag(f"{sid}:feet:rate:{name}", "feet", level, stats["flagged"] / stats["judged"], stats["longest_s"],
                stats["ranges"], {"i": wi, "t": t, "steps": counts[wi]}, text, fix)


def _contact_flag(m: dict, name: str, parts: dict, floor, ctx: dict, kind: str, mark, text: str, fix: str):
    """A per-drawing flag on a character's contact parts: `marks[i]` is `mark(i)` (True, False) where any part shows
    on drawing i, else None. Always should-fix: a glide or a deep tread can be what the shot means (skates, a sled,
    a deep carpet), and the owner of the shot decides."""
    sid, step_s = ctx["sid"], ctx["step_s"]
    drawings = m.get("drawings", [])
    fs = int(m.get("frame_start", 1))
    marks = [mark(i) if any(_foot_in_frame(rows[i]) for rows in parts.values()) else None
             for i in range(len(drawings))]
    stats = run_stats(marks, m, step_s)
    if severity(stats["flagged"], stats["judged"], stats["longest_s"]) is None:
        return None
    first = next(i for i, f in enumerate(marks) if f)
    t = _t(drawings[first], step_s, first, fs)
    return Flag(f"{sid}:feet:{kind}:{name}", "feet", MEDIUM, stats["flagged"] / stats["judged"], stats["longest_s"],
                stats["ranges"], {"i": first, "t": t}, text.format(sid=sid, name=name, t=t, r=_fmt_range(stats["longest_range"])),
                fix.format(name=name))


def _sink_flag(m: dict, name: str, parts: dict, floor, ctx: dict):
    def sunk(i):
        return any(_foot_in_frame(rows[i]) and _support_z(rows[i]) is not None
                   and rows[i][0] - _support_z(rows[i]) < -SINK_M - _EPS for rows in parts.values())

    return _contact_flag(m, name, parts, floor, ctx, "sink", sunk,
                         "{sid}: {name}'s contact parts sink into the surface under them at {t:.1f} s "
                         f"(more than {SINK_M * 100:g} cm; " "{r}).",
                         "Raise {name}'s planted contact parts so each sole rests on the surface, or lower the surface.")


def _skating(rows: list) -> list:
    """The drawings in which a part is skating: planted in a run of consecutive drawings (in frame, a support under
    it, landed) that is at least SKATE_MIN_DRAWINGS long and in which it ends up SKATE_M or more from where the run
    began, measured in the space of the surface under it. A part with its two sole ends recorded is judged on the whole
    sole: it skates when no point of the sole stays put (SKATE_M or more for the least-moved point), so a foot that
    turns or pivots on the spot is a stance, not a slide. A part with only a place is judged on that one point."""
    out: list = []
    run: list = []

    def close():
        if len(run) >= SKATE_MIN_DRAWINGS:
            x0, y0 = _place(rows[run[0]])
            first = _ends(rows[run[0]])

            def moved(j):
                last = _ends(rows[j])
                if first is not None and last is not None:
                    return _least_move(*first, *last)
                return math.hypot(_place(rows[j])[0] - x0, _place(rows[j])[1] - y0)

            if any(moved(j) >= SKATE_M - _EPS for j in run):
                out.extend(run)
        run.clear()

    for i, row in enumerate(rows):
        lift = _lift(row, None) if row is not None and _support_z(row) is not None else None
        if _foot_in_frame(row) and _place(row) is not None and lift is not None and lift < STEP_DOWN_M - _EPS:
            run.append(i)
        else:
            close()
    close()
    return out


def _skate_flag(m: dict, name: str, parts: dict, floor, ctx: dict):
    skating = {i for rows in parts.values() for i in _skating(rows)}
    return _contact_flag(m, name, parts, floor, ctx, "skate", lambda i: i in skating,
                         "{sid}: {name}'s planted contact parts slide along the surface under them at {t:.1f} s "
                         f"(the whole sole moves more than {SKATE_M * 100:g} cm in one stance; " "{r}).",
                         "Hold each of {name}'s planted contact parts still on the surface until it lifts; "
                         "move the body over it, or declare the slide in the shot's clay_checks (glide) if it is meant.")


def check_feet(m: dict, intents: dict, ctx: dict):
    """Contact parts recorded on a character (layout Stage 8): a part that comes into the frame from outside it more
    than ENTRY_LIFT_M above the surface under it, which reads as a jump or a drop (must-fix only for a whole part, at
    or above ENTRY_LIFT_MUST_M), and more than MAX_STEPS_PER_S landings in a window of STEP_WINDOW_S
    (MAX_STEPS_PER_S for each pair of parts), which reads as a scurry. A part is lifted by its sole height less the
    support height measured under it, or, where the file has none, less the character's robust low sole
    (`foot_floor`). A character with no contact data is not judged and gives no note."""
    names: list = []
    for d in m.get("drawings", []):
        for n, c in _lower(d.get("chars")).items():
            if isinstance(c, dict) and c.get("feet") and n not in names:
                names.append(n)
    flags: list = []
    notes: list = []
    matched: set = set()
    for name in names:
        parts = _foot_rows(m, name)
        floor = foot_floor(parts)
        off = {part: _declared(intents, name, part) for part in parts}

        def judged(check):
            return {part: rows for part, rows in parts.items() if check not in off[part]}

        for part in parts:
            matched.update((mode, g) for mode in _modes(intents, name, part) for g in intents[mode]
                           if g == name.lower() or fnmatch.fnmatchcase(part.lower(), g))
        silenced: dict = {}  # check -> the flag it would have raised on the parts a declaration turns it off for
        for check, (_label, fn) in FEET_FLAGS.items():
            declared = {part: rows for part, rows in parts.items() if check in off[part]}
            flag = fn(m, name, declared, floor, ctx) if declared else None
            if flag is not None:
                silenced[check] = (declared, flag)
        if silenced:
            used = sorted({mode for declared, _f in silenced.values() for p in declared
                           for mode in _modes(intents, name, p)})
            what = [FEET_FLAGS[c][0] + (" (must-fix)" if f.severity == HIGH else "")
                    + (f" ({', '.join(_foot_name(name, p) for p in sorted(d) if _skating(d[p]))})" if c == "slide" else "")
                    for c, (d, f) in silenced.items()]
            notes.append(f"feet: {name}'s {_join_and(what)} not judged, declared in clay_checks ({', '.join(used)})")
        entry, sink, slide = judged("lift"), judged("sink"), judged("slide")
        for flag in (_entry_flag(m, name, entry, floor, ctx) if entry else None, _rate_flag(m, name, parts, ctx),
                     _sink_flag(m, name, sink, floor, ctx) if sink else None,
                     _skate_flag(m, name, slide, floor, ctx) if slide else None):
            if flag is not None:
                flags.append(flag)
    for mode in CONTACT_MODES if names else ():
        for g in intents.get(mode, []):
            if (mode, g) not in matched:
                notes.append(f"feet: clay_checks {mode} {g!r} matches no contact part of a measured character; "
                             "check the name")
    return flags, notes, []


# the flag each switchable feet check raises, as (label in a note, fn(measure, name, parts, floor, ctx)); a mode that
# turns a check off still runs it, to note what it did not judge. A new FEET_CHECKS entry needs a row.
FEET_FLAGS = {"slide": ("slide", _skate_flag), "sink": ("sink", _sink_flag), "lift": ("entry lift", _entry_flag)}


def _join_and(items: list) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ---------------------------------------------------------------- the lens-look check (#111)

def holds(positions: list, step_s: float, min_s: float) -> list:
    """True per sample where the point keeps its place (slower than HOLD_SPEED_M_S) for at least `min_s` seconds.
    `positions` are [x, y, z] in metres, or None where there is no reading."""
    still = [a is not None and b is not None and math.dist(a, b) <= HOLD_SPEED_M_S * step_s + _EPS
             for a, b in zip(positions, positions[1:])]
    out = [False] * len(positions)
    for first, last, _s in geo.runs(still, step_s):  # the samples first .. last + 1
        if (last - first + 2) * step_s >= min_s - _EPS:
            out[first:last + 2] = [True] * (last - first + 2)
    return out


def lens_flag(sid: str, name: str, heads: list, frames: list, step_s: float, limit: float, breaks=()):
    """The `off_lens` flag of one character, or None. `heads` holds, per sample, what clay_measure.head_view says with
    "on_screen" and "hidden_by", or None; `frames` the samples' local frames (from 1). A head is facing the lens when
    it shows and is under `limit` degrees off it. Judged samples are the holds and the last LENS_END_S; a facing run of
    LENS_RUN_S or more is judged, and is must-fix, wherever it is. A shorter one is at most should-fix, by every check's
    `severity`: this check is on by default, so it refuses nothing a shorter look than that was not asked to."""
    seen = [bool(h) and h.get("on_screen") is True and not h.get("hidden_by") for h in heads]
    facing = [s and h["lens_deg"] < limit for s, h in zip(seen, heads)]
    long_runs = [(a, b) for a, b, s in geo.runs(facing, step_s, breaks) if s >= LENS_RUN_S - _EPS]
    long = {i for a, b in long_runs for i in range(a, b + 1)}
    held = holds([h.get("centre") if h else None for h in heads], step_s, LENS_HOLD_S)
    tail = len(heads) - round(LENS_END_S / step_s)
    judged = [s and (held[i] or i >= tail or i in long) for i, s in enumerate(seen)]
    marks = [f and j for f, j in zip(facing, judged)]
    found = geo.runs(marks, step_s, breaks)
    if not found:
        return None
    flagged, total = sum(marks), sum(judged)
    longest = max(s for _a, _b, s in found)
    level = severity(flagged, total, longest)
    if long:
        level = HIGH
    elif level is None:
        return None
    else:
        level = MEDIUM
    step = round(step_s * FPS)
    spans = [(frames[a], frames[b] + step - 1) for a, b, _s in found]
    wi = min((i for i, m in enumerate(marks) if m), key=lambda i: heads[i]["lens_deg"])
    where = ", ".join(f"{a}-{b}" for a, b in spans)
    text = (f"{sid}: {name} faces the lens on frames {where} (longest {longest:.1f} s), down to "
            f"{heads[wi]['lens_deg']:.0f} degrees off it; under {limit:g} reads as a look into the camera, which a "
            "take copies.")
    fix = (f"Turn {name}'s head at least {limit:g} degrees off the lens towards something named (a profile reads "
           f'safest), or re-block the move so it leaves in profile. If the look is meant, list {name} in the shot\'s '
           '"to_camera".')
    worst = {"i": wi, "frame": frames[wi], "t": (frames[wi] - 1) / FPS, "deg": heads[wi]["lens_deg"]}
    return Flag(f"{sid}:off_lens:{name}", "off_lens", level, flagged / total, longest,
                [[(a - 1) / FPS, b / FPS] for a, b in spans], worst, text, fix)


def check_off_lens(m: dict, intents: dict, ctx: dict):
    """Each character's head against the lens on every drawing (`lens_flag`), unless the shot's `to_camera` names it.
    A measurement taken before head directions were recorded is not judged, and says so; so does a character with no
    `<name>_head`."""
    sid, step_s = ctx["sid"], ctx["step_s"]
    meant = ctx.get("to_camera", False)
    if meant is True:
        return [], [], []
    drawings = m.get("drawings", [])
    cast = {n: v for n, v in _lower(m.get("characters")).items() if isinstance(v, dict) and not v.get("unmeasured")}
    if m.get("measured") and cast and not any("head" in v for v in cast.values()):  # a report from an older clay
        return [], [f"off_lens: not measured; this clay was measured before head directions were recorded (render it "
                    f"again with story-shorts clay {sid})"], []
    fs = int(m.get("frame_start", 1))
    frames = [d["frame"] - fs + 1 if "frame" in d else 1 + i * round(step_s * FPS) for i, d in enumerate(drawings)]
    names = list(dict.fromkeys([n for d in drawings for n in _lower(d.get("chars"))] + list(cast)))
    flags: list = []
    notes: list = []
    for name in names:
        if meant_to_look(meant, name):
            continue
        heads = [(_lower(d.get("chars")).get(name) or {}).get("head") for d in drawings]
        if not any(heads):
            if "head" in cast.get(name, {}) and cast[name]["head"] is None:
                notes.append(f"off_lens: {name} not measured; it has no `{name}_head` object")
            continue
        flag = lens_flag(sid, name, heads, frames, step_s, ctx.get("lens_deg", DEFAULT_CHECKS["lens_deg"]),
                         _breaks(drawings))
        if flag is not None:
            flags.append(flag)
    return flags, notes, []


# the checks in the order they run: (name, fn(measure, intents, ctx) -> (flags, notes, facts))
CHECKS: list = [("size", check_size), ("facing", check_facing), ("same_grey", check_same_grey),
                ("travel", check_travel), ("reveal", check_reveal), ("feet", check_feet),
                ("off_lens", check_off_lens)]


# ---------------------------------------------------------------- evaluate

def lens_limit(root) -> float:
    """[checks] lens_deg of story-shorts.toml, or its default when the file cannot be read."""
    try:
        return load_config(root).checks["lens_deg"]
    except (ProjectError, OSError):
        return DEFAULT_CHECKS["lens_deg"]


def make_ctx(root, sid: str, measure: dict) -> dict:
    """What the checks need besides the measurement: shot id, seconds per drawing, the clay values, the true
    heights (height_cm) of the scale line-up, the lens limit and who the shot means to look into the lens."""
    from story_shorts import clay_values

    spec: dict = {}
    try:
        spec = clay_values.load(Path(root) / clay_values.VALUES)
    except ProjectError:
        pass
    heights: dict = {}
    try:
        from story_shorts.check_frame import lineup_heights

        heights = lineup_heights(Path(root))
    except (ProjectError, OSError, ValueError):
        pass
    return {"sid": sid, "step_s": step_seconds(measure), "fps": FPS, "spec": spec, "heights": heights,
            "lens_deg": lens_limit(root),
            "to_camera": shot_fields.to_camera_ids(shot_fields.shot_entry(Path(root), sid))}


def step_seconds(measure: dict) -> float:
    return max(1, int(measure.get("step", 2) or 2)) / FPS


def evaluate_flags(measure: dict, intents: dict, ctx: dict):
    """Run every check: `(flags, notes, facts)`, must-fix flags first. `ctx` needs "sid"; the rest has defaults."""
    ctx = {"fps": FPS, "spec": {}, "heights": {}, **ctx, "step_s": step_seconds(measure)}  # the drawings own the step
    flags: list = []
    notes: list = []
    facts: list = []
    for _name, fn in CHECKS:
        f, n, t = fn(measure, intents, ctx)
        flags += f
        notes += n
        facts += t
    seen: set = set()  # a missing character named by several checks is one flag, from the first check that asked
    kept: list = []
    for f in flags:
        key = f.id.split(":unmeasured:", 1)[1] if ":unmeasured:" in f.id else None
        if key is not None and key in seen:
            continue
        seen.add(key)
        kept.append(f)
    kept.sort(key=lambda x: (x.severity != HIGH, x.id))
    return kept, notes, facts


def evaluate(measure: dict, intents: dict, ctx: dict) -> dict:
    """The `checks` block of a report: `{flags, notes, facts, evaluated_at}`, flags as dicts."""
    flags, notes, facts = evaluate_flags(measure, intents, ctx)
    return {"flags": [asdict(f) for f in flags], "notes": notes, "facts": facts,
            "evaluated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


# ---------------------------------------------------------------- the report: qc/clay/<shot>.json and .md

def qc_path(root, sid: str) -> Path:
    from story_shorts.clay import clay_paths

    clay_paths(root, sid)  # checks the shot id
    return Path(root) / folders.QC / "clay" / f"{sid}.json"


def _round(obj, places: int = 4):
    if isinstance(obj, float):
        return round(obj, places)
    if isinstance(obj, dict):
        return {k: _round(v, places) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round(v, places) for v in obj]
    return obj


def _summary(m: dict) -> dict:
    out: dict = {}
    names: list = []
    for d in m.get("drawings", []):
        for n in (d.get("chars") or {}):
            if n not in names:
                names.append(n)
    for n in names:
        rows = [(d.get("chars") or {}).get(n) for d in m.get("drawings", [])]
        rows = [c for c in rows if isinstance(c, dict) and c.get("visible", True) and not c.get("behind")]
        out[n] = {"h": _stat([c.get("h") for c in rows]), "depth": _stat([c.get("depth_m") for c in rows])}
        turn = geo.angle_stats([c.get("facing_deg") for c in rows if (c.get("seen") or 0) >= MIN_SEEN - _EPS])
        if turn:
            out[n]["facing"] = {"median": turn["median"], "label": geo.facing_label(turn["median"], FACING_BIN_DEG)}
    return out


def build_report(sid: str, measure: dict, *, clay_sha256: str, blend_sha256: "str | None" = None,
                 measured_by: str = "render") -> dict:
    """The report from the raw `frames/measure.json` dict (schema 1: frame_start, step, size, unit_scale,
    camera_names, drawings, characters, set_objects), without checks. A measure with an "error" gives a report
    with `measured: false` and that error."""
    head = {"version": VERSION, "shot": sid, "measured_by": measured_by, "clay_sha256": clay_sha256,
            "blend_sha256": blend_sha256}
    if "error" in measure:
        return {**head, "measured": False, "error": str(measure["error"])}
    drawings = [dict(d) for d in measure.get("drawings", [])]
    fs = int(measure.get("frame_start", 1))
    step = int(measure.get("step", 2) or 2)
    for i, d in enumerate(drawings):
        d.setdefault("i", i)
        if "t" not in d and "frame" in d:
            d["t"] = (d["frame"] - fs) / FPS
        d.setdefault("chars", {})
        d.setdefault("set", {})
    report = {**head, "measured": True, "frame_start": fs, "step": step, "fps": FPS,
              "frames": measure.get("frames", len(drawings) * step), "size": measure.get("size"),
              "unit_scale": measure.get("unit_scale", 1.0), "camera_names": measure.get("camera_names", []),
              "characters": measure.get("characters", {}), "set_objects": measure.get("set_objects", {}),
              "drawings": _round(drawings)}
    for key in ("vis_size", "vis_error", "vis_uncounted"):  # the visible-area pass (#41): its size, why not, who has no id
        if key in measure:
            report[key] = measure[key]
    report["summary"] = _round(_summary(report))
    return report


def _md(report: dict) -> str:
    sid = report.get("shot", "")
    lines = [f"# Clay checks {sid}", ""]
    if not report.get("measured", True):
        lines += [f"Not measured: {report.get('error', 'unknown error')}", ""]
        return "\n".join(lines)
    checks = report.get("checks") or {}
    if checks.get("error"):
        lines += [f"Not checked: {checks['error']}", ""]
    flags = checks.get("flags", [])
    must = [f for f in flags if f.get("severity") == HIGH]
    lines += [f"{len(must)} must-fix, {len(flags) - len(must)} should-fix.", ""]
    for f in flags:
        tag = "MUST-FIX" if f.get("severity") == HIGH else "SHOULD-FIX"
        lines.append(f"- **{tag}** [{f.get('check')}] {f.get('message')}")
        if f.get("fix"):
            lines.append(f"  Fix: {f['fix']}")
    if flags:
        lines.append("")
    if report.get("summary"):
        lines += ["| character | height (of frame) | depth (m) |", "|---|---|---|"]
        for name, s in report["summary"].items():
            lines.append(f"| {name} | {_span(s.get('h'), 3)} | {_span(s.get('depth'), 1)} |")
        lines.append("")
    if checks.get("facts"):
        lines += ["Facts for the restyle prompt:", ""] + [f"- {t}" for t in checks["facts"]] + [""]
    if checks.get("notes"):
        lines += ["Notes:", ""] + [f"- {t}" for t in checks["notes"]] + [""]
    return "\n".join(lines)


def _span(s, places: int) -> str:
    if not s:
        return "-"
    return f"{s['min']:.{places}f} / {s['median']:.{places}f} / {s['max']:.{places}f}"


def write_report(root, sid: str, report: dict, checks: "dict | None" = None) -> Path:
    """Write `qc/clay/<sid>.json` and `.md` (the reviewer's); `checks`, when given, replaces the report's. Returns
    the .json path. Writing it never touches clay.json, so it cannot change an approval."""
    from story_shorts.approvals import _write_json

    if checks is not None:
        report = {**report, "checks": checks}
    path = qc_path(root, sid)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, report)
    path.with_suffix(".md").write_text(_md(report), encoding="utf-8", newline="\n")
    return path


def load_report(root, sid: str) -> "dict | None":
    """The stored report, None when there is none; ProjectError when the file is not valid JSON."""
    from story_shorts.approvals import _read_json

    data = _read_json(qc_path(root, sid))
    return data if isinstance(data, dict) else None


def record_measurement(root, sid: str, measure: dict, *, clay_sha256: str,
                       blend_sha256: "str | None" = None) -> "tuple[dict, str | None]":
    """Build the report from a raw measure.json dict, check it against the shot's current intents and write it.
    A measure with an "error" is written as `measured: false`. Returns `(report, warning)`: `warning` is text to
    print after the render (the measurement error, or the malformed `clay_checks` message; the raw data is stored
    either way and the gate refuses until the intent is fixed). Never raises ProjectError for a bad intent."""
    report = build_report(sid, measure, clay_sha256=clay_sha256, blend_sha256=blend_sha256)
    if not report["measured"]:
        write_report(root, sid, report)
        return report, f"{sid}: the clay was not measured ({report['error']}); the clay itself is fine"
    warning = None
    try:
        intents = shot_intents(root, sid) or parse_intents(None, _where(sid))
        checks = evaluate(report, intents, make_ctx(root, sid, report))
    except ProjectError as e:
        warning = str(e)
        checks = {"flags": [], "notes": [], "facts": [], "error": warning, "evaluated_at": None}
    write_report(root, sid, report, checks)
    return {**report, "checks": checks}, warning


# ---------------------------------------------------------------- state and gate

def _sha_pair(root, sid: str) -> tuple:
    """(sha256 recorded in clay.json, sha256 of the mp4 as it is now)."""
    from story_shorts.approvals import _read_json, _sha256
    from story_shorts.clay import clay_paths

    p = clay_paths(root, sid)
    try:
        data = _read_json(p.json) or {}
    except ProjectError:
        data = {}
    return data.get("sha256"), _sha256(p.mp4)


def _look(root, sid: str) -> tuple:
    """`(state, report, has_intents)`."""
    raw = shot_intents_raw(root, sid)
    has = raw is not None
    try:
        report = load_report(root, sid)
    except ProjectError:
        report = None
    usable = report is not None and report.get("version") == VERSION and report.get("measured") is True \
        and isinstance(report.get("drawings"), list)
    if not usable:
        failed = report is not None and report.get("measured") is False
        return ("missing" if has or failed else "none"), report, has
    recorded, actual = _sha_pair(root, sid)
    if actual is None or report.get("clay_sha256") != actual or (recorded and report.get("clay_sha256") != recorded):
        return "stale", report, has
    return "fresh", report, has


def state(root, sid: str) -> str:
    """"none" (no report and no clay_checks for the shot), "missing" (clay_checks, or a report that says the
    measurement failed, but no usable report), "stale" (the report was measured on another render than the mp4 now
    there) or "fresh"."""
    return _look(root, sid)[0]


@dataclass
class GateResult:
    status: str  # "none", "missing", "stale", "fresh" or "invalid" (clay_checks malformed)
    flags: list = field(default_factory=list)  # Flag objects, must-fix first
    message: str = ""  # why the approval is refused, or ""
    refuse: bool = False  # True: approve must raise ProjectError(message)
    overridden: list = field(default_factory=list)  # ids of must-fix flags the override covers
    warnings: list = field(default_factory=list)  # lines to print and go on


def gate(root, sid: str, override: "str | None" = None) -> GateResult:
    """What the checks say about approving shot `sid`'s clay. Re-evaluates from the stored raw drawings and the
    current intents; the stored `checks` are never read. Refuses only when `clay_checks` is malformed, or the shot
    has `clay_checks` and the report is missing or stale, or a fresh report has must-fix flags and `override` (a
    reason text) is not given. A shot without `clay_checks` is never refused: its flags are warnings."""
    raw = shot_intents_raw(root, sid)
    try:
        intents = None if raw is None else parse_intents(raw, _where(sid))
    except ProjectError as e:
        return GateResult("invalid", message=str(e), refuse=True)
    status, report, has = _look(root, sid)
    if status == "none":
        return GateResult("none")
    redo = f"run story-shorts clay {sid}"
    if status in ("missing", "stale"):
        if status == "missing":
            error = f" ({report['error']})" if report and report.get("error") else ""
            if has:
                text = (f"{sid} declares clay_checks but its clay was not measured{error}; {redo}. If the measurement "
                        "fails again, report it; after the director agrees, the shot can approve without the "
                        f"measured checks once its clay_checks is removed from {folders.PROMPTS}/shots.json")
            else:
                text = f"{sid}: the clay was not measured{error}; the clay itself is fine"
        else:
            text = f"{sid}'s measurement was made on an older render than the clay now there; {redo}"
        if has:
            return GateResult(status, message=text, refuse=True)
        return GateResult(status, warnings=[text])
    flags, _notes, _facts = evaluate_flags(report, intents or parse_intents(None, ""), make_ctx(root, sid, report))
    must = [f for f in flags if f.must_fix]
    should = [f for f in flags if not f.must_fix]
    if intents is None:
        return GateResult("fresh", flags, warnings=[f"{f.message} {f.fix}".strip() for f in flags])
    warnings = [f"{f.message} {f.fix}".strip() for f in should]
    if must and not override:
        lines = "\n".join(f"  {f.message} {f.fix}".rstrip() for f in must)
        return GateResult("fresh", flags, refuse=True, warnings=warnings, message=(
            f"{sid}:clay has {len(must)} must-fix check flag{'s' if len(must) != 1 else ''}:\n{lines}\n"
            f"Fix them and run story-shorts clay {sid} again; or, only if the user decided to accept them, "
            "approve with --override <reason>"))
    return GateResult("fresh", flags, warnings=warnings, overridden=[f.id for f in must] if override else [])


def override_record(result: GateResult, reason: str) -> dict:
    """The `check_override` record for clay.json: the reason and the ids of the flags it accepts."""
    return {"reason": reason, "flags": list(result.overridden)}


def uncovered_now(root, sid: str) -> list:
    """The must-fix flags (Flag objects) the shot's clay has now that the approval's recorded `check_override` does
    not list; [] when the shot has no `clay_checks`, the report is not fresh or nothing is uncovered."""
    from story_shorts.approvals import _read_json
    from story_shorts.clay import clay_paths

    try:
        intents = shot_intents(root, sid)
        status, report, _has = _look(root, sid)
        if intents is None or status != "fresh":
            return []
        record = (_read_json(clay_paths(root, sid).json) or {}).get("check_override")
    except ProjectError:
        return []
    flags, _notes, _facts = evaluate_flags(report, intents, make_ctx(root, sid, report))
    return uncovered(record, flags)


def uncovered(record, flags: list) -> list:
    """The must-fix flags (Flag objects) a `check_override` record does not list."""
    covered = set((record or {}).get("flags", [])) if isinstance(record, dict) else set()
    return [f for f in flags if f.must_fix and f.id not in covered]


# ---------------------------------------------------------------- the stage-5 warning

def feasibility(true_big: float, true_small: float, ask: float) -> str:
    """"impossible" (the ask is above what the true heights give at equal distance, with the box slack), "tight"
    (above TIGHT_SHARE of it) or "ok"."""
    true = true_big / true_small
    if ask > true * (1 + SIZE_SLACK):
        return "impossible"
    return "tight" if ask > TIGHT_SHARE * true else "ok"


def feasibility_warnings(root, spec: dict) -> list:
    """`warn  S04: ...` lines for the `sizes` of each shot in `spec` (the parsed shots.json) that the true heights
    (height_cm in the scale line-up) cannot meet, or barely can. Advisory: it never fails."""
    from story_shorts.check_frame import lineup_heights

    try:
        heights = _lower(lineup_heights(Path(root)))
    except (ProjectError, OSError, ValueError):
        heights = {}
    out: list = []
    for shot in spec.get("shots", []):
        if not isinstance(shot, dict) or not isinstance(shot.get("clay_checks"), dict):
            continue
        sid = shot.get("id")
        try:
            intents = parse_intents(shot["clay_checks"], _where(str(sid)))
        except ProjectError:
            continue
        for e in intents["sizes"]:
            big, small, ask = e["bigger"], e["than"], e["min_ratio"]
            if e["nearer"]:
                continue
            missing = [n for n in (big, small) if n not in heights]
            if missing:
                out.append(f"warn  {sid}: not checked: no height_cm for {', '.join(missing)} in refs.json.")
                continue
            tb, ts = heights[big], heights[small]
            verdict, true = feasibility(tb, ts, ask), tb / ts
            if verdict == "impossible":
                out.append(
                    f"warn  {sid}: the plan asks {big} to read at least {ask:g} times {small}, but their true sizes "
                    f"({tb:g} cm and {ts:g} cm) give {true:.2f}. That cannot be met at equal distance. Either let "
                    f"{big} stand at most {true / ask:.2f} times {small}'s distance from the camera (set "
                    '"nearer": true after the director agrees), or change the pose or the ask.')
            elif verdict == "tight":
                out.append(
                    f"warn  {sid}: the plan asks {big} to read at least {ask:g} times {small} against a true "
                    f"{true:.2f}, which leaves little room for a pose that lowers the head or lays the ears flat: "
                    "such a pose can bring the on-screen ratio well below the true one. Check the pose before "
                    "blocking.")
    return out


# ---------------------------------------------------------------- CLI

def character_lines(report: dict) -> list:
    """One line per measured character, for `clay` and `check-clay` to print:
    "mira: height 0.36-0.40 of frame, depth 2.1-2.3 m"."""
    out = []
    for name, s in (report.get("summary") or {}).items():
        h, d = s.get("h"), s.get("depth")
        if not h:
            out.append(f"{name}: never in frame")
            continue
        line = f"{name}: height {_one_or_range(h, 2)} of frame"
        line += f", depth {_one_or_range(d, 1)} m" if d else ""
        turn = s.get("facing")
        if turn and turn.get("label") != "unknown":
            line += f", facing {_words(turn['label'])} (median {turn['median']:.0f} deg)"
        out.append(line)
    return out


def register(sub) -> None:
    p = sub.add_parser("check-clay", help="Check a shot's measured clay (sizes, ...) against its clay_checks (free).")
    p.add_argument("shot", help="the shot id, e.g. S04 (reads qc/clay/S04.json, written by `story-shorts clay S04`)")
    p.add_argument("--json", action="store_true", help="print the report's checks, summary and header as JSON")


def run(args) -> int:
    root = find_root()
    sid = args.shot
    status, report, has = _look(root, sid)
    redo = f"run story-shorts clay {sid}"
    if report is None or status == "none":
        raise ProjectError(f"{sid} has no measurement; {redo}")
    if report.get("measured") is False:
        raise ProjectError(f"{sid} was not measured: {report.get('error', 'unknown error')}; {redo}")
    if status == "stale":
        raise ProjectError(f"this was measured on an older render; {redo}")
    if status != "fresh":
        raise ProjectError(f"{sid} has no usable measurement; {redo}")
    intents = shot_intents(root, sid) or parse_intents(None, _where(sid))
    checks = evaluate(report, intents, make_ctx(root, sid, report))
    path = write_report(root, sid, report, checks)
    flags = checks["flags"]
    must = [f for f in flags if f["severity"] == HIGH]
    if args.json:
        print(json.dumps({k: report.get(k) for k in ("shot", "clay_sha256", "step", "fps", "frames", "summary")}
                         | {"checks": checks}, indent=2, ensure_ascii=False))
        return 1 if must else 0
    for line in character_lines(report):
        print(line)
    print(f"Clay checks {sid}: {len(must)} must-fix, {len(flags) - len(must)} should-fix "
          f"({path.relative_to(root).as_posix()})")
    for f in flags:
        print(f"  {'MUST-FIX' if f['severity'] == HIGH else 'should-fix'}: {f['message']}")
        if f.get("fix"):
            print(f"    Fix: {f['fix']}")
    for n in checks["notes"]:
        print(f"  note: {n}")
    return 1 if must else 0
