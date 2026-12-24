"""Local image builders: compose, lineup, cutout. All paths are relative to the project root."""
import os
import time
from pathlib import Path

from story_shorts.project import ProjectError


def save_atomic(img, out: Path):
    """Write via a temp file; Windows can briefly lock a file (viewer, antivirus). Returns an error text or None."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp" + out.suffix)
    img.save(tmp)
    for attempt in range(1, 6):
        try:
            os.replace(tmp, out)
            return None
        except OSError as e:
            if attempt == 5:
                return f"could not write {out.name} ({e}); new image kept at {tmp.name}"
            time.sleep(2 * attempt)


def open_upright(path: Path, Image):
    """The picture at `path` as RGB, turned as its EXIF rotation says: a phone stores a photo sideways and every
    viewer turns it, so a box or a tile is meant on the turned picture."""
    from PIL import ImageOps

    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def compose(root: Path, job: dict, Image):
    """Paste images at one height with white gutters: one row, or a grid with "cols"."""
    height, gutter, cols = job.get("height", 1536), job.get("gutter", 24), job.get("cols", 0)
    tiles = []
    for p in job["compose"]:
        im = open_upright(root / p, Image)
        tiles.append(im.resize((round(im.width * height / im.height), height), Image.LANCZOS))
    rows = [tiles[i:i + cols] for i in range(0, len(tiles), cols)] if cols else [tiles]
    width = max(sum(t.width for t in r) + gutter * (len(r) - 1) for r in rows)
    sheet = Image.new("RGB", (width, height * len(rows) + gutter * (len(rows) - 1)), "white")
    y = 0
    for r in rows:
        x = 0
        for t in r:
            sheet.paste(t, (x, y))
            x += t.width + gutter
        y += height + gutter
    return sheet


def grabcut_mask(im, bg, hull, Image):
    """GrabCut mask (PIL "L", 0/255) seeded from the colour difference to bg, or None."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    a = np.asarray(im)
    h, w = a.shape[:2]
    k = max(w, h) / 640
    small = cv2.resize(a, (round(w / k), round(h / k)), interpolation=cv2.INTER_AREA)
    diff = cv2.medianBlur((np.abs(small.astype(int) - bg).sum(axis=2) // 3).astype(np.uint8), 5)
    mask = np.full(diff.shape, cv2.GC_PR_BGD, np.uint8)
    mask[diff > 30] = cv2.GC_PR_FGD
    mask[diff > 60] = cv2.GC_FGD
    mask[:4, :] = mask[-4:, :] = mask[:, :4] = mask[:, -4:] = cv2.GC_BGD
    try:
        cv2.grabCut(cv2.cvtColor(small, cv2.COLOR_RGB2BGR), mask, None,
                    np.zeros((1, 65)), np.zeros((1, 65)), 6, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg)
    if n < 2:
        return None
    big = stats[1:, cv2.CC_STAT_AREA].max()  # drop specks under 5% of the main body
    fg = np.isin(labels, [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= 0.05 * big])
    fg = fg.astype(np.uint8) * 255
    if hull:
        cv2.fillPoly(fg, [cv2.convexHull(cv2.findNonZero(fg))], 255)
    return Image.fromarray(cv2.resize(fg, (w, h), interpolation=cv2.INTER_LINEAR)).point(
        lambda v: 255 if v > 127 else 0)


def cutout(root: Path, path, Image, ImageChops, ImageFilter, hull=False):
    """Cut an object out of a plain-background image -> (rgb, alpha, background colour), cropped to it."""
    im = open_upright(root / path, Image)
    w, h = im.size
    edge = [im.getpixel((x, y)) for x in range(0, w, 16) for y in (2, h - 3)]
    edge += [im.getpixel((x, y)) for y in range(0, h, 16) for x in (2, w - 3)]
    bg = tuple(sorted(c[i] for c in edge)[len(edge) // 2] for i in range(3))
    solid = grabcut_mask(im, bg, hull, Image)
    if solid is not None:
        alpha = solid.filter(ImageFilter.GaussianBlur(1.5))
        return im.crop(solid.getbbox()), alpha.crop(solid.getbbox()), bg
    diff = ImageChops.difference(im, Image.new("RGB", im.size, bg)).convert("L")
    solid = diff.filter(ImageFilter.MedianFilter(5)).point(lambda v: 255 if v > 30 else 0)
    alpha = solid.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(1.5))
    box = solid.getbbox()
    if not box:
        raise ProjectError(f"Could not find an object in {path}")
    return im.crop(box), alpha.crop(box), bg


def lineup(root: Path, job: dict, Image):
    """Place cut-out assets side by side at true scale on one floor line."""
    from PIL import ImageChops, ImageDraw, ImageFilter

    spec = job["lineup"]
    ppc = spec.get("px_per_cm", 8)
    margin = round(spec.get("margin_cm", 20) * ppc)
    placed, bg = [], None
    for item in spec["items"]:
        rgb, alpha, item_bg = cutout(root, item["image"], Image, ImageChops, ImageFilter,
                                     hull=item.get("fill") == "hull")
        bg = bg or item_bg
        if "height_cm" in item:
            scale = item["height_cm"] * ppc / rgb.height
        else:
            scale = item["width_cm"] * ppc / rgb.width
        size = (max(1, round(rgb.width * scale)), max(1, round(rgb.height * scale)))
        before = 0 if not placed else round(item.get("gap_cm", spec.get("gap_cm", 25)) * ppc)
        placed.append((rgb.resize(size, Image.LANCZOS), alpha.resize(size, Image.LANCZOS),
                       round(item.get("raise_cm", 0) * ppc), before))
    top = max(r.height + lift for r, _, lift, _ in placed)
    width = sum(r.width + b for r, _, _, b in placed) + 2 * margin
    floor = top + margin
    sheet = Image.new("RGB", (width, floor + margin), bg)
    ImageDraw.Draw(sheet).line([(0, floor), (width, floor)], fill=tuple(max(0, c - 70) for c in bg), width=3)
    x = margin
    for rgb, alpha, lift, before in placed:
        x += before
        sheet.paste(rgb, (x, floor - lift - rgb.height), alpha)
        x += rgb.width
    return sheet
