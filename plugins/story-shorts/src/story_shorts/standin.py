"""`story-shorts check-standin <name>`: how well a character's Blender stand-in matches its reference sheet.

The stand-in (03_blender/standins/<name>.blend), or the user's own model (02_references/characters/<name>/3d/*.blend)
when there is one, is rendered as a plain black silhouette on white from the front and the side (render_standin.py).
The sheet's matching views are masked, their enclosed holes filled (a silhouette is its outline: white wool on a
light-grey sheet leaves background-coloured pixels inside the figure), scaled to the same height, centred and
compared by intersection over union. The render's enclosed holes are filled too, so an enclosed gap no longer counts
on either side: a stand-in missing a real one (arms akimbo, a ring or a loop) scores as if it had it. Check a true
enclosed gap by eye in the overlay.

Sheet views: front is `fullbody.png` (head to shoes, one figure) when the folder has it, otherwise the first figure
of `character-sheet.png`. Side is the third figure of `character-sheet.png` (turnaround: front, three-quarter, side,
back, in one row), found by splitting the sheet at the empty columns between the figures; it is used only when the
sheet splits into exactly four figures. Nothing else is guessed: a sheet that does not split into four has no side
check, and the report says so. The side render is compared both ways round, since a sheet's side view can face
either way. The overlay is aligned on the full height and the centre of the silhouettes, not on the eye line.
"""
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image

from story_shorts import blender, characters, folders
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.review import Flag, write_report

STANDINS = folders.STANDINS
SCRIPT = Path(__file__).resolve().parent / "blender_scripts" / "render_standin.py"
RENDER_SIZE = 800
TURNAROUND_VIEWS = 4  # front, three-quarter, side, back
SIDE_INDEX = 2
MIN_GAP = 0.01  # an empty run of columns this wide (fraction of the sheet) separates two figures
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


# ---------------------------------------------------------------- pure maths

def mask_from_image(img: np.ndarray, *, bg_tol: int = 18) -> np.ndarray:
    """True where a pixel differs from the background by more than `bg_tol` in any channel. The background is
    the median of the border pixels."""
    a = np.asarray(img)
    if a.ndim == 2:
        a = a[..., None]
    a = a[..., :3].astype(np.int16)
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(border, axis=0)
    return np.abs(a - bg).max(axis=2) > bg_tol


def fill_holes(m: np.ndarray) -> np.ndarray:
    """The mask with every enclosed hole filled; a gap open to the mask's edge stays empty."""
    import cv2

    m = np.asarray(m, bool)
    h, w = m.shape
    pad = np.zeros((h + 2, w + 2), np.uint8)  # a background ring, so the flood reaches round every figure
    pad[1:-1, 1:-1] = m
    cv2.floodFill(pad, np.zeros((h + 4, w + 4), np.uint8), (0, 0), 2)
    return pad[1:-1, 1:-1] != 2


def _crop(m: np.ndarray) -> np.ndarray:
    ys, xs = np.where(m)
    if not len(ys):
        raise ProjectError("a silhouette is empty: nothing differs from the background")
    return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def _resize(m: np.ndarray, h: int, w: int) -> np.ndarray:
    im = Image.fromarray((m * 255).astype(np.uint8)).resize((max(w, 1), max(h, 1)), Image.NEAREST)
    return np.asarray(im) > 127


def align(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Crop each mask to its bounding box, scale `b` to `a`'s height and pad both to the same width, centred."""
    a, b = _crop(a), _crop(b)
    h = a.shape[0]
    b = _resize(b, h, round(b.shape[1] * h / b.shape[0]))
    w = max(a.shape[1], b.shape[1])

    def pad(m):
        out = np.zeros((h, w), dtype=bool)
        x = (w - m.shape[1]) // 2
        out[:, x:x + m.shape[1]] = m
        return out

    return pad(a), pad(b)


def iou(a, b) -> float:
    a, b = np.asarray(a, bool), np.asarray(b, bool)
    union = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / union) if union else 0.0


def split_figures(mask: np.ndarray) -> list[np.ndarray]:
    """The figures of a one-row sheet, left to right, as column slices of the mask (split at empty columns)."""
    cols = mask.any(axis=0)
    gap = max(int(mask.shape[1] * MIN_GAP), 2)
    runs, start, last = [], None, None
    for x, on in enumerate(cols):
        if not on:
            continue
        if start is None:
            start = last = x
        elif x - last > gap:
            runs.append((start, last))
            start = x
        last = x
    if start is not None:
        runs.append((start, last))
    return [mask[:, s:e + 1] for s, e in runs]


# ---------------------------------------------------------------- inputs

def _blend_for(root: Path, name: str) -> tuple[Path, str]:
    user = sorted((root / characters.CHARACTERS / name / "3d").glob("*.blend"))
    if user:
        return user[0], "the user's model"
    standin = root / STANDINS / f"{name}.blend"
    if standin.is_file():
        return standin, "the stand-in"
    raise ProjectError(f"no stand-in for {name}: build {STANDINS}/{name}.blend "
                       f"(or put the user's model in {characters.CHARACTERS}/{name}/3d/)")


def _load_mask(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return mask_from_image(np.asarray(im.convert("RGB")))


def sheet_views(folder: Path) -> tuple[dict, list[str]]:
    """{"front": mask, "side": mask} from the character folder, and notes on what was not available."""
    notes, views, figures = [], {}, []
    sheet = folder / characters.FALLBACK_SHEET
    if sheet.is_file():
        figures = split_figures(_load_mask(sheet))
    full = folder / "fullbody.png"
    if full.is_file():
        views["front"] = fill_holes(_load_mask(full))
    elif len(figures) == TURNAROUND_VIEWS:
        views["front"] = fill_holes(figures[0])
    if len(figures) == TURNAROUND_VIEWS:
        views["side"] = fill_holes(figures[SIDE_INDEX])
    elif sheet.is_file():
        notes.append(f"{characters.FALLBACK_SHEET} splits into {len(figures)} figures, not {TURNAROUND_VIEWS} "
                     "(front, three-quarter, side, back), so the side view was not checked")
    else:
        notes.append(f"no {characters.FALLBACK_SHEET}, so the side view was not checked")
    if "front" not in views:
        raise ProjectError(f"{folder.name}: no front view to compare: add fullbody.png, or a "
                           f"{characters.FALLBACK_SHEET} with four figures in one row")
    return views, notes


def proportions(folder: Path) -> list[str]:
    """The filled-in bullets under `## Proportions` of character.md (bullets still holding a <placeholder> are left out)."""
    md = folder / "character.md"
    if not md.is_file():
        return []
    out, inside, label = [], False, ""
    for line in md.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            inside, label = line.lstrip("#").strip().lower() == "proportions", ""
        elif inside and line.strip().startswith("**") and not line.lstrip().startswith("- "):
            label = line.strip().replace("**", "").rstrip(":").strip()  # a state block's bold label line
        elif inside and line.lstrip().startswith("- ") and not re.search(r"<[^>]+>", line):
            bullet = line.lstrip()[2:].strip().replace("**", "")
            out.append(f"{label}: {bullet}" if label else bullet)
    return out


# ---------------------------------------------------------------- the check

def _overlay(a: np.ndarray, b: np.ndarray, out: Path) -> None:
    img = np.full(a.shape + (3,), 255, np.uint8)
    img[a & ~b] = (220, 60, 60)  # sheet only
    img[b & ~a] = (60, 90, 220)  # render only
    img[a & b] = (60, 60, 60)  # both
    Image.fromarray(img).save(out)


def check_standin(root, name: str, *, runner=None) -> Path:
    """Render the stand-in, compare it with the sheet, write qc/standins/<name>.json and .md; returns the .md."""
    root = Path(root)
    if not _NAME.match(name):
        raise ProjectError(f"{name!r} is not a character folder name")
    folder = root / characters.CHARACTERS / name
    if not folder.is_dir():
        raise ProjectError(f"{characters.CHARACTERS}/{name} not found")
    threshold = float(load_config(root).blender["standin_iou"])
    blend, source = _blend_for(root, name)
    views, notes = sheet_views(folder)
    out = (root / "qc" / "standins" / name).resolve()
    out.mkdir(parents=True, exist_ok=True)
    # only the files this check writes: the folder may hold other files than the check's own (the layout skill's
    # renders now live beside it, in qc/standins/<name>_front.png), so only these four are deleted
    for view in ("front", "side"):
        for old in (out / f"{view}.png", out / f"{view}_overlay.png"):
            old.unlink(missing_ok=True)
    kw = {} if runner is None else {"runner": runner}
    code = blender.run_blender(root, SCRIPT, blend.resolve(), ["--out", out, "--size", RENDER_SIZE], **kw)
    if code != 0:
        raise ProjectError(f"the stand-in render of {name} failed (Blender exit code {code}); see Blender's message above")
    result, flags = {}, []
    for view, sheet_mask in views.items():
        png = out / f"{view}.png"
        if not png.is_file():
            raise ProjectError(f"the render of {name} wrote no {view}.png to qc/standins/{name}")
        render = fill_holes(_load_mask(png))
        best = None
        for flip in ((False, True) if view == "side" else (False,)):
            a, b = align(sheet_mask, render[:, ::-1] if flip else render)
            score = iou(a, b)
            if best is None or score > best[0]:
                best = (score, a, b)
        score, a, b = best
        _overlay(a, b, out / f"{view}_overlay.png")
        ok = score >= threshold
        result[view] = {"iou": round(score, 4), "pass": ok}
        if not ok:
            flags.append(Flag("silhouette", "high",
                              f"{view} silhouette IoU {score:.2f} is under {threshold:.2f}: reshape the stand-in "
                              f"against the sheet (qc/standins/{name}/{view}_overlay.png), or remake the sheet "
                              "if the red excess is a shadow"))
    props = proportions(folder)
    shown = blend.relative_to(root).as_posix() if blend.is_relative_to(root) else str(blend)
    notes.insert(0, f"rendered from {source}: {shown}")
    if not props:
        notes.append("character.md has no filled-in ## Proportions to report")
    notes += [f"Proportions: {p}" for p in props]
    summary = "; ".join(f"{v}: IoU {r['iou']:.2f} ({'pass' if r['pass'] else 'FAIL'})" for v, r in result.items())
    write_report(root, "standins", name, flags, {
        "name": name, "views": result, "threshold": threshold, "proportions": props,
        "summary": f"{summary}; threshold {threshold:.2f}", "notes": notes})
    return root / "qc" / "standins" / f"{name}.md"


# ---------------------------------------------------------------- CLI

def register(sub) -> None:
    p = sub.add_parser("check-standin",
                       help="Compare a character's Blender stand-in silhouette with its sheet (free, headless).")
    p.add_argument("name", help=f"the character folder name under {folders.CHARACTERS}/")


def run(args) -> int:
    root = find_root()
    md = check_standin(root, args.name)
    data = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    for view, r in data["views"].items():
        print(f"{args.name} {view}: IoU {r['iou']:.2f} ({'pass' if r['pass'] else 'FAIL'}; threshold {data['threshold']:.2f})")
    for p in data["proportions"]:
        print(f"  {p}")
    print(f"Report: {md.relative_to(root).as_posix()}")
    return 0 if all(r["pass"] for r in data["views"].values()) else 1
