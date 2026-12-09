"""Plain geometry for the clay checks: screen boxes, runs of drawings, angle differences.

No bpy and no numpy here: `clay_check` and the tests import this module outside Blender, and the Blender side
(`blender_lib/clay_measure.py`) imports it inside. Screen boxes are `[left, top, right, bottom]` as fractions of the
frame, with the top at 0, so 0..1 is the frame. A box is not clipped to the frame: a figure half out of frame has
a box that runs past 1, and `seen_fraction` says how much of it shows.
"""
import math
import re

# the words that name a part of a character that touches the ground (layout skill, Stage 8: `<name>_foot_L`,
# `<name>_paw`, ...); `contact` is the plain word for anything else, such as a robot's pads
CONTACT_WORDS = ("foot", "feet", "paw", "paws", "hoof", "hooves", "shoe", "shoes", "boot", "boots", "contact")


def is_contact(name: str, owner: str = "") -> bool:
    """True when `name` is a ground-contact part by the naming rule: split lower-case on `_`, `.`, `-` and spaces,
    and any word after the first is a contact word (`mira_foot_L`, `fox_paw.001`, `deer_hoof_R`, `bot_contact_2`; not
    `mira_footstool` or `mira_bootlace`). The first word is the character's own name; give its folder name as
    `owner` and the whole of it counts as the first word, so a character named `little_foot` does not make every part
    of it a contact."""
    low, own = name.lower(), owner.lower()
    if own and low.startswith(own):
        low = low[len(own):]
    return any(w in CONTACT_WORDS for w in re.split(r"[_.\- ]+", low)[1:])


def box_of(points) -> list:
    """`[l, t, r, b]` around the points (each `(x, y, ...)`); the extra values are ignored."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def _area(box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _intersection(a, b) -> float:
    return _area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])


def seen_fraction(box) -> float:
    """The share of the box's area that is inside the frame (0..1). A box with no area is seen when its point is
    inside the frame."""
    area = _area(box)
    if area <= 0:
        return 1.0 if 0 <= box[0] <= 1 and 0 <= box[1] <= 1 else 0.0
    return _intersection(box, [0.0, 0.0, 1.0, 1.0]) / area


def box_overlap(a, b) -> float:
    """The overlap area over the area of the smaller box (0..1); 0 when either box has no area."""
    small = min(_area(a), _area(b))
    return 0.0 if small <= 0 else _intersection(a, b) / small


def box_touch(a, b, margin: float = 0.0) -> bool:
    """True when the boxes overlap or are no further apart than `margin` (a frame fraction)."""
    return (a[0] - margin <= b[2] and b[0] - margin <= a[2]
            and a[1] - margin <= b[3] and b[1] - margin <= a[3])


def median(values):
    """The median of the numbers; None for none."""
    v = sorted(values)
    if not v:
        return None
    mid = len(v) // 2
    return v[mid] if len(v) % 2 else (v[mid - 1] + v[mid]) / 2


def runs(flags, step_s: float, breaks=()):
    """Runs of consecutive flagged drawings, as `(first, last, seconds)` with `first` and `last` the indexes of the
    first and last flagged drawing and `seconds = count * step_s` (so ones and twos give the same length).

    `flags` holds True (flagged), False (judged, fine) or None (not judged: it neither extends nor breaks a run).
    `breaks` holds the indexes of drawings that follow a camera change: a run never crosses one."""
    breaks = set(breaks)
    out: list = []
    first = last = None
    count = 0
    for i, f in enumerate(flags):
        if i in breaks and first is not None:
            out.append((first, last, count * step_s))
            first = last = None
            count = 0
        if f is None:
            continue
        if f:
            if first is None:
                first = i
            last = i
            count += 1
        elif first is not None:
            out.append((first, last, count * step_s))
            first = last = None
            count = 0
    if first is not None:
        out.append((first, last, count * step_s))
    return out


def ang_diff(a: float, b: float) -> float:
    """`a - b` in degrees, wrapped to (-180, 180]."""
    d = (a - b) % 360.0
    return d - 360.0 if d > 180.0 else d


# ---------------------------------------------------------------- facing

# the facing labels and the angle each stands for: 0 faces the camera, +90 is profile facing screen right,
# -90 profile left, 180 has its back to the lens. Right and left are the screen side the face points to.
FACING_TARGETS = {
    "front": 0.0,
    "three_quarter_right": 45.0, "three_quarter_left": -45.0,
    "profile_right": 90.0, "profile_left": -90.0,
    "away_right": 135.0, "away_left": -135.0,
    "back": 180.0,
}
_DEGENERATE = 0.2  # a flattened vector shorter than this share of its full length has no direction on the ground


def _wrap(deg: float) -> float:
    """`deg` wrapped to (-180, 180]."""
    d = deg % 360.0
    return d - 360.0 if d > 180.0 else d


def _flat(v):
    """The vector flattened to the ground (x, y) and normalised, or None when it is nearly vertical or zero."""
    full = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    flat = math.hypot(v[0], v[1])
    if full <= 1e-12 or flat < _DEGENERATE * full:
        return None
    return (v[0] / flat, v[1] / flat)


def facing_deg(fwd_xyz, char_xyz, cam_xyz):
    """How the character faces the camera, in degrees (-180, 180], from world points and vectors.

    `fwd_xyz` is the character's forward direction in world space, `char_xyz` the world position of its facing
    source and `cam_xyz` the camera's. The angle is taken against the line of sight (character to camera), not the
    camera's view axis, because that is what the lens sees: at a frame edge the two differ by up to 30 degrees.
    0 faces the camera, +90 is profile facing screen right, -90 profile left, 180 has its back to the lens.
    Returns None when the camera is nearly straight above or below the character, or forward is nearly vertical."""
    v = _flat(tuple(c - p for c, p in zip(cam_xyz, char_xyz)))
    f = _flat(tuple(fwd_xyz))
    if v is None or f is None:
        return None
    r = (-v[1], v[0])  # screen right, as seen from the character's spot
    return _wrap(math.degrees(math.atan2(f[0] * r[0] + f[1] * r[1], f[0] * v[0] + f[1] * v[1])))


def facing_label(deg, bin_deg: float = 22.5) -> str:
    """The nearest of FACING_TARGETS within `bin_deg` degrees, "unknown" for None."""
    if deg is None:
        return "unknown"
    best = min(FACING_TARGETS, key=lambda k: abs(ang_diff(deg, FACING_TARGETS[k])))
    return best if abs(ang_diff(deg, FACING_TARGETS[best])) <= bin_deg else "unknown"


def facing_target(value):
    """A facing target as degrees (-180, 180]: a label from FACING_TARGETS (spaces and hyphens read as
    underscores), or a number, or a numeric string. None when it is none of those."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _wrap(float(value)) if math.isfinite(value) else None
    if isinstance(value, str):
        key = value.strip().lower().replace(" ", "_").replace("-", "_")
        if key in FACING_TARGETS:
            return FACING_TARGETS[key]
        try:
            n = float(value)
        except ValueError:
            return None
        return _wrap(n) if math.isfinite(n) else None
    return None


def angle_stats(angles):
    """`{"median", "min", "max", "spread"}` of angles in degrees, or None for no angles. The median is the
    reading that sits closest to all the others (a circular median, refined by the readings within 90 degrees
    of it), so a character who faces the back (readings of 175 and -175) is not split in two and a cut between
    two opposite facings does not land between them. `min` and `max` are the extremes around the circular mean;
    `spread` is the most any reading is from the median."""
    a = [x for x in angles if x is not None]
    if not a:
        return None
    centre = math.degrees(math.atan2(sum(math.sin(math.radians(x)) for x in a),
                                     sum(math.cos(math.radians(x)) for x in a)))
    off = [ang_diff(x, centre) for x in a]
    best = min(a, key=lambda x: sum(abs(ang_diff(y, x)) for y in a))
    near = [ang_diff(y, best) for y in a if abs(ang_diff(y, best)) <= 90]
    med = _wrap(best + median(near))
    return {"median": med, "min": _wrap(centre + min(off)), "max": _wrap(centre + max(off)),
            "spread": max(abs(ang_diff(x, med)) for x in a)}
