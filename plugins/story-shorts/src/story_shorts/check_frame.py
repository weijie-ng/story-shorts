"""`story-shorts check-frame <frame>`: measure a still for the reviewer, free, with no model call.

Reviewers judged sizes and positions by eye and contradicted each other between rounds. This command gives the
same numbers every time and writes them to qc/frames/<name>.json and .md, so a verdict can be checked against them.

What it does not do: find a subject. The reviewer reads a labelled grid (`--grid`) and gives each box as
percentages of the frame (`--box NAME=LEFT,TOP,RIGHT,BOTTOM`); the command measures the boxes.
"""
import json
import re
from pathlib import Path

from story_shorts import folders
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.review import Flag, write_report

FRAMES = f"{folders.FRAMES}/frames.json"
REFS = f"{folders.REFERENCES}/refs.json"
OUT = "qc/frames"
SCALE_TOLERANCE = 10.0  # percent: a measured height ratio further than this from the height_cm ratio is flagged
MOSTLY_INSIDE = 0.5  # a box with at least this share of its area inside a zone is a medium flag, not a low one
SHAPE_TOLERANCE = 0.02  # a frame whose ratio is within 2% of the film's has its shape (models' native sizes)
LETTERBOX_RATIO = 2.39
# The shift of a frame's set pieces from where the image it was made from has them (alignment.patch_shifts), in percent
# of the frame's width. The two limits are the reviewer's rule from before it was measured (a set piece 2 to 5% from its
# place is a should-fix, more than 5% a must-fix). The measure is NOT calibrated: on 192 first and last pairs of 96
# restyled takes of one 9:16 film against the clay drawings they were made from, the shift it found was 13% in the
# median pair for pairs the film's own layout check passed and for pairs it flagged alike, because a restyle redraws
# the set (the material's own texture, different background pieces) so far that the patches mostly match something else;
# a shift of 3, 6 and 10% put on the same pairs came back as 13% too. The same measure on a picture against a shifted copy of itself reads
# the shift to a tenth of a percent. So it only reports (SHIFT_FLAGGED False) until it is tuned on frames an image model
# made from a render, which this film has none of. Change these here only; the reviewer skill quotes them.
SHIFT_SHOULD_FIX_PCT = 2.0
SHIFT_MUST_FIX_PCT = 5.0
SHIFT_MIN_PATCHES = 6  # fewer patches with a trusted match: "not enough set features to measure", no flag
SHIFT_MIN_AGREE = 2  # patches over a limit, in one frame, for it to be flagged at that level (one stray patch is not a move)
SHIFT_FLAGGED = False  # whether a shift over a limit is a Flag; False: the numbers are only reported
SHIFT_BASIS = "192 first and last pairs of one 9:16 film's takes against their clay drawings"
_BOX_FORM = ("NAME=LEFT,TOP,RIGHT,BOTTOM (percentages of the frame, 0 to 100, LEFT < RIGHT and TOP < BOTTOM), "
             "for example hero=30,20,60,80")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

# 9:16 interface zones as (left, top, right, bottom) percentages of the frame. They come from the director
# skill's story-structure.md ("Safe zones on a vertical 1080x1920 frame"): roughly the top 120 px, the bottom
# 300-350 px and the right 120-160 px. Those are third-party estimates (Kapwing, Reap), not platform rules, so
# the outer edge of each range is used and the flags stay low or medium: never high. Change them here only.
ZONES = {
    "top": (0.0, 0.0, 100.0, 120 / 1920 * 100),
    "bottom": (0.0, 100 - 350 / 1920 * 100, 100.0, 100.0),
    "right": (100 - 160 / 1080 * 100, 0.0, 100.0, 100.0),
}


# ---------------------------------------------------------------- pure maths

def has_shape(size: tuple[int, int], aspect: str) -> bool:
    """Whether (width, height) is within SHAPE_TOLERANCE of the film's aspect ("9:16"). Image models return
    their own native sizes (572 x 1024, 768 x 1376), never exactly 9:16, and a remake comes back the same."""
    aw, ah = (int(n) for n in aspect.split(":"))
    return abs(size[0] * ah / (size[1] * aw) - 1) <= SHAPE_TOLERANCE


SIZE_NOTE = "note: pixel size:"  # starts the advisory line, so `run` can print it


def size_advisory(root: Path, name: str) -> str:
    """One line when the latest paid image job `name` was recorded as off in pixel size (the backend returned a size
    its model record does not list); "" otherwise. Advice only: it is not a flag and changes no verdict."""
    from story_shorts import spend

    lines = [e for e in spend.entries(root) if e.get("task") == "image" and e.get("item") == name]
    off = lines[-1] if lines and "size" in (lines[-1].get("off") or []) else None
    if off is None:
        return ""
    expected = " or ".join((off.get("asked") or {}).get("expected_px") or ["?"])
    return (f"{SIZE_NOTE} the job's spend line says this image came back {(off.get('got') or {}).get('size', '?')} at "
            f"{(off.get('asked') or {}).get('size', 'its size')}, where {off.get('model', 'its model')} is listed "
            f"at {expected}: the backend may have changed its sizes; run story-shorts doctor --live --route image")


def letterbox_band(size: tuple[int, int]) -> tuple[float, float]:
    """(top, bottom) of the 2.39 picture band as percentages of the frame height."""
    w, h = size
    bar = (1 - (w / LETTERBOX_RATIO) / h) / 2 * 100
    return round(bar, 2), round(100 - bar, 2)


def parse_box(text: str) -> dict:
    """{"name", "left", "top", "right", "bottom"} from `NAME=LEFT,TOP,RIGHT,BOTTOM`, or a ProjectError."""
    name, _, nums = text.partition("=")
    parts = nums.split(",")
    values = None
    if len(parts) == 4:
        try:
            values = [float(p) for p in parts]
        except ValueError:
            values = None
    ok = bool(_NAME.match(name)) and values is not None
    if ok:
        left, top, right, bottom = values
        ok = all(0 <= v <= 100 for v in values) and left < right and top < bottom
    if not ok:
        raise ProjectError(f"box {text!r} is not valid: write it as {_BOX_FORM}")
    return {"name": name, "left": left, "top": top, "right": right, "bottom": bottom}


def measure(box: dict, size: tuple[int, int]) -> dict:
    """A box's height and width as fractions of the frame, and its distance from each edge in percent."""
    h = (box["bottom"] - box["top"]) / 100
    w = (box["right"] - box["left"]) / 100
    return {**box, "height": round(h, 4), "width": round(w, 4),
            "height_px": round(h * size[1]), "width_px": round(w * size[0]),
            "edges": {"left": round(box["left"], 2), "top": round(box["top"], 2),
                      "right": round(100 - box["right"], 2), "bottom": round(100 - box["bottom"], 2)}}


def zone_share(box: dict, zone: tuple) -> float:
    """The share (0 to 1) of the box's area that lies inside the zone."""
    zl, zt, zr, zb = zone
    w = min(box["right"], zr) - max(box["left"], zl)
    h = min(box["bottom"], zb) - max(box["top"], zt)
    if w <= 1e-9 or h <= 1e-9:
        return 0.0
    return w * h / ((box["right"] - box["left"]) * (box["bottom"] - box["top"]))


def zone_overlaps(box: dict) -> dict:
    return {name: round(zone_share(box, z), 4) for name, z in ZONES.items()}


# ---------------------------------------------------------------- inputs

def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _frame_jobs(root: Path) -> list[dict]:
    data = _read_json(root / FRAMES)
    return [j for j in (data or {}).get("jobs", []) if isinstance(j, dict) and "id" in j and "out" in j]


def frame_slot(root: Path, name: str) -> "tuple[str, str] | None":
    """(shot id, "first" or "last") for the frame a shot of 05_prompts/shots.json lists, or None when no shot
    does. `name` is a job id of 04_frames/frames.json or, for an image that is no job, its report name. The job
    to shot table is `look_light.frame_job_shots`: a job counts by its id or by the stem of its `out`, and an
    edit of a frame counts as that frame. A shot's `frames` list is its start frame then its end frame; a chained
    shot starts from the last picture of the shot before it, so only its end frame is an input."""
    from story_shorts import look_light

    spec = _read_json(root / folders.PROMPTS / "shots.json")
    if not isinstance(spec, dict):
        return None
    jobs = _frame_jobs(root)
    if not any(j["id"] == name for j in jobs):
        jobs = [*jobs, {"id": name, "out": ""}]
    try:
        sid, role = look_light.frame_job_shots(root, spec, jobs).get(name) or (None, None)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if role is None:
        return None
    shot = look_light.merged(spec, sid)
    if shot.get("route") in ("blender", "driver") or (role == "start" and shot.get("chain")):
        return None
    return sid, "first" if role == "start" else "last"


def render_for(root: Path, name: str) -> "Path | None":
    """The clay still (`clay <shot> --stills`) that the frame `name` was made to match: the first still for a
    shot's start frame, the last for its end frame. None when no shot lists the frame, or its stills are not
    rendered (a location with no blockout for that camera has none). Any frames shot has this, still camera or
    moving."""
    from story_shorts import clay
    slot = frame_slot(root, name)
    if slot is None:
        return None
    sid, which = slot
    s = clay.stills_paths(root, sid)
    path = s.first if which == "first" else s.last
    return path if s.json.is_file() and path.is_file() else None


def resolve_frame(root: Path, frame: str) -> tuple[str, Path]:
    """(name, image path) for a job id of 04_frames/frames.json or an image path inside the film."""
    jobs = _frame_jobs(root)
    for job in jobs:
        if job["id"] == frame:
            path = root / job["out"]
            if not path.is_file():
                raise ProjectError(f"frame {frame}: {job['out']} does not exist yet; make the frame first")
            return frame, path
    for candidate in (Path(frame), root / frame):
        if candidate.is_file():
            path = candidate.resolve()
            if not path.is_relative_to(root.resolve()):
                raise ProjectError(f"{frame} is outside the film folder; check-frame measures images inside the film")
            return _path_name(path, root), path
    known = ", ".join(str(j["id"]) for j in jobs) or "none yet"
    raise ProjectError(f"{frame!r} is neither a job id in {FRAMES} nor an image in the film; known frame ids: {known}")


def _path_name(path: Path, root: Path) -> str:
    """The report name of an image given by path: its path inside the film, so two characters' pose-sheet.png
    do not overwrite each other. An image that is a frame job's output keeps the job's id."""
    here = root.resolve()
    for job in _frame_jobs(root):
        if (root / job["out"]).resolve() == path:
            return str(job["id"])
    return path.relative_to(here).with_suffix("").as_posix().replace("/", "_")


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("._") or "frame"


def lineup_heights(root: Path) -> dict:
    """{lower-case name: height_cm} for the items of the scale line-up job in refs.json that have a height.
    An item is known by its `name`, its image's folder name and its image's file name without extension."""
    return _lineup_sizes(root, "height_cm")


def lineup_widths(root: Path) -> dict:
    """The same for the items sized by `width_cm` alone (a small prop). They are compared by box width."""
    return {k: v for k, v in _lineup_sizes(root, "width_cm").items() if k not in lineup_heights(root)}


def _lineup_sizes(root: Path, field: str) -> dict:
    data = _read_json(root / REFS)
    out = {}
    for job in (data or {}).get("jobs", []):
        if not isinstance(job, dict) or not isinstance(job.get("lineup"), dict):
            continue
        every = [i for i in job["lineup"].get("items", []) if isinstance(i, dict)]
        stems = [Path(str(i.get("image", ""))).stem.lower() for i in every]
        for item, stem in zip(every, stems):
            if not _usable_height(item.get(field)):
                continue
            image = Path(str(item.get("image", "")))
            # a stem shared by several items (hero.png) would match the wrong one, so it is not a key
            keys = (item.get("name"), image.parent.name, stem if stems.count(stem) == 1 else None)
            for key in keys:
                if key:
                    out.setdefault(str(key).lower(), float(item[field]))
        break
    return out


def _usable_height(value) -> bool:
    """A number above 0 that is not a bool: a bad height is skipped like a missing one, not divided by."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def compare_scale(measured: list[dict], heights: dict, widths: dict | None = None,
                  size: tuple[int, int] = (1, 1)) -> list[dict]:
    """For each pair of boxes whose names are in the line-up: measured ratio of heights, expected ratio of
    `height_cm`, and the difference in percent. The shorter thing is first, so the ratio is at most 1.
    A thing sized only by `width_cm` (in `widths`) is measured by its box width, in pixels of `size`."""
    widths = widths or {}
    known = []
    for b in measured:
        key = b["name"].lower()
        if key in heights:
            known.append((b, heights[key], b["height"] * size[1]))
        elif key in widths:
            known.append((b, widths[key], b["width"] * size[0]))
    out = []
    for i, first in enumerate(known):
        for second in known[i + 1:]:
            (a, cm_a, px_a), (b, cm_b, px_b) = sorted((first, second), key=lambda t: t[1])
            got, want = px_a / px_b, cm_a / cm_b
            diff = (got / want - 1) * 100
            out.append({"pair": f"{a['name']} to {b['name']}", "measured": round(got, 3),
                        "expected": round(want, 3), "difference_pct": round(diff, 1),
                        "flag": abs(diff) > SCALE_TOLERANCE})
    return out


# ---------------------------------------------------------------- the grid

def _draw_grid_on(img) -> None:
    """Draw the grid (see draw_grid) on an RGB image, in place."""
    from PIL import ImageDraw, ImageFont

    w, h = img.size
    size = max(12, round(min(w, h) / 45))
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:  # Pillow before 10.1 has only the small bitmap font
        font = ImageFont.load_default()
    draw = ImageDraw.Draw(img)
    for pct in range(0, 101, 10):
        x, y = min(round(w * pct / 100), w - 1), min(round(h * pct / 100), h - 1)
        colour = (255, 0, 200) if pct == 50 else (0, 220, 255)
        draw.line([(x, 0), (x, h)], fill=colour, width=1)
        draw.line([(0, y), (w, y)], fill=colour, width=1)
        for at in ((min(x + 3, w - size * 3), 2), (2, min(y + 2, h - size - 2))):
            label = f"{pct}%"
            draw.rectangle(draw.textbbox(at, label, font=font), fill=(0, 0, 0))
            draw.text(at, label, fill=(255, 255, 255), font=font)
    tick = max(4, round(min(w, h) / 80))
    for pct in range(0, 101, 2):  # short ticks every 2% on the edges, so a small prop's box can be read tightly
        x, y = min(round(w * pct / 100), w - 1), min(round(h * pct / 100), h - 1)
        for xy in (((x, h - tick), (x, h)), ((x, 0), (x, tick)), ((0, y), (tick, y)), ((w - tick, y), (w, y))):
            draw.line(xy, fill=(255, 255, 0), width=1)


def draw_grid(src: Path, out: Path) -> None:
    """A copy of the image with a line every 10 % of its width and height, each labelled with its percentage, and
    a short tick on the edges every 2 %."""
    from PIL import Image

    with Image.open(src) as im:
        img = im.convert("RGB")
    _draw_grid_on(img)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)


PANEL_LONG = 800  # the long side of each overlay panel, in pixels
LABEL_H = 16  # the label strip above each panel


def _arrow_colour(shift: float) -> tuple:
    return (255, 60, 60) if shift > SHIFT_MUST_FIX_PCT else (255, 200, 0) if shift > SHIFT_SHOULD_FIX_PCT else (60, 230, 90)


def draw_overlay(frame: Path, other: Path, out: Path, patches=()) -> bool:
    """Write `out`: the frame, the other image (scaled to the frame's size) and their 50/50 blend side by side,
    each with a label strip above; the blend has the grid of draw_grid, so a shift is counted in percent of the
    width. An image of another shape is scaled to fit inside the frame, centred on black, never stretched, so a
    set piece keeps its proportions and a distance read on the grid stays true. `patches` (from shift_report) are
    drawn on the blend as an arrow from where each trusted patch sits in the frame to where it matches in the
    other image, green within SHIFT_SHOULD_FIX_PCT, amber within SHIFT_MUST_FIX_PCT, red beyond, the three largest
    labelled in percent. Returns whether the two images have the same shape within SHAPE_TOLERANCE."""
    from PIL import Image, ImageDraw

    with Image.open(frame) as a, Image.open(other) as b:
        one, two = a.convert("RGB"), b.convert("RGB")
    same = abs(two.size[0] * one.size[1] / (two.size[1] * one.size[0]) - 1) <= SHAPE_TOLERANCE
    if same:
        two = two.resize(one.size, Image.LANCZOS)
    else:
        k = min(one.size[0] / two.size[0], one.size[1] / two.size[1])
        fit = two.resize((max(1, round(two.size[0] * k)), max(1, round(two.size[1] * k))), Image.LANCZOS)
        two = Image.new("RGB", one.size, (0, 0, 0))
        two.paste(fit, ((one.size[0] - fit.size[0]) // 2, (one.size[1] - fit.size[1]) // 2))
    blend = Image.blend(one, two, 0.5)
    k = PANEL_LONG / max(one.size)
    panel = (max(1, round(one.size[0] * k)), max(1, round(one.size[1] * k)))
    panels = [im.resize(panel, Image.LANCZOS) for im in (one, two, blend)]
    _draw_grid_on(panels[2])
    _draw_shifts(panels[2], patches)
    sheet = Image.new("RGB", (panel[0] * 3, panel[1] + LABEL_H), (0, 0, 0))
    draw = ImageDraw.Draw(sheet)
    for i, (im, label) in enumerate(zip(panels, ("frame", "render", "blend"))):
        sheet.paste(im, (i * panel[0], LABEL_H))
        draw.text((i * panel[0] + 4, 2), label, fill=(255, 255, 255))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return same


def _draw_shifts(img, patches) -> None:
    """The arrows of `draw_overlay` on one panel, in place."""
    from PIL import ImageDraw

    used = [p for p in patches if p["used"]]
    if not used:
        return
    draw = ImageDraw.Draw(img)
    w, h = img.size
    biggest = sorted(used, key=lambda p: -p["shift_pct"])[:3]
    for p in used:
        l, t, r, b = p["box"]
        x, y = (l + r) / 200 * w, (t + b) / 200 * h
        end = (x + p["dx_pct"] / 100 * w, y + p["dy_pct"] / 100 * h)
        colour = _arrow_colour(p["shift_pct"])
        draw.line([(x, y), end], fill=colour, width=2)
        draw.ellipse([x - 3, y - 3, x + 3, y + 3], fill=colour)
        if p in biggest:
            at = (min(end[0] + 4, w - 40), min(max(end[1], 2), h - 14))
            draw.rectangle(draw.textbbox(at, f"{p['shift_pct']:.1f}%"), fill=(0, 0, 0))
            draw.text(at, f"{p['shift_pct']:.1f}%", fill=colour)


# ---------------------------------------------------------------- the shift against a render

def _read_bgr(path: Path):
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        return np.array(im.convert("RGB"))[:, :, ::-1].copy()


def shift_report(frame: Path, other: Path, ignore=()) -> dict:
    """How far the frame's set pieces sit from where `other` has them (alignment.patch_shifts, which reads the
    pictures as draw_overlay lays them): {"patches", "n_textured", "n_used", "enough", "median_dx", "median_dy",
    "median_pct", "p90_pct", "over_should", "over_must", "worst" (the three largest of the trusted patches)}.
    `ignore` are boxes of parse_box whose patches are left out. The medians are None without a trusted patch."""
    import numpy as np

    from story_shorts.alignment import patch_shifts

    boxes = [(b["left"], b["top"], b["right"], b["bottom"]) for b in ignore]
    patches, _ = patch_shifts(_read_bgr(frame), _read_bgr(other), ignore=boxes)
    used = [p for p in patches if p["used"]]
    sh = np.array([p["shift_pct"] for p in used]) if used else np.zeros(0)
    some = bool(used)
    return {"patches": patches, "n_textured": len(patches), "n_used": len(used), "enough": len(used) >= SHIFT_MIN_PATCHES,
            "median_dx": round(float(np.median([p["dx_pct"] for p in used])), 2) if some else None,
            "median_dy": round(float(np.median([p["dy_pct"] for p in used])), 2) if some else None,
            "median_pct": round(float(np.median(sh)), 2) if some else None,
            "p90_pct": round(float(np.percentile(sh, 90)), 2) if some else None,
            "over_should": int((sh > SHIFT_SHOULD_FIX_PCT).sum()), "over_must": int((sh > SHIFT_MUST_FIX_PCT).sum()),
            "worst": sorted(used, key=lambda p: -p["shift_pct"])[:3]}


def shift_flags(report: dict) -> list:
    """The flags of a shift report: medium when SHIFT_MIN_AGREE or more trusted patches are over SHIFT_SHOULD_FIX_PCT,
    high when that many are over SHIFT_MUST_FIX_PCT, none when the measure is not enough (too few patches) or is not
    flagged yet (SHIFT_FLAGGED)."""
    if not SHIFT_FLAGGED or not report["enough"]:
        return []
    where = ", ".join(f"({p['box'][0]:.0f}%, {p['box'][1]:.0f}%) {p['shift_pct']:.1f}%" for p in report["worst"][:2])
    if report["over_must"] >= SHIFT_MIN_AGREE:
        return [Flag("shift", "high", f"{report['over_must']} set-piece patches are more than {SHIFT_MUST_FIX_PCT:g}% of the "
                                      f"frame width from their place in the render (worst, left and top of the patch: {where}): "
                                      "remake the frame")]
    if report["over_should"] >= SHIFT_MIN_AGREE:
        return [Flag("shift", "medium", f"{report['over_should']} set-piece patches are more than {SHIFT_SHOULD_FIX_PCT:g}% of the "
                                        f"frame width from their place in the render (worst, left and top of the patch: {where})")]
    return []


# ---------------------------------------------------------------- the check

def _table(head: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return lines + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]


def _shift_notes(report: dict, ignored: list) -> list[str]:
    n = report["n_used"]
    if not report["enough"]:
        return [f"shift: not enough set features to measure ({n} patches with a trusted match, at least "
                f"{SHIFT_MIN_PATCHES} are needed): a plain, blurred or redrawn picture has too few"]
    status = ("flagged over the limits" if SHIFT_FLAGGED else
              f"measured, not yet a flag: the limits are only the reviewer's rule, not tuned (on {SHIFT_BASIS} the "
              "shift of an untouched pair was 13% in the median, so a restyled picture's number is a lead, not a verdict)")
    out = [f"shift: median {report['median_dx']:+.1f}% of the width right and {report['median_dy']:+.1f}% of the height down "
           f"over {n} of {report['n_textured']} textured patches; {report['over_should']} over {SHIFT_SHOULD_FIX_PCT:g}%, "
           f"{report['over_must']} over {SHIFT_MUST_FIX_PCT:g}%; {status}",
           "shift: it measures where set pieces sit, not how they are drawn, and a character the render does not have "
           "(or one that moved) differs as well: leave one out with --ignore NAME=LEFT,TOP,RIGHT,BOTTOM"]
    if ignored:
        out.append(f"shift: left out: {', '.join(ignored)}")
    return out


def check_frame(root, frame: str, *, grid: bool = False, boxes=(), over: "str | None" = None, ignore=()) -> Path:
    """Measure a frame, write qc/frames/<name>.json and .md (and `<name>_grid.png` with `grid`, `<name>_over.png`
    with `over`, a job id or an image in the film to lay the frame over, or the render it was made from, found by
    render_for). With an image to lay it over, the shift of the frame's set pieces from theirs is measured too
    (shift_report; `ignore` are boxes, as `boxes`, left out of it, for a character the render does not have);
    returns the .md."""
    from PIL import Image

    root = Path(root)
    skip = [parse_box(b) for b in ignore]
    parsed = [parse_box(b) for b in boxes]
    names = [b["name"].lower() for b in parsed]
    if len(set(names)) != len(names):
        raise ProjectError("two boxes have the same name: give each --box its own NAME")
    frame_name, path = resolve_frame(root, frame)
    name = _slug(frame_name)
    cfg = load_config(root)
    try:
        with Image.open(path) as im:
            size = im.size
    except OSError:
        raise ProjectError(f"{path.name} is not an image") from None
    flags, notes, summary = [], [], []
    shape_ok = has_shape(size, cfg.aspect)
    notes.append(f"image {size[0]} x {size[1]}; the film is {cfg.aspect}: "
                 f"{'the frame has its shape' if shape_ok else 'the frame does NOT have its shape'}")
    if not shape_ok:
        flags.append(Flag("shape", "medium", f"the frame is {size[0]} x {size[1]}, not {cfg.aspect}: "
                                             "remake it in the film's shape"))
    advisory = size_advisory(root, name)
    if advisory:
        notes.append(advisory)
    band = None
    if cfg.letterbox:
        band = letterbox_band(size)
        notes.append(f"2.39 letterbox: the picture band runs from {band[0]:.1f}% to {band[1]:.1f}% of the height")
    here = root.resolve()
    result = {"image": path.relative_to(here).as_posix() if path.is_relative_to(here) else str(path),
              "size": list(size), "aspect": cfg.aspect, "shape_ok": shape_ok,
              "letterbox_band": list(band) if band else None}
    if grid:
        out = root / OUT / f"{name}_grid.png"
        draw_grid(path, out)
        result["grid"] = out.relative_to(root).as_posix()
        notes.append(f"grid: {result['grid']} (a labelled line every 10% of the width and height, short ticks on the edges every 2%)")
    render = None
    if over:
        _, other = resolve_frame(root, over)
    else:
        slot = frame_slot(root, frame_name)
        render = render_for(root, frame_name)
        if render is not None:
            other = render
            notes.append(f"render: {render.relative_to(root).as_posix()} (found for shot {slot[0]}, "
                         f"{slot[1]} frame); the overlay below is laid over it")
        elif slot is not None:
            notes.append("no render to measure this frame against: the location has no blockout for this shot's "
                         "camera; layout can build a single-camera blockout (free) and `story-shorts clay "
                         f"{slot[0]} --stills` renders the stills, so the frame can be checked")
    if over or render is not None:
        out = root / OUT / f"{name}_over.png"
        try:
            shift = shift_report(path, other, skip)
            same = draw_overlay(path, other, out, shift["patches"])
        except OSError:
            raise ProjectError(f"{over or other.name} is not an image") from None
        result["overlay"] = out.relative_to(root).as_posix()
        notes.append(f"overlay: {result['overlay']} (the frame, the image it was made from, and a 50/50 blend; "
                     "a set piece in a different place or drawn differently shows double)")
        shown = {k: v for k, v in shift.items() if k != "patches"}
        shown.update(against=other.relative_to(here).as_posix() if other.is_relative_to(here) else str(other),
                     flagged=SHIFT_FLAGGED, ignored=[b["name"] for b in skip],
                     patches=[p for p in shift["patches"] if p["used"]])
        result["shift"] = shown
        flags += shift_flags(shift)
        notes += _shift_notes(shift, [b["name"] for b in skip])
        if shift["worst"]:
            summary += ["Shift of set pieces from the render (percent of the frame width):", ""]
            summary += _table(["Patch (left, top, right, bottom %)", "Right", "Down", "Shift", "Match"],
                              [[", ".join(f"{v:.0f}" for v in p["box"]), f"{p['dx_pct']:+.1f}% of width",
                                f"{p['dy_pct']:+.1f}% of height", f"{p['shift_pct']:.1f}%", f"{p['conf']:.2f}"]
                               for p in shift["worst"]]) + [""]
        if not same:
            notes.append("the two images differ in shape: the overlay fits the second inside the frame, centred on black, "
                         "so only the area they share can be compared")
    measured = [measure(b, size) for b in parsed]
    if measured:
        summary += _table(["Box", "Height", "Width", "Left", "Top", "Right", "Bottom"], [
            [m["name"], f"{m['height']:.3f} ({m['height_px']} px)", f"{m['width']:.3f} ({m['width_px']} px)",
             *(f"{m['edges'][e]:.1f}%" for e in ("left", "top", "right", "bottom"))] for m in measured])
        summary.append("")
        notes.append("height and width are fractions of the frame; left, top, right and bottom are the box's "
                     "distance from that edge as a percentage of the frame")
    result["boxes"] = measured
    pairs = compare_scale(measured, lineup_heights(root), lineup_widths(root), size)
    if pairs:
        summary += _table(["Pair", "Measured ratio", "Expected ratio", "Difference"],
                          [[p["pair"], p["measured"], p["expected"], f"{p['difference_pct']:+.1f}%"] for p in pairs])
        summary.append("")
        notes.append("the ratios compare sizes as drawn (box height; box width for a thing sized only by width_cm), "
                     "so they hold only when both things stand at the same distance from the camera, upright and "
                     "uncropped")
        for p in pairs:
            if p["flag"]:
                flags.append(Flag("scale", "medium", f"{p['pair']}: measured {p['measured']}, expected {p['expected']} "
                                  f"from the line-up sizes in {REFS}, {p['difference_pct']:+.1f}% (limit {SCALE_TOLERANCE:g}%)"))
    elif len(measured) >= 2:
        notes.append(f"no two boxes are named like items of the line-up in {REFS} (an item with neither height_cm "
                     "nor width_cm is not compared), so no size comparison was made")
    result["scale"] = pairs
    zones = {}
    if cfg.aspect == "9:16" and measured:
        rows = []
        for m in measured:
            shares = zone_overlaps(m)
            zones[m["name"]] = shares
            rows.append([m["name"], *(f"{shares[z]:.0%}" for z in ZONES)])
            for z, share in shares.items():
                if share > 0:
                    flags.append(Flag("safe-zone", "medium" if share >= MOSTLY_INSIDE else "low",
                                      f"{m['name']}: {share:.0%} of the box is inside the {z} zone (an estimate, "
                                      "so a should-fix unless a key shape is clearly inside)"))
        summary += _table(["Box", *(f"In {z} zone" for z in ZONES)], rows) + [""]
        notes.append("zones are third-party estimates of the platform interface (top 120 px, bottom 350 px, right "
                     "160 px of 1080 x 1920; see story-structure.md in the director skill)")
    result["zones"] = zones
    from story_shorts import face_hooks  # lazy: only a photoreal film or one with real people runs it

    face_flags, face_notes, faces_found = face_hooks.frame_hook(root, frame_name, path)
    flags += face_flags
    notes += face_notes
    if faces_found is not None:
        result["faces"] = faces_found
    write_report(root, "frames", name, flags, {**result, "summary": "\n".join(summary).rstrip(), "notes": notes})
    return root / OUT / f"{name}.md"


# ---------------------------------------------------------------- CLI

def register(sub) -> None:
    p = sub.add_parser("check-frame", help="Measure a frame's shape, box sizes and safe-zone overlap (free).")
    p.add_argument("frame", help=f"a job id in {folders.FRAMES}/frames.json, or an image path inside the film")
    p.add_argument("--grid", action="store_true",
                   help="also write qc/frames/<name>_grid.png: the frame with a labelled line every 10%% and short "
                        "ticks on the edges every 2%%")
    p.add_argument("--box", action="append", default=[], metavar="NAME=LEFT,TOP,RIGHT,BOTTOM",
                   help="a box in percentages of the frame (repeatable); names that match the scale line-up are "
                        "compared with its height_cm (box height) or, for a thing sized only by width_cm, its "
                        "width_cm (box width)")
    p.add_argument("--ignore", action="append", default=[], metavar="NAME=LEFT,TOP,RIGHT,BOTTOM",
                   help="a box in percentages of the frame (repeatable) left out of the shift measure, for a character "
                        "the render does not have; same form as --box")
    p.add_argument("--over", metavar="IMAGE",
                   help="also write qc/frames/<name>_over.png: this frame, IMAGE and a 50/50 blend side by side; "
                        "IMAGE is a job id or an image in the film, for example the stills render the frame was made from")


def run(args) -> int:
    root = find_root()
    md = check_frame(root, args.frame, grid=args.grid, boxes=args.box, over=args.over, ignore=args.ignore)
    data = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    print(f"{args.frame}: {data['size'][0]} x {data['size'][1]}, "
          f"{'has' if data['shape_ok'] else 'does NOT have'} the film's shape ({data['aspect']})")
    for note in data.get("notes", []):
        if note.startswith((SIZE_NOTE, "faces:")):
            print(f"  {note}")
    if data.get("letterbox_band"):
        print(f"  2.39 picture band: {data['letterbox_band'][0]:.1f}% to {data['letterbox_band'][1]:.1f}% of the height")
    for m in data["boxes"]:
        e = m["edges"]
        print(f"  {m['name']}: height {m['height']:.3f}, width {m['width']:.3f}; from the left {e['left']:.1f}%, "
              f"top {e['top']:.1f}%, right {e['right']:.1f}%, bottom {e['bottom']:.1f}%")
    for p in data["scale"]:
        print(f"  {p['pair']}: measured {p['measured']}, expected {p['expected']}, {p['difference_pct']:+.1f}%"
              f"{'  SCALE FLAG' if p['flag'] else ''}")
    if data["scale"]:
        print("  (sizes as drawn, box height or box width for a width_cm item: valid only when both stand at "
              "the same distance from the camera, upright and uncropped)")
    for f in data["flags"]:
        print(f"  {f['severity'].upper()} [{f['category']}] {f['text']}")
    sh = data.get("shift")
    if sh:
        if sh["enough"]:
            print(f"  shift against {sh['against']}: median {sh['median_dx']:+.1f}% right, {sh['median_dy']:+.1f}% down; "
                  f"{sh['over_should']} of {sh['n_used']} patches over {SHIFT_SHOULD_FIX_PCT:g}%, {sh['over_must']} over "
                  f"{SHIFT_MUST_FIX_PCT:g}%{'' if sh['flagged'] else ' (measured, not yet a flag)'}")
        else:
            print(f"  shift against {sh['against']}: not enough set features to measure ({sh['n_used']} patches)")
    if data.get("grid"):
        print(f"Grid: {data['grid']}")
    if data.get("overlay"):
        print(f"Overlay: {data['overlay']}")
    print(f"Report: {md.relative_to(root).as_posix()}")
    return 0
