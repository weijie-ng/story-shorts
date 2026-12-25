"""`story-shorts check-props [prop ...]`: every key prop in every shot it appears in, one row per prop beside its
reference, with how large the take drew it against the plan. Free and local.

The plan is the prop's mask: the driver render's own (driver/masks/<prop>/) or, for a shot with a .blend, one rendered
here in Blender (render_prop_masks.py). The picture is the kept take, else the newest, at the drawing where the plan
shows most of the prop. The take's prop is separated from its background by GrabCut started from the plan's place, so
the width is an estimate: a lead to look at on the sheet, never a verdict. `--box` gives the take's box by eye instead.

Writes qc/props/sheet.png and qc/props/props.json and .md."""
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from story_shorts import clay, driver_files, folders, media, shot_fields
from story_shorts.project import ProjectError, find_root, load_config

OUT = "qc/props"
SHEET = f"{OUT}/sheet.png"
SCRIPT = Path(__file__).resolve().parent / "blender_scripts" / "render_prop_masks.py"
MARGIN = 0.15  # of the box, around each crop on the sheet
CELL_H = 240
PER_LINE = 8  # cells before a prop's row wraps
MIN_SIDE = 12  # a prop narrower or lower than this many pixels in the plan is too small to measure
MIN_CONTRAST = 8  # the least distance in Lab between the prop's middle and its surroundings for an outline to be read
SHAPE_TOLERANCE = 0.02  # a picture whose width/height is further than this from the plan's cannot be laid over it


def _norm(name: str) -> str:
    return re.sub(r"[\s_.-]+", "_", name.lower())


def mask_box(mask) -> "tuple | None":
    """(left, top, right, bottom) of the pixels set in a mask, or None."""
    import numpy as np

    ys, xs = np.nonzero(mask)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(xs) else None


def take_box(frame, mask) -> tuple:
    """(box, why): the box of the prop in `frame` (BGR), found by GrabCut started from where the plan's `mask` (same
    size) has it; (None, why) when it cannot be told from its background."""
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    left, top, right, bottom = mask_box(mask)
    small = min(right - left, bottom - top)
    if small < MIN_SIDE:
        return None, "too small to measure"
    pad = round(0.5 * max(right - left, bottom - top))
    x0, y0, x1, y1 = max(0, left - pad), max(0, top - pad), min(w, right + pad), min(h, bottom + pad)
    crop = np.ascontiguousarray(frame[y0:y1, x0:x1])
    planned = mask[y0:y1, x0:x1].astype(np.uint8)

    def disc(share):
        side = max(3, int(small * share)) | 1
        return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))

    core = cv2.erode(planned, disc(0.5))
    if not core.any():  # a ring, a thin diagonal stick, a prop cut in two: a fair box with no middle to read
        return None, "too thin to measure: use --box"
    guess = np.full(planned.shape, cv2.GC_PR_BGD, np.uint8)
    guess[cv2.dilate(planned, disc(0.3)) > 0] = cv2.GC_PR_FGD
    guess[core > 0] = cv2.GC_FGD
    for edge, inside_frame in ((guess[:2], y0 > 0), (guess[-2:], y1 < h), (guess[:, :2], x0 > 0),
                               (guess[:, -2:], x1 < w)):
        if inside_frame:
            edge[:] = cv2.GC_BGD
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).astype(np.float32)
    around = cv2.dilate(planned, disc(0.3)) == 0
    stands_out = around.any() and float(np.linalg.norm(lab[core > 0].mean(axis=0) - lab[around].mean(axis=0)))
    if not stands_out or stands_out < MIN_CONTRAST:
        return None, "cannot judge: it does not stand out from its background"
    cv2.setRNGSeed(0)
    cv2.grabCut(crop, guess, None, np.zeros((1, 65)), np.zeros((1, 65)), 5, cv2.GC_INIT_WITH_MASK)
    fg = np.isin(guess, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, disc(0.15))  # drop the speckle of a grainy background
    _, parts = cv2.connectedComponents(fg)
    mine = np.unique(parts[(core > 0) & (fg > 0)])
    box = mask_box(np.isin(parts, mine[mine > 0]))
    if box is None or ((box[0] <= 2 and x0 > 0) or (box[1] <= 2 and y0 > 0) or (box[2] >= x1 - x0 - 2 and x1 < w)
                       or (box[3] >= y1 - y0 - 2 and y1 < h)):
        return None, "cannot judge: it does not stand out from its background"
    return (box[0] + x0, box[1] + y0, box[2] + x0, box[3] + y0), ""


def parse_boxes(texts) -> dict:
    """{(shot, prop): box in percentages} from `SHOT:PROP=LEFT,TOP,RIGHT,BOTTOM`."""
    from story_shorts.check_frame import parse_box

    out = {}
    for text in texts:
        head, sep, numbers = text.partition("=")
        sid, colon, prop = head.partition(":")
        if not (sep and colon and sid and prop):
            raise ProjectError(f"--box {text!r} must be SHOT:PROP=LEFT,TOP,RIGHT,BOTTOM (percentages of the frame)")
        out[sid.strip(), prop.strip()] = parse_box(f"{prop}={numbers}")
    return out


# ---------------------------------------------------------------- the plan's masks

def _route(root, sid: str) -> str:
    return shot_fields.shot_entry(root, sid).get("route", "blender")


def plan_driver(root, sid: str) -> "driver_files.DriverPaths | None":
    """The driver files the shot's plan is read from: for a driver take the driver it was sent (None when the film
    holds it no longer: a later render is another plan), else the render on disk."""
    take = _take(Path(root), sid)
    if take and _route(root, sid) == "driver":
        from story_shorts.check_clip import driver_behind

        return driver_behind(root, sid, take[1], take[0])
    return driver_files.driver_paths(root, sid)


def driver_masks(root, sid: str, props) -> dict:
    """{prop: [(local frame, mask)]} from the mask folders, named like the props, of the shot's plan_driver."""
    from story_shorts.review import imread

    paths = plan_driver(root, sid)
    base = paths.masks if paths else None
    if base is None or not base.is_dir():
        return {}
    wanted = {_norm(p): p for p in props}
    out = {}
    for folder in sorted(base.iterdir()):
        prop = wanted.get(_norm(folder.name))
        if prop is None or not folder.is_dir():
            continue
        for path in sorted(folder.glob("f_*.png")):
            img = imread(path)
            if img is not None:
                out.setdefault(prop, []).append((int(path.stem.split("_")[1]), img[..., 2] > 127))
    return out


def _quiet(argv):
    """Run Blender with its log kept back (a line for every file it reads and writes), shown only when it fails."""
    from story_shorts import blender

    with tempfile.TemporaryFile() as log:  # a file: nothing has to drain a pipe while Blender is waited for
        done = blender._run_tethered(argv, log)
        if done.returncode != 0:
            log.seek(0)
            print(log.read().decode("utf-8", errors="replace"), end="", file=sys.stderr)
    return done


def blender_masks(root, sid: str, props) -> dict:
    """{prop: [(local frame, mask)]} rendered from the shot's .blend, kept in qc/props/_masks/<shot>/ until the
    .blend, the clay values, the props or the script change."""
    from story_shorts import blender, clay_ids, clay_values
    from story_shorts.review import imread

    root = Path(root)
    blend = clay.clay_paths(root, sid).blend
    values = root / clay_values.VALUES
    if not values.is_file():
        raise ProjectError(f"{clay_values.VALUES} is not there")
    out = root / OUT / "_masks" / sid
    aspect = load_config(root).aspect
    stamp = hashlib.sha256(b"".join(p.read_bytes() for p in (blend, values, SCRIPT))
                           + ",".join([aspect, *props]).encode("utf-8")).hexdigest()
    stamp_file = out / "stamp.txt"
    if not (stamp_file.is_file() and stamp_file.read_text(encoding="utf-8") == stamp):
        shutil.rmtree(out, ignore_errors=True)
        args = ["--out", out.resolve(), "--aspect", aspect, "--values", values.resolve(), "--props", ",".join(props)]
        code = blender.run_blender(root, SCRIPT, blend.resolve(), args, runner=_quiet)
        if code != 0:
            raise ProjectError(f"Blender exit code {code}")
        stamp_file.write_text(stamp, encoding="utf-8")
    info = json.loads((out / "ids.json").read_text(encoding="utf-8"))
    found: dict = {}
    for frame in info["frames"]:
        ids = clay_ids.id_map(imread(out / f"f_{frame:04d}.png")[..., ::-1])
        for i, prop in enumerate(info["props"], 1):
            found.setdefault(prop, []).append((frame, ids == i))
    return found


# ---------------------------------------------------------------- shots and pictures

def plan_masks(root: Path, sid: str, props, blender: bool = True) -> dict:
    """{prop: [(local frame, mask)]} of the plan the shot's take is made from: a driver shot's driver render, a
    blender shot's .blend (its driver masks when it has none). A frames shot has no plan, whatever an earlier route
    left behind. With `blender` False no .blend is rendered."""
    route = _route(root, sid)
    if route == "frames":
        return {}
    if route != "driver" and clay.clay_paths(root, sid).blend.is_file():
        return blender_masks(root, sid, props) if blender else {}
    return driver_masks(root, sid, props)


def _shots(root: Path) -> list:
    """The shot ids of shots.json that are generated, in order."""
    from story_shorts.check_clip import _spec

    return [s["id"] for s in _spec(root)["shots"]
            if isinstance(s, dict) and s.get("id") and not shot_fields.is_edit_only(s)]


def _named(root: Path, sid: str) -> set:
    """The props the shot's action (else its prompt) names."""
    from story_shorts import props
    from story_shorts.shotfile import parse_shot

    try:
        return {d.name for d in props.shot_props(root, parse_shot(root, sid))}
    except ProjectError:  # no prompt file yet: the row's words still count
        entry = shot_fields.shot_entry(root, sid)
        return {d.name for d in props.named_props(root, str(entry.get("action", "")))}


def _take(root: Path, sid: str) -> "tuple | None":
    from story_shorts.shotfile import kept_take, newest_take

    clip, take = kept_take(root, sid)
    if clip is None:
        clip, take = newest_take(root, sid)
    return None if clip is None else (clip, take.take)


def _picture(clip: Path, at: float):
    from story_shorts.review import imread

    with tempfile.TemporaryDirectory() as tmp:
        at = min(at, max(media.clip_duration(clip) - 0.05, 0.0))
        return imread(media.frame_at(clip, Path(tmp) / "f.png", round(at, 3)))


def _planned_picture(root: Path, sid: str, frame: int, fps: float) -> tuple:
    """(picture, what it is) for a shot with no take yet: the frame of its route's driver or clay, else the start
    frame."""
    from story_shorts.review import imread
    from story_shorts.shotfile import parse_shot

    route = _route(root, sid)
    if route != "frames":  # which has no plan, whatever an earlier route left behind
        driver = route == "driver"
        path = driver_files.driver_paths(root, sid).mp4 if driver else clay.clay_paths(root, sid).mp4
        if path.is_file():
            return _picture(path, (frame - 1) / fps), f"{'driver' if driver else 'clay'}, no take yet"
    try:
        frames = parse_shot(root, sid).frames
    except ProjectError:
        frames = []
    if frames and (root / frames[0]).is_file():
        return imread(root / frames[0]), "start frame, no take yet"
    return None, "nothing rendered yet"


def _pixels(box_pct: dict, shape) -> tuple:
    h, w = shape[:2]
    return (round(box_pct["left"] / 100 * w), round(box_pct["top"] / 100 * h),
            round(box_pct["right"] / 100 * w), round(box_pct["bottom"] / 100 * h))


def measure_shot(root: Path, sid: str, masks: "list | None", box: "dict | None" = None) -> dict:
    """One prop in one shot: {"shot", "take", "width_ratio", "height_ratio", "note"} and "crop", the picture for the
    sheet. `masks` are the plan's [(local frame, mask)] (None or all empty: nothing to measure against). `box` is the
    prop's place in the take read by eye; it is used only when there is a take and a plan."""
    import cv2
    import numpy as np

    root = Path(root)
    row = {"shot": sid, "take": None, "width_ratio": None, "height_ratio": None, "note": "", "crop": None}
    best = max(masks or [], key=lambda m: int(m[1].sum()), default=None)
    if best is not None and not best[1].any():
        best = None
    frame_no, mask = best if best else (1, None)
    paths = plan_driver(root, sid)
    fps = float((paths and driver_files.read(root, paths) or {}).get("fps") or media.FPS)
    take = _take(root, sid)
    if take:
        clip, row["take"] = take
        try:
            picture = _picture(clip, (frame_no - 1) / fps if mask is not None else media.clip_duration(clip) / 2)
        except ProjectError:  # one broken file must not cost every other row
            picture, row["note"] = None, "its take cannot be read"
    else:
        picture, row["note"] = _planned_picture(root, sid, frame_no, fps)

    def unmeasured(why: str, crop) -> dict:
        unused = "--box not used" if box is not None else ""
        row["note"], row["crop"] = "; ".join(x for x in (row["note"], why, unused) if x), crop
        return row

    if picture is None:
        return unmeasured("", None)
    if mask is None:
        why = ("hidden in the plan" if masks else "the film does not hold the driver the take was made from"
               if paths is None else "no clay or driver mask")
        return unmeasured(f"{why}: not measured", picture)
    h, w = picture.shape[:2]
    if abs((w / h) / (mask.shape[1] / mask.shape[0]) - 1) > SHAPE_TOLERANCE:
        return unmeasured(f"its shape ({w} x {h}) is not the plan's: not measured", picture)
    if mask.shape != (h, w):
        mask = cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
    plan = mask_box(mask)
    if plan is None:
        return unmeasured("too small to measure", picture)
    if not take:
        return unmeasured("", picture[_around(plan)])
    drawn, row["note"] = (_pixels(box, picture.shape), "box given by eye") if box is not None else \
        take_box(picture, mask)
    if drawn and not _overlap(drawn, plan):  # two places: the .blend or driver is not the one this take came from
        row["note"] = "; ".join(x for x in (row["note"], "the plan does not fit this take: not compared") if x)
    elif drawn:
        row["width_ratio"] = round((drawn[2] - drawn[0]) / (plan[2] - plan[0]), 3)
        row["height_ratio"] = round((drawn[3] - drawn[1]) / (plan[3] - plan[1]), 3)
    both = drawn or plan
    row["crop"] = picture[_around((min(plan[0], both[0]), min(plan[1], both[1]), max(plan[2], both[2]),
                                   max(plan[3], both[3])))]
    return row


def _overlap(a: tuple, b: tuple) -> bool:
    """Whether two (left, top, right, bottom) boxes share any area."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _around(box: tuple) -> tuple:
    """The slices of a picture that show `box` with MARGIN around it."""
    left, top, right, bottom = box
    mx, my = round((right - left) * MARGIN), round((bottom - top) * MARGIN)
    return slice(max(0, top - my), bottom + my), slice(max(0, left - mx), right + mx)


def off(ratio: "float | None", limit_pct: float) -> bool:
    return ratio is not None and abs(ratio - 1) * 100 >= limit_pct - 1e-6


# ---------------------------------------------------------------- the sheet

def _cell(picture, label: str, red: bool):
    """A PIL tile CELL_H high (at most twice as wide) under its label."""
    from PIL import Image, ImageDraw

    if picture is None:
        tile = Image.new("RGB", (CELL_H, CELL_H), (60, 60, 60))
    else:
        tile = Image.fromarray(picture[:, :, ::-1].copy())
        k = min(CELL_H / tile.height, 2 * CELL_H / tile.width)
        tile = tile.resize((max(1, round(tile.width * k)), max(1, round(tile.height * k))), Image.LANCZOS)
    wide = max(tile.width, 7 * len(label) + 8)
    cell = Image.new("RGB", (wide, CELL_H + 18), (20, 20, 20))
    cell.paste(tile, (0, 18))
    draw = ImageDraw.Draw(cell)
    draw.text((4, 3), label, fill=(255, 80, 80) if red else (255, 255, 255))
    if red:
        draw.rectangle([0, 18, tile.width - 1, 18 + tile.height - 1], outline=(255, 60, 60), width=3)
    return cell


def draw_sheet(rows: list, out: Path) -> None:
    """`rows` = [[cell, ...]] per prop, the reference first; a row of more than PER_LINE cells wraps under itself."""
    from PIL import Image

    lines = [row[i:i + PER_LINE] for row in rows for i in range(0, len(row), PER_LINE)]
    width = max(sum(c.width + 6 for c in line) for line in lines)
    sheet = Image.new("RGB", (width, sum(line[0].height + 10 for line in lines)), (0, 0, 0))
    y = 0
    for line in lines:
        x = 0
        for cell in line:
            sheet.paste(cell, (x, y))
            x += cell.width + 6
        y += line[0].height + 10
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)


# ---------------------------------------------------------------- the command

def check_props(root, names=(), boxes=None) -> Path:
    """Measure the props `names` (default: every prop folder) in every shot, write the sheet and the report; returns
    the .md."""
    from story_shorts import props
    from story_shorts.review import Flag, imread, write_report

    root = Path(root)
    every = {d.name: d for d in props.prop_dirs(root)}
    unknown = [n for n in names if n not in every]
    if unknown:
        raise ProjectError(f"no {folders.PROPS}/{unknown[0]}/; the props are {', '.join(every) or 'none'}")
    wanted = list(names) or list(every)
    if not wanted:
        raise ProjectError(f"there is no prop in {folders.PROPS}/")
    media.require_ffmpeg()
    limit = load_config(root).checks["prop_size_pct"]
    boxes = boxes or {}
    shots = _shots(root)
    for sid, prop in boxes:  # a box that could never be used is a typing mistake
        if sid not in shots or prop not in wanted:
            raise ProjectError(f"--box {sid}:{prop}: give a shot of shots.json ({', '.join(shots) or 'none'}) and a "
                               f"prop that is checked ({', '.join(wanted)})")
    notes, found = [], {n: [] for n in wanted}
    blender = True
    for sid in shots:
        try:
            masks = plan_masks(root, sid, wanted, blender)
        except (ProjectError, OSError, ValueError, KeyError, TypeError) as e:
            masks = {}
            notes.append(f"{sid}: no prop masks: {e}")
            blender = blender and "not found" not in str(e)  # no Blender: say it once
        named = _named(root, sid)
        for prop in wanted:
            shows = any(m.any() for _, m in masks.get(prop, []))
            if prop in named or shows or (sid, prop) in boxes:
                found[prop].append(measure_shot(root, sid, masks.get(prop), boxes.get((sid, prop))))
    flags, rows, report = [], [], {}
    table = ["| Prop | Shot | Take | Width | Height | Note |", "|---|---|---|---|---|---|"]
    for prop in wanted:
        hero = every[prop] / props.HERO
        reference = imread(hero) if hero.is_file() else None
        if reference is None:
            notes.append(f"{prop}: no {props.HERO}, so its row has no reference")
        if not found[prop]:
            notes.append(f"{prop}: it appears in no shot")
            continue
        cells = [_cell(reference, f"{prop}: reference", False)]
        for row in found[prop]:
            wide, high = off(row["width_ratio"], limit), off(row["height_ratio"], limit)
            where = f"{row['shot']} {row['take']}" if row["take"] else row["shot"]
            ratio = "" if row["width_ratio"] is None else f" x{row['width_ratio']:.2f}"
            cells.append(_cell(row.pop("crop"), f"{where}{ratio}" + ("" if ratio else " not measured"), wide or high))
            if wide or high:
                flags.append(Flag("prop_size", "medium" if wide else "low",
                                  f"{prop} in {where}: width x{row['width_ratio']:.2f}, height "
                                  f"x{row['height_ratio']:.2f} of the plan (limit {limit:g}%): compare it on "
                                  "the sheet"))
            table.append("| " + " | ".join([prop, row["shot"], row["take"] or "-",
                                            "-" if row["width_ratio"] is None else f"{row['width_ratio']:.2f}",
                                            "-" if row["height_ratio"] is None else f"{row['height_ratio']:.2f}",
                                            row["note"]]) + " |")
        rows.append(cells)
        report[prop] = {"reference": hero.relative_to(root).as_posix() if reference is not None else None,
                        "shots": found[prop]}
    extra = {"props": report, "limit_pct": limit, "notes": notes, "summary": "\n".join(table)}
    if rows:
        draw_sheet(rows, root / SHEET)
        extra["sheet"] = SHEET
        notes.insert(0, f"sheet: {SHEET} (one row per prop, its reference first)")
    notes.append("width and height are the take's prop over the plan's, estimated from the pictures: look at the "
                 "sheet before acting on a number")
    return write_report(root, "props", "props", flags, extra)


def register(sub) -> None:
    p = sub.add_parser("check-props", help="A sheet of every key prop in every shot beside its reference, with its "
                                           "size against the clay or driver (free, local).")
    p.add_argument("props", nargs="*", help="prop folder names; default: all of them")
    p.add_argument("--box", action="append", default=[], metavar="SHOT:PROP=LEFT,TOP,RIGHT,BOTTOM",
                   help="the prop's box in that shot's take, in percentages of the frame, read by eye (repeatable); "
                        "used instead of the estimate")


def run(args) -> int:
    root = find_root()
    md = check_props(root, args.props, parse_boxes(args.box))
    data = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    print(data["summary"])
    for note in data["notes"]:
        print(note)
    for f in data["flags"]:
        print(f"  {f['severity'].upper()} [{f['category']}] {f['text']}")
    print(f"Report: {md.relative_to(root).as_posix()}")
    return 0
