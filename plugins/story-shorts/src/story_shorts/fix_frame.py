"""`story-shorts fix-frame`: repaint one area of a still with a local ComfyUI (Qwen image edit), free.

Only the masked area is pasted back, so every pixel outside it is the frame's own. The candidates, a compare sheet and
what they were made from go to qc/frames/fix/; nothing else changes until `fix-frame apply <candidate>`, which moves the
frame to _old/ and puts the candidate in its place. An approval stores the image's sha256, so it then reads changed.
What `apply` put in place is noted in .story-shorts/pictures.json, so a jobs run that rebuilds pictures (jobs) keeps it.

The mask helpers here are also `patch`'s."""
import hashlib
import io
import json
import re
import time
from pathlib import Path

from story_shorts import approvals, comfy, folders, media, records, versions
from story_shorts.project import ProjectError, find_root

OUT_DIR = f"{folders.QC}/frames/fix"
# {picture: {sha256: {"made_from": what a local job built it from} or {"fix_of": sha256 of the picture it repaints}}}
LEDGER = f"{folders.STATE}/pictures.json"  # not under qc/: git keeps it, so a clone keeps the fix
SEEDS = 4
FEATHER = 16  # px the change fades over, inside the mask
CONTEXT = 0.6  # of the mask's box, sent on each side of it, so the model sees what it must match
MIN_CROP = 512  # px: a smaller crop gives the model too little to go on
RES = 1024  # the model is sent about RES x RES pixels, in multiples of 32
SHEET_H = 480


def read_mask(root: Path, size, boxes, png):
    """The area to change as an (h, w) bool array for an image of `size` (w, h): the union of the `--box` rectangles
    ("x0,y0,x1,y1" in pixels) and of a mask PNG (white = change), which must be the image's size and is looked for as
    typed, else from the film folder `root`."""
    import numpy as np

    w, h = size
    mask = np.zeros((h, w), bool)
    for box in boxes or []:
        try:
            x0, y0, x1, y1 = (int(v) for v in box.split(","))
        except ValueError:
            raise ProjectError(f"--box {box!r} must be four whole numbers, x0,y0,x1,y1") from None
        if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
            raise ProjectError(f"--box {box} is not inside the {w}x{h} image (x0 < x1 <= {w}, y0 < y1 <= {h})")
        mask[y0:y1, x0:x1] = True
    if png:
        path = Path(png) if Path(png).is_file() else Path(root) / png
        try:
            with media.open_upright(path) as img:
                got, drawn = img.size, np.asarray(img.convert("L")) >= 128
        except OSError as e:
            raise ProjectError(f"could not read the mask {png} ({e})") from None
        if got != (w, h):
            raise ProjectError(f"the mask is {got[0]}x{got[1]} and the image {w}x{h}; draw the mask on an image of the "
                               "same size")
        mask |= drawn
    if not mask.any():
        raise ProjectError("nothing to change: give --box x0,y0,x1,y1 or --mask with a white area")
    return mask


def soft_alpha(mask, feather: float):
    """The mask as float alpha that fades over `feather` px wholly inside it (0 outside). Where the mask is thinner than
    the fade (a small mask, or an arm of a larger one) the fade is shorter, so it is not faded away to nothing."""
    import cv2
    import numpy as np

    depth = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)  # px to the nearest pixel outside the mask
    reach = max(1, int(np.ceil(min(feather, depth.max()))))
    deepest = cv2.dilate(depth, np.ones((2 * reach + 1, 2 * reach + 1), np.uint8))  # the deepest point within reach
    return np.clip(depth / np.clip(np.minimum(deepest, feather), 1, None), 0, 1).astype(np.float32)


def _crop(mask) -> tuple:
    """(x0, y0, x1, y1) sent to the model: the mask's box with its surroundings, inside the image."""
    import numpy as np

    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    cw = min(w, max(MIN_CROP, round((box[2] - box[0]) * (1 + 2 * CONTEXT))))
    ch = min(h, max(MIN_CROP, round((box[3] - box[1]) * (1 + 2 * CONTEXT))))
    x0 = int(min(max(0, round((box[0] + box[2]) / 2 - cw / 2)), w - cw))
    y0 = int(min(max(0, round((box[1] + box[3]) / 2 - ch / 2)), h - ch))
    return x0, y0, x0 + cw, y0 + ch


def _sent_size(cw: int, ch: int) -> tuple:
    s = (RES * RES / (cw * ch)) ** 0.5
    return max(32, round(cw * s / 32) * 32), max(32, round(ch * s / 32) * 32)


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _inside(root: Path, name: str) -> tuple:
    """(path, path relative to the film) of the file `name` names, as typed from here or from the film folder."""
    path = Path(name)
    if not path.is_absolute():
        path = Path.cwd() / path if (Path.cwd() / path).is_file() else root / path
    path = path.resolve()
    if not path.is_file():
        raise ProjectError(f"no such file: {name}")
    try:
        rel = path.relative_to(root.resolve()).as_posix()
    except ValueError:
        raise ProjectError(f"{name} is not inside the film at {root}") from None
    return path, rel


def _load(path: Path):
    try:
        with media.open_upright(path) as img:
            img.load()
    except OSError as e:
        raise ProjectError(f"could not read the picture {path.name} ({e})") from None
    return img


def _picture_key(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def note_picture(root: Path, path: Path, data: bytes, entry: dict) -> None:
    """Note in the ledger how the bytes `data` of the picture at `path` came to be."""
    key, sha = _picture_key(root, path), hashlib.sha256(data).hexdigest()
    records.update_json(root / LEDGER, lambda d: d.setdefault(key, {}).__setitem__(sha, entry), default={}, kind=dict)


def applied_fix(root: Path, path: Path) -> "dict | None":
    """None unless the picture at `path` is one `apply` put there, else what the build under the fix (or the fixes, one
    on another) was made from: {} when nothing says. A fix applied before there was a ledger is known by being, byte
    for byte, a candidate still in qc/frames/fix/."""
    if not path.is_file():
        return None
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    try:
        seen = json.loads((root / LEDGER).read_text(encoding="utf-8")).get(_picture_key(root, path), {})
    except (OSError, ValueError, AttributeError):
        seen = {}
    if sha in seen:
        if "fix_of" not in seen[sha]:
            return None
    elif not any(c.stat().st_size == len(data) and c.read_bytes() == data for c in (root / OUT_DIR).rglob("*.png")):
        return None
    entry, followed = seen.get(sha, {}), set()
    while "fix_of" in entry and sha not in followed:
        followed.add(sha)
        sha = entry["fix_of"]
        entry = seen.get(sha, {})
    return entry.get("made_from", {})


def _plainer_than(data: bytes) -> str:
    """What a PNG holds that an 8-bit RGB or RGBA copy of it would lose, else "". Read from the file's own chunks:
    Pillow opens a 16-bit colour PNG, for one, as 8-bit."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return "not a PNG inside, whatever its name says"
    depth, colour = data[24], data[25]
    kind = {0: "greyscale", 2: "RGB", 3: "palette", 4: "greyscale with alpha", 6: "RGBA"}.get(colour, "unknown")
    if depth != 8 or colour not in (2, 6):
        return f"a {depth}-bit {kind} PNG"
    at, chunks = 8, set()
    while at + 8 <= len(data) and data[at + 4:at + 8] != b"IDAT":
        chunks.add(data[at + 4:at + 8])
        at += 12 + int.from_bytes(data[at:at + 4], "big")
    if b"tRNS" in chunks:
        return "a PNG with a transparent colour"
    return "an animated PNG" if b"acTL" in chunks else ""


def _refuse_plainer(path: Path) -> None:
    what = _plainer_than(path.read_bytes())
    if what:
        raise ProjectError(f"{path.name} is {what}; fix-frame would replace it with a plain 8-bit one. Save it as an "
                           "8-bit RGB or RGBA PNG first, then run fix-frame on that")


def _open_frame(path: Path):
    if path.suffix.lower() != ".png":
        raise ProjectError(f"{path.name} is not a PNG: a lossy format would change pixels outside the mask")
    img = _load(path)
    _refuse_plainer(path)
    return img


def _arg(path: str) -> str:
    """A path as typed on a command line."""
    return f'"{path}"' if " " in path else path


def _candidate_name(path: Path) -> str:
    """The name the candidates of `path` share: its stem, with its folder's name when it is not in 04_frames/."""
    return path.stem if path.parent.name == folders.FRAMES else f"{path.parent.name}_{path.stem}"


def _move_earlier(out: Path, name: str) -> None:
    """An earlier run's files of the same name go to _old/, so what `apply` reads always describes what is there."""
    mine = re.compile(rf"{re.escape(name)}(_s\d+\.png|_sheet\.png|_graph\.json|\.json)")
    for f in sorted(out.glob("*")):
        if f.is_file() and mine.fullmatch(f.name):
            versions.move_aside(f)


def _sheet(out: Path, tiles) -> Path:
    """The tiles [(label, image), ...] side by side at SHEET_H high, each labelled."""
    from PIL import Image, ImageDraw

    scaled = [(label, img.resize((max(1, round(img.width * SHEET_H / img.height)), SHEET_H), Image.LANCZOS))
              for label, img in tiles]
    sheet = Image.new("RGB", (sum(i.width for _, i in scaled) + 4 * (len(scaled) - 1), SHEET_H), (16, 16, 16))
    draw, x = ImageDraw.Draw(sheet), 0
    for label, img in scaled:
        sheet.paste(img, (x, 0))
        draw.rectangle([x, 0, x + 8 + 6 * len(label), 16], fill=(0, 0, 0))
        draw.text((x + 4, 3), label, fill=(255, 220, 0))
        x += img.width + 4
    sheet.save(out)
    return out


def fix_frame(root: Path, frame: str, *, boxes=(), mask_png: str = None, prompt: str = None, refs=(),
              seeds: int = SEEDS, feather: float = FEATHER, dry_run: bool = False) -> list:
    """Make `seeds` candidate repaints of the masked area of `frame` in qc/frames/fix/; returns their paths."""
    import numpy as np
    from PIL import Image

    root = Path(root)
    path, rel = _inside(root, frame)
    original = _open_frame(path)
    if not prompt or not prompt.strip():
        raise ProjectError("--prompt says what the masked area should show, in positive words")
    if seeds < 1:
        raise ProjectError("--seeds must be 1 or more")
    ref_paths = [_inside(root, r) for r in refs or []]
    if len(ref_paths) > 3:
        raise ProjectError("at most 3 --ref pictures (the model's image 2 to 4)")
    ref_images = [_load(ref).convert("RGB") for ref, _ in ref_paths]
    rgb = np.asarray(original.convert("RGB"))
    mask = read_mask(root, original.size, boxes, mask_png)
    x0, y0, x1, y1 = _crop(mask)
    sent = _sent_size(x1 - x0, y1 - y0)
    text = prompt.strip()
    if "<image1>" not in text:
        text = f"Edit of <image1>: {text}"
    for i, (_, ref_rel) in enumerate(ref_paths):
        if f"<image{i + 2}>" not in text:
            print(f"warning: the prompt does not mention <image{i + 2}> ({ref_rel}), so the model may ignore it")
    client, graph, why = comfy.ready(root, "qwen_edit")
    whole = "".join(f" and {ref_rel} whole" for _, ref_rel in ref_paths)
    to = f", to {comfy.destination(client.url)}" if client else ""
    print(f"{rel}: mask {100 * mask.mean():.1f} % of the frame; sends the area {x0},{y0},{x1},{y1} at "
          f"{sent[0]}x{sent[1]}{whole}, {seeds} seed(s){to}")
    if dry_run:
        print(f"prompt: {text}")
        print("local ComfyUI: ready" if client else f"local ComfyUI: not usable ({why or 'turned off'})")
        print("dry run: nothing sent")
        return []
    if client is None:
        raise ProjectError(f"fix-frame needs a local ComfyUI with the Qwen image edit models: {why or 'turned off'}. "
                           "Nothing else needs one; `patch` works without it")

    base = Image.fromarray(rgb[y0:y1, x0:x1])
    graph["5"]["inputs"]["image"] = client.upload(_png(base.resize(sent, Image.LANCZOS)), ".png")
    graph["6"]["inputs"]["prompt"] = text
    for i, ref in enumerate(ref_images):
        name = client.upload(_png(ref), ".png")
        graph[str(20 + i)] = {"class_type": "LoadImage", "_meta": {"title": f"Reference picture (image {i + 2})"},
                              "inputs": {"image": name}}
        graph["6"]["inputs"][f"images.image_{i + 2}"] = [str(20 + i), 0]

    out = root / OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    name = _candidate_name(path)
    alpha = soft_alpha(mask, feather)[y0:y1, x0:x1, None]
    params = {"frame": rel, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "prompt": text,
              "refs": [r for _, r in ref_paths], "boxes": list(boxes or []), "mask": mask_png, "crop": [x0, y0, x1, y1],
              "sent": list(sent), "feather": feather, "candidates": []}
    made, tiles = [], [("original", base)]
    for seed in range(1, seeds + 1):
        started = time.monotonic()
        graph["9"]["inputs"]["noise_seed"] = seed
        data = client.fetch(client.run(graph, "13")[0])
        try:
            painted = Image.open(io.BytesIO(data)).convert("RGB").resize((x1 - x0, y1 - y0), Image.LANCZOS)
        except OSError:
            raise ProjectError("ComfyUI returned something that is not a picture") from None
        full = rgb.copy()
        blend = rgb[y0:y1, x0:x1] * (1 - alpha) + np.asarray(painted, np.float32) * alpha
        full[y0:y1, x0:x1] = np.clip(np.rint(blend), 0, 255)
        full[~mask] = rgb[~mask]
        result = Image.fromarray(full)
        if original.mode == "RGBA":
            result.putalpha(original.getchannel("A"))
        if not made:
            _move_earlier(out, name)
            records.write_json(out / f"{name}_graph.json", graph)  # ComfyUI opens this file as a workflow
        candidate = out / f"{name}_s{seed}.png"
        result.save(candidate)
        made.append(candidate)
        params["candidates"].append(candidate.name)
        records.write_json(out / f"{name}.json", params)
        tiles.append((f"seed {seed}", Image.fromarray(full[y0:y1, x0:x1])))
        changed = np.abs(np.asarray(result.convert("RGB"), int) - rgb)
        luma = np.array([0.299, 0.587, 0.114])  # the mean-luma check of a still: outside must not move at all
        print(f"saved {OUT_DIR}/{candidate.name} ({time.monotonic() - started:.0f} s): outside the mask "
              f"{'identical' if not changed[~mask].any() else 'CHANGED'}; mean luma in the mask "
              f"{(rgb[mask] @ luma).mean():.1f} -> {(full[mask] @ luma).mean():.1f}")
    red = np.asarray(base, np.float32).copy()
    inside = mask[y0:y1, x0:x1]
    red[inside] = red[inside] * 0.5 + np.array([255, 0, 0]) * 0.5
    tiles.append(("mask", Image.fromarray(red.astype(np.uint8))))
    _sheet(out / f"{name}_sheet.png", tiles)
    print(f"compare: {OUT_DIR}/{name}_sheet.png")
    first = _arg(f"{OUT_DIR}/{made[0].name}")
    print(f"put one in place with: story-shorts fix-frame apply {first}  (nothing has changed yet)")
    return made


def apply(root: Path, candidate: str) -> str:
    """Put a candidate in its frame's place; the frame it replaces goes to _old/. Returns what happened."""
    root = Path(root)
    path, rel = _inside(root, candidate)
    found = re.fullmatch(r"(.+)_s\d+\.png", path.name)
    record = path.parent / f"{found.group(1)}.json" if found else None
    try:
        params = json.loads(record.read_text(encoding="utf-8")) if record else {}
        target_rel, made_from = params["frame"], params["sha256"]
        listed = path.name in params["candidates"]
    except (OSError, ValueError, KeyError, TypeError):
        listed = False
    if not listed or path.parent != (root / OUT_DIR).resolve():
        raise ProjectError(f"{rel} is not a fix-frame candidate; apply takes a {OUT_DIR}/<name>_s<seed>.png")
    target = root / target_rel
    if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != made_from:
        raise ProjectError(f"{target_rel} changed since this candidate was made, so applying it would undo that "
                           f"change: run fix-frame on it again (or `story-shorts restore {_arg(target_rel)}` first)")
    new, old = _load(path), _load(target)
    _refuse_plainer(target)  # a candidate an earlier version made of such a frame
    if new.size != old.size:
        raise ProjectError(f"{rel} is {new.size[0]}x{new.size[1]}, {target_rel} {old.size[0]}x{old.size[1]}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != made_from:  # noted first: a fix is never in place without its note
        try:
            note_picture(root, target, data, {"fix_of": made_from})
        except OSError as e:
            raise ProjectError(f"could not write {LEDGER} ({e}); {target_rel} was not changed") from None
    part = target.with_name(target.name + ".part")
    part.write_bytes(data)
    try:
        aside = versions.place(part, target)
    except OSError as e:
        raise ProjectError(f"could not replace {target_rel} ({e})") from None
    text = f"{target_rel} now holds {path.name}"
    if aside:
        text += f"; the frame it replaced is at {aside.relative_to(root).as_posix()}"
    text += f"\nto put it back: story-shorts restore {_arg(target_rel)}"
    state = approvals.file_state(root, target_rel)
    if state:
        text += "\n" + approvals.describe(state)
    return text


def register(sub) -> None:
    p = sub.add_parser("fix-frame", help="Repaint a masked area of a still with a local ComfyUI (free); "
                                         "`fix-frame apply <candidate>` puts one in place.")
    p.add_argument("target", nargs="+", metavar="PNG",
                   help="the frame (a PNG inside the film), or: apply <candidate from qc/frames/fix/>")
    p.add_argument("--box", action="append", default=[], metavar="x0,y0,x1,y1",
                   help="a rectangle to repaint, in pixels (repeatable)")
    p.add_argument("--mask", metavar="PNG", help="a mask of the frame's size: white is repainted")
    p.add_argument("--prompt", help="what the masked area should show, and what to keep the same, in positive words")
    p.add_argument("--ref", action="append", default=[], metavar="PNG",
                   help="a reference picture, named <image2>, <image3> ... in the prompt (up to 3)")
    p.add_argument("--seeds", type=int, default=SEEDS, help=f"how many candidates (default {SEEDS}, seeds 1 up)")
    p.add_argument("--feather", type=float, default=FEATHER,
                   help=f"px the change fades over inside the mask (default {FEATHER}, less for a small mask)")
    p.add_argument("--dry-run", action="store_true", help="print what would be sent; send and write nothing")


def run(args) -> int:
    root = find_root()
    first, rest = args.target[0], args.target[1:]
    if first == "apply":
        if len(rest) != 1:
            raise ProjectError("fix-frame apply takes one candidate: story-shorts fix-frame apply <candidate.png>")
        if args.box or args.mask or args.prompt or args.ref:
            raise ProjectError("fix-frame apply takes no --box, --mask, --prompt or --ref: it puts a candidate "
                               "that is already made in place")
        print(apply(root, rest[0]))
        return 0
    if rest:
        raise ProjectError("fix-frame takes one frame at a time")
    fix_frame(root, first, boxes=args.box, mask_png=args.mask, prompt=args.prompt, refs=args.ref,
              seeds=args.seeds, feather=args.feather, dry_run=args.dry_run)
    return 0
