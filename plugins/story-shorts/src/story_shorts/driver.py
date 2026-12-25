"""`story-shorts driver <shot>`: render a driver shot's textured video from its blocking; free, in headless Blender.

The blocking (`03_blender/shots/<shot>/<shot>.blend`) says where everything is; the film's library
(`03_blender/library/*.blend`, see blender_lib/driver_scene.py) says what it looks like and how it is lit; the shot's
`driver_overrides.json` changes the camera, moves things, or picks the light state and samples. Neither .blend is
ever saved over. Blender renders (render_driver.py) the beauty frames, one object-id frame per frame (the masks are
cut from it here), the library's props alone over transparency, and the raw motion facts (measure.json). This module
then encodes `<shot>_driver.mp4` with exact colour, draws the contact sheet and the top and side views, has the motion
checked (motion_check.py) and records
driver.json (driver_files.record_render). A run that was cut off renders only what is missing, unreadable or made
from files or settings that have changed since (progress.resumable).

driver_overrides.json, every key optional:

    {"library": "<name of a library .blend>", "light_state": "night", "samples": 48,
     "camera": {"keys": [{"frame": 1, "loc": [x, y, z], "look": [x, y, z], "lens": 32}, ...]}
               or {"offset": [dx, dy, dz], "rotate_deg": [rx, ry, rz], "lens": 40},
     "move": {"<object name pattern>": {"offset": [dx, dy, dz], "yaw_deg": 20, "ramp": [first, last]}}}

Frames are local (1 = the blocking's frame_start); lengths are metres.
"""
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from story_shorts import (blender, characters, clay, clay_ids, clay_values, driver_files, folders, progress,
                          shot_fields)
from story_shorts.media import FPS, clip_frames, encode_images, frame_size, require_ffmpeg
from story_shorts.project import ProjectError, find_root, load_config

SCRIPT = Path(__file__).resolve().parent / "blender_scripts" / "render_driver.py"
LIBRARY = f"{folders.BLENDER}/library"
STARTING_LIBRARY = "library.blend"  # what --init-library writes
# how the set is textured and the props added: by a script, so the starting library plus the script rebuild it
DRESS = (f"a script, {LIBRARY}/dress_library.py, run as `story-shorts blender run {LIBRARY}/dress_library.py "
         f"{LIBRARY}/{STARTING_LIBRARY}` (layout skill), not by hand")
OVERRIDES = "driver_overrides.json"
RES, SAMPLES = "720p", 32
MEASURE_FACTS = 2  # raise it when motion_facts records more, so older facts are measured again
PREVIEW_RES, PREVIEW_SAMPLES = "360p", 8
LOW_ALPHA = 24  # fainter than this in props_rgba is sheer cloth or glass leaking through the holdout
SHEET_TILES = 48


def overrides_path(root, sid: str) -> Path:
    return clay.clay_paths(root, sid).blend.parent / OVERRIDES


# ---------------------------------------------------------------- the override file

def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and -float("inf") < v < float("inf")


def _vector(v) -> bool:
    return isinstance(v, list) and len(v) == 3 and all(_number(c) for c in v)


def _count(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def _keys(raw, where: str, known: tuple) -> dict:
    if not isinstance(raw, dict):
        raise ProjectError(f"{where} must be an object")
    unknown = [k for k in raw if k not in known]
    if unknown:
        raise ProjectError(f"{where} has unknown key(s) {', '.join(map(repr, unknown))}; the known keys are "
                           f"{', '.join(known)}")
    return raw


def _need(ok: bool, where: str, what: str) -> None:
    if not ok:
        raise ProjectError(f"{where} must be {what}")


def load_overrides(path: Path) -> dict:
    """The shot's driver_overrides.json, checked; {} when there is none."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ProjectError(f"{OVERRIDES} is not valid JSON: {e}") from None
    _keys(raw, OVERRIDES, ("library", "light_state", "samples", "camera", "move"))
    for key in ("library", "light_state"):
        _need(key not in raw or isinstance(raw[key], str) and bool(raw[key].strip()), f"{OVERRIDES} {key}", "a name")
    _need("samples" not in raw or _count(raw["samples"]), f"{OVERRIDES} samples", "a whole number above zero")
    if "camera" in raw:
        where = f"{OVERRIDES} camera"
        cam = _keys(raw["camera"], where, ("keys", "offset", "rotate_deg", "lens"))
        _need("keys" not in cam or len(cam) == 1, where, '"keys" alone, or "offset", "rotate_deg" and "lens"')
        for key in ("offset", "rotate_deg"):
            _need(key not in cam or _vector(cam[key]), f"{where}.{key}", "three numbers")
        _need("lens" not in cam or _number(cam["lens"]) and cam["lens"] > 0, f"{where}.lens", "a number above zero")
        if "keys" in cam:
            _need(isinstance(cam["keys"], list) and bool(cam["keys"]), f"{where}.keys", "a list of keys")
            for i, key in enumerate(cam["keys"]):
                at = f"{where}.keys[{i}]"
                _keys(key, at, ("frame", "loc", "look", "lens"))
                _need(_count(key.get("frame")) and _vector(key.get("loc")) and _vector(key.get("look")), at,
                      'an object with "frame" (from 1), "loc" and "look" (three numbers each)')
                _need("lens" not in key or _number(key["lens"]) and key["lens"] > 0, f"{at}.lens",
                      "a number above zero")
    moves = raw.get("move", {})
    _need(isinstance(moves, dict), f"{OVERRIDES} move", "an object of {object name pattern: change}")
    for pattern, move in moves.items():
        where = f"{OVERRIDES} move.{pattern}"
        _keys(move, where, ("offset", "yaw_deg", "ramp"))
        _need("offset" not in move or _vector(move["offset"]), f"{where}.offset", "three numbers")
        _need("yaw_deg" not in move or _number(move["yaw_deg"]), f"{where}.yaw_deg", "a number")
        ramp = move.get("ramp", [1, 1])
        _need(isinstance(ramp, list) and len(ramp) == 2 and all(_number(v) for v in ramp) and ramp[0] <= ramp[1],
              f"{where}.ramp", "[first frame, last frame]")
    return raw


def parse_frames(text: "str | None") -> "list | None":
    """--frames "10-40" or "12" as [first, last]; None when not given."""
    if text is None:
        return None
    m = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", text)
    first, last = (int(m[1]), int(m[2] or m[1])) if m else (0, 0)
    if not 1 <= first <= last:
        raise ProjectError(f"--frames {text!r} is not a frame or a range of frames such as 10-40 (frames count from 1)")
    return [first, last]


# ---------------------------------------------------------------- frames on disk

def _frame(folder: Path, n: int) -> Path:
    return Path(folder) / f"f_{n:04d}.png"


def verify_frames(folder: Path, size: tuple) -> int:
    """Delete the frames of `folder` that cannot be read whole at `size`, so they are rendered again; how many."""
    from PIL import Image

    bad = 0
    for path in sorted(Path(folder).glob("f_*.png")):
        try:
            with Image.open(path) as im:
                im.load()
                ok = im.size == size
        except (OSError, SyntaxError, ValueError):  # empty, cut off or damaged
            ok = False
        if not ok:
            path.unlink(missing_ok=True)
            bad += 1
    return bad


def _clean_alpha(path: Path) -> None:
    """Clear the faint leftovers a holdout leaves through sheer cloth and glass."""
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        a = np.array(im.convert("RGBA"))
    faint = (a[..., 3] < LOW_ALPHA) & a.any(axis=2)
    if faint.any():
        a[faint] = 0
        Image.fromarray(a).save(path)


def _write_masks(ids_dir: Path, masks: Path, ids: dict, frames: int) -> tuple:
    """masks/<name>/f_0001.png (white = that group's visible pixels) from the id frames; (names written, names left
    out because they show on no frame). They are written beside the old ones and swapped in at the end."""
    import numpy as np
    from PIL import Image

    new, old = (masks.with_name(f"{masks.name}_{x}") for x in ("new", "old"))
    for left in (new, old):
        shutil.rmtree(left, ignore_errors=True)
    seen: set = set()
    new.mkdir(parents=True)
    for name in ids:
        (new / name).mkdir()
    for n in range(1, frames + 1):
        with Image.open(_frame(ids_dir, n)) as im:
            found = clay_ids.id_map(np.asarray(im.convert("RGB")))
        for name, number in ids.items():
            mask = found == number
            if mask.any():
                seen.add(name)
            Image.fromarray(mask.astype(np.uint8) * 255).save(_frame(new / name, n))
    for name in set(ids) - seen:
        shutil.rmtree(new / name)
    try:
        if masks.exists():
            os.replace(masks, old)
        os.replace(new, masks)
    except OSError as e:  # Windows: a mask is open in a viewer
        raise ProjectError(f"could not replace {masks.name}/ ({e}); close anything that has a mask open and run the "
                           "driver command again") from None
    shutil.rmtree(old, ignore_errors=True)
    return sorted(seen), sorted(set(ids) - seen)


def _draw_paths(raw: Path, out: Path, paths: dict, colours: dict) -> None:
    from PIL import Image, ImageDraw

    with Image.open(raw) as im:
        view = im.convert("RGB")
    draw = ImageDraw.Draw(view)
    for name, line in paths.items():
        colour = tuple(round(c * 255) for c in colours[name])
        points = [tuple(p) for p in line]
        if len(points) > 1:
            draw.line(points, fill=colour, width=3)
        x, y = points[0]
        draw.ellipse([x - 5, y - 5, x + 5, y + 5], outline=colour, width=2)  # where it starts
        x, y = points[-1]
        draw.ellipse([x - 3, y - 3, x + 3, y + 3], fill=colour)
        draw.text((x + 6, y - 6), name, fill=colour)
    view.save(out)


def _sheet(beauty: Path, frames: list, out: Path, letterbox) -> None:
    step = max(1, -(-len(frames) // SHEET_TILES))
    chosen = frames[::step]
    if chosen[-1] != frames[-1]:
        chosen.append(frames[-1])
    clay.contact_sheet([_frame(beauty, n) for n in chosen], out, letterbox=letterbox)


def _encode(beauty: Path, frames: list, out: Path) -> None:
    new = out.with_name(out.stem + "_new.mp4")
    try:  # beside the old file, swapped at the end: a failed encode leaves an approved driver untouched
        encode_images([_frame(beauty, n) for n in frames], new)
        got = clip_frames(new)
        if got != len(frames):
            raise ProjectError(f"{out.name} encoded to {got} frames, not {len(frames)}")
        try:
            os.replace(new, out)
        except OSError as e:  # Windows: the old file is open in a player
            raise ProjectError(f"could not replace {out.name} ({e}); close anything that has it open and run the "
                               "driver command again") from None
    finally:
        new.unlink(missing_ok=True)


# ---------------------------------------------------------------- running Blender

def _blender(root, spec: dict, work: Path, blend=None) -> dict:
    """Run render_driver.py with `spec`; its report. A problem it names is a ProjectError."""
    spec_file, report = work / "spec.json", work / "report.json"
    spec_file.write_text(json.dumps({**spec, "report": str(report)}, indent=1), encoding="utf-8")
    code = blender.run_blender(root, SCRIPT, blend, ["--spec", spec_file])
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if data.get("error"):
        raise ProjectError(data["error"])
    if code != 0 or not data:
        raise ProjectError(f"Blender failed (exit code {code}); see its message above. Frames already rendered are "
                           "kept, so run the command again once it is fixed")
    return data


def library_files(root) -> list:
    return sorted((Path(root) / LIBRARY).glob("*.blend"))


def init_library(root) -> list:
    """Write a starting library from the film's location blockouts; the rooms it holds."""
    root = Path(root)
    out = root / LIBRARY / STARTING_LIBRARY
    if out.exists():
        raise ProjectError(f"{LIBRARY}/{STARTING_LIBRARY} already exists and is never saved over; edit it in "
                           "Blender, or rename it first to start again")
    locations = root / folders.BLENDER_LOCATIONS
    if not list(locations.glob("*.blend")):
        raise ProjectError(f"no location blockout in {folders.BLENDER_LOCATIONS}/ to start a library from; build one "
                           "first (layout skill, stage 7)")
    with tempfile.TemporaryDirectory() as tmp:
        data = _blender(root, {"mode": "init-library", "blockouts": str(locations.resolve()),
                               "out": str(out.resolve())}, Path(tmp))
    return data["rooms"]


def _character_kinds(root, sid: str) -> dict:
    """{character: "person"|"animal"} of the shot's characters."""
    return {n: "animal" if characters.character_type(Path(root) / characters.CHARACTERS / n).startswith("animal")
            else "person" for n in clay._shot_character_names(root, sid)}


def _spec(root, sid: str, cfg, overrides: dict, *, res: str, samples: int, cpu: bool) -> dict:
    """What render_driver.py needs apart from the folders and passes, after the checks that need no Blender."""
    root = Path(root)
    blend = clay.clay_paths(root, sid).blend
    if not blend.is_file():
        raise ProjectError(f"{blend.relative_to(root).as_posix()} not found; block the shot in Blender first")
    if not library_files(root):
        raise ProjectError(f"no driver library in {LIBRARY}/: run `story-shorts driver --init-library` for a starting "
                           f"one from {folders.BLENDER_LOCATIONS}/*.blend (plain materials, day and night lights), "
                           f"then texture it with {DRESS}")
    values, mine = root / clay_values.VALUES, overrides_path(root, sid)
    state = shot_fields.shot_entry(root, sid).get("state_in")
    light = state.get("light") if isinstance(state, dict) else None
    return {"shot": sid, "aspect": cfg.aspect, "res": res, "samples": samples, "cpu": cpu, "frames": None,
            "library": str((root / LIBRARY).resolve()),
            "overrides": str(mine.resolve()) if overrides else None,
            "clay_values": str(values.resolve()) if values.is_file() else None,
            "state_hint": light if isinstance(light, str) else None,
            "characters": _character_kinds(root, sid)}


def _measure_stamp(root, sid: str) -> dict:
    """What the motion facts are read from: the hash of the shot's .blend, its overrides, the clay values and every
    library .blend, and the characters they cover. Stored in measure.json, so a change is measured again."""
    root = Path(root)
    files = [clay.clay_paths(root, sid).blend, overrides_path(root, sid), root / clay_values.VALUES,
             *library_files(root)]
    sources = {f.relative_to(root).as_posix(): progress.fingerprint([f], None) for f in files if f.is_file()}
    return {"facts": MEASURE_FACTS, "sources": sources, "cast": _character_kinds(root, sid)}


def measure_is_current(root, sid: str) -> bool:
    """True when driver/measure.json is there and was measured from the blocking, overrides, clay values, libraries
    and characters as they are now."""
    try:
        data = json.loads(driver_files.driver_paths(root, sid).measure.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    stamp = _measure_stamp(root, sid)
    return isinstance(data, dict) and all(data.get(k) == v for k, v in stamp.items())


def _stamp(path: Path, stamp: dict) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**data, **stamp}), encoding="utf-8")


def run_measure(root, sid: str) -> Path:
    """Write the shot's motion facts (driver/measure.json) from the blocking as it is now, rendering nothing."""
    root = Path(root)
    cfg = load_config(root)
    p = driver_files.driver_paths(root, sid)
    overrides = load_overrides(overrides_path(root, sid))
    spec = _spec(root, sid, cfg, overrides, res=RES, samples=SAMPLES, cpu=False)  # no picture is rendered
    p.dir.mkdir(parents=True, exist_ok=True)
    stamp = _measure_stamp(root, sid)  # before the run: a change made during it is measured again
    with tempfile.TemporaryDirectory() as tmp:
        _blender(root, {**spec, "passes": [], "measure": str(p.measure.resolve()), "progress": None},
                 Path(tmp), clay.clay_paths(root, sid).blend.resolve())
    _stamp(p.measure, stamp)
    return p.measure


def run_driver(root, sid: str, *, preview: bool = False, frames: "list | None" = None, cpu: bool = False) -> dict:
    """Render what is missing of shot `sid`'s driver (or of its quick low-sample `preview`), and when every frame
    is there, encode and record it. Returns {"complete", "missing" (frames still to render), "mp4", "sheet",
    "rendered" ({pass: [frames]}), "warnings", and what Blender reported ("frames", "light_state", "device", ...)}."""
    root = Path(root)
    cfg = load_config(root)
    p = driver_files.driver_paths(root, sid)
    overrides = load_overrides(overrides_path(root, sid))
    res = PREVIEW_RES if preview else RES
    samples = PREVIEW_SAMPLES if preview else overrides.get("samples", SAMPLES)
    spec = _spec(root, sid, cfg, overrides, res=res, samples=samples, cpu=cpu)
    # before any frame is looked at: the ones a running render has not finished would be deleted as unreadable
    clay.refuse_running(progress.read(p.progress), f"the driver render of {sid}")
    require_ffmpeg()  # before a render that can take minutes
    size = frame_size(cfg.aspect, res)
    beauty = p.dir / "preview" if preview else p.beauty
    ids_dir, props = p.dir / "ids", p.props_rgba
    for folder in (beauty,) if preview else (beauty, ids_dir, props):
        folder.mkdir(parents=True, exist_ok=True)
        verify_frames(folder, size)
    new_measure = p.dir / "measure.new.json"
    stamp = _measure_stamp(root, sid)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        views = {"top": str(work / "top.png"), "side": str(work / "side.png")}
        spec.update(frames=frames, beauty=str(beauty.resolve()), progress=str(p.progress.resolve()),
                    job=f"driver {sid}" + (" preview" if preview else ""))
        if preview:
            spec.update(passes=["beauty"], measure=None)
        else:
            spec.update(passes=["beauty", "props", "ids", "views"], ids=str(ids_dir.resolve()),
                        props=str(props.resolve()), measure=str(new_measure.resolve()), views=views)
        try:
            report = _blender(root, spec, work, clay.clay_paths(root, sid).blend.resolve())
            for path in (beauty, ids_dir, props):
                if not preview or path == beauty:
                    verify_frames(path, size)
            if new_measure.is_file():
                _stamp(new_measure, stamp)
            result = _finish(root, sid, cfg, p, report, beauty, size, samples, preview, views)
        finally:
            new_measure.unlink(missing_ok=True)
    return {**report, **result}


def _finish(root, sid: str, cfg, p, report: dict, beauty: Path, size: tuple, samples: int, preview: bool,
            views: dict) -> dict:
    """Turn the rendered frames into the driver's files, once none is missing."""
    from PIL import Image

    frames = list(range(1, report["frames"] + 1))
    wanted = [beauty]
    ids_dir, props = p.dir / "ids", p.props_rgba
    locked = [] if preview else report["locked"]
    if not preview:
        wanted.append(ids_dir)
        if locked:
            for n in report["props_empty"]:
                if not _frame(props, n).is_file():
                    Image.new("RGBA", size, (0, 0, 0, 0)).save(_frame(props, n))
            for n in frames:
                if _frame(props, n).is_file():
                    _clean_alpha(_frame(props, n))
            wanted.append(props)
        else:
            shutil.rmtree(props, ignore_errors=True)
    missing = [n for n in frames if not all(_frame(folder, n).is_file() for folder in wanted)]
    result = {"complete": not missing, "missing": missing, "warnings": list(report["warnings"])}
    if missing:
        return result
    mp4 = beauty / f"{sid}_preview.mp4" if preview else p.mp4
    sheet = beauty / f"{sid}_preview_sheet.png" if preview else p.sheet
    _encode(beauty, frames, mp4)
    _sheet(beauty, frames, sheet, cfg.letterbox)
    result.update(mp4=mp4, sheet=sheet)
    if preview:
        return result

    device = report["device"]
    if device is None:  # nothing was rendered this time: keep what the frames were rendered on
        device = ((driver_files.load(root, sid) or {}).get("render") or {}).get("device")
    present, dropped = _write_masks(ids_dir, p.masks, report["ids"], len(frames))
    for view, out in (("top", p.preview_top), ("side", p.preview_side)):
        _draw_paths(Path(views[view]), out, report["views"]["paths"][view], report["views"]["colours"])
    os.replace(p.dir / "measure.new.json", p.measure)
    data = {"fps": FPS, "frames": len(frames), "duration_s": round(len(frames) / FPS, 4), "size": list(size),
            "light_state": report["light_state"], "camera": report["camera"],
            "movers": [n for n in report["movers"] if n in present],
            "locked_props": [n for n in report["locked"] if n in present],
            "people": [n for n in report["people"] if n in present],
            "first_pose": report["first_pose"], "last_pose": report["last_pose"],
            "masks": present, "masks_empty_dropped": dropped, "scene_fingerprint": report["scene_fingerprint"],
            "render": {"samples": samples, "device": device, "blender": report["blender"]}}
    sources = [clay.clay_paths(root, sid).blend, *report["libraries"]]
    sources += [f for f in (overrides_path(root, sid), root / clay_values.VALUES) if f.is_file()]
    driver_files.record_render(root, sid, data, [str(Path(s).resolve()) for s in sources])
    result["masks"] = present
    return result


# ---------------------------------------------------------------- CLI

def register(sub) -> None:
    p = sub.add_parser("driver", help="Render a driver shot's textured video from its Blender blocking (free, "
                                      "headless).")
    p.add_argument("shot", nargs="?", help=f"the shot id, e.g. S04 (renders {folders.BLENDER_SHOTS}/S04/S04.blend)")
    p.add_argument("--preview", action="store_true",
                   help="a quick 360p, low-sample video in driver/preview/; records nothing")
    p.add_argument("--frames", metavar="A-B", help="render only these frames (from 1); the video is made once every "
                                                   "frame is there")
    p.add_argument("--cpu", action="store_true", help="render on the CPU, not the GPU")
    p.add_argument("--init-library", action="store_true",
                   help=f"make a starting {LIBRARY}/{STARTING_LIBRARY} from the location blockouts")


def _motion_checks(root, sid: str) -> int:
    """Judge the facts the render wrote and print the flags; the number of must-fix ones. A shot whose motion_checks
    cannot be read is a warning here; approve refuses it."""
    from story_shorts import motion_check

    try:
        return motion_check.print_checks(root, sid, motion_check.report(root, sid))
    except ProjectError as e:
        print(f"warn  {e}")
        return 0


def run(args) -> int:
    root = find_root()
    if args.init_library:
        if args.shot or args.preview or args.frames or args.cpu:
            raise ProjectError("--init-library takes no shot and no other flag")
        rooms = init_library(root)
        print(f"Library: {LIBRARY}/{STARTING_LIBRARY} with the set of {', '.join(rooms)}, plain materials, an empty "
              f"PROPS, and day and night lights. Texture the set and add the props with {DRESS}.")
        return 0
    if not args.shot:
        raise ProjectError("name a shot (story-shorts driver S04), or pass --init-library")
    sid = args.shot
    frames = parse_frames(args.frames)
    row = shot_fields.shot_entry(root, sid)
    if shot_fields.is_edit_only(row):
        raise ProjectError(f"{sid} is made from another shot's take (edit.from); it has no driver of its own")
    before = driver_files.driver_state(root, sid)
    result = run_driver(root, sid, preview=args.preview, frames=frames, cpu=args.cpu)

    def rel(path) -> str:
        return Path(path).relative_to(root).as_posix()

    for line in result["warnings"]:
        print(f"warn  {line}")
    if row and row.get("route") != "driver":
        print(f'warn  {sid}: its route in shots.json is not "driver", so `story-shorts shot` will not use this render')
    seconds = clay._shot_seconds(root, sid)
    if seconds is not None and result["frames"] != round(seconds * FPS):
        print(f"warn  {sid}: the blocking has {result['frames']} frames; the shot is {seconds:g} s, "
              f"{round(seconds * FPS)} frames")
    counts = ", ".join(f"{name} {len(done)}" for name, done in result["rendered"].items() if done)
    print(f"Rendered now: {counts}" if counts else "Every frame was already there")
    if not result["complete"]:
        from story_shorts import motion_check

        left = motion_check._ranges([n in result["missing"] for n in range(1, result["frames"] + 1)])
        print(f"Still to render: frames {motion_check._spans(left)}. Run story-shorts driver {sid}"
              + (" --preview" if args.preview else "") + " (without --frames) to finish.")
        return 0
    print(f"{'Preview' if args.preview else 'Driver'} {sid}: {rel(result['mp4'])} ({result['frames']} frames, "
          f"{result['light_state']} light, {result['device'] or 'nothing new rendered'})")
    print(f"Contact sheet: {rel(result['sheet'])}")
    if args.preview:
        return 0
    p = driver_files.driver_paths(root, sid)
    print(f"Top and side views: {rel(p.preview_top)}, {rel(p.preview_side)}")
    print(f"Masks: {', '.join(result['masks']) or 'none'}")
    must = _motion_checks(root, sid)
    after = driver_files.driver_state(root, sid)
    if after == "approved":
        print("Identical to the approved driver: still approved.")
    else:
        if before in ("approved", "review"):
            print("This replaces an approved driver; it needs approving again.")
        if must:
            print(f"Fix the {must} must-fix motion flag{'s' if must != 1 else ''} in the blocking and run "
                  f"story-shorts driver {sid} again; approve refuses them unless the user accepts them "
                  "(--override <reason>).")
        else:
            print(f"Check the video, sheet and views against the camera plan; after the user's yes, with their "
                  f"confirmation that it shows no real face and no private text: story-shorts approve {sid}:driver "
                  "--face-free")
    return 0
