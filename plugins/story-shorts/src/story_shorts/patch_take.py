"""`story-shorts patch <take>`: replace a masked area of a take, filmed by a still camera, with a clean plate, free and
without any model. The result is a new take; the source take is never changed.

The plate is one frame of the take (`--plate frame:N`) or a still, for example a repainted frame. Per frame: what
differs from the take's still background (someone passing in front) stays on top, the plate takes on the light of the
frame, and the change fades in inside the mask. A camera that moves is refused, since the plate would slide on it.

The patch is laid into the take's own YUV planes, so what is outside the mask is copied, never converted: a trip
through RGB would clip blacks and whites outside video range."""
import itertools
import math
import re
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from story_shorts import folders, media, paid_results, records, shotfile
from story_shorts.fix_frame import read_mask, soft_alpha
from story_shorts.project import ProjectError, find_root

OUT_DIR = f"{folders.QC}/patch"
FEATHER = 4  # px the patch fades over, inside the mask
# A frame differs from the background by more than this (of 255, any channel, lightly blurred): something is moving
# there. From one film's plate fix; provisional.
MOVING = 14
MOVING_GROW = 5  # px the moving area grows, to keep its soft edge and contact shadow
STILL_PX = 1.0  # the camera counts as still while the background shifts less than this; chosen, not calibrated
MIN_POINTS = 8  # points of the set that must be followed to say anything about the camera
CHECK_EVERY = 6  # frames between camera checks
SAMPLES = 32  # frames the background is the median of
RELIGHT_SIGMA, RELIGHT_RANGE = 10, (0.75, 1.35)
LIFT = 8  # added to both sides of the light ratio, so dark areas do not swing it
RAMP = 4  # frames the patch fades in after --from and out before --to
LUMA_SHIFT = 0.3  # the most the mean luma outside the mask may move
CODEC_LEVELS = 4  # 99.9 % of the pixels outside the mask should stay within this; more is reported
HELD_NOTE = 0.9  # less of the mask than this replaced on some frame is said, since a fault can be held back too
# 8-bit planar YUV -> (pixels across, down) that share a chroma sample; a take stored otherwise is read as the first
PLANAR = {"yuv420p": (2, 2), "yuv422p": (2, 1), "yuv444p": (1, 1)}
# (Kr, Kb) of each matrix media.colour_tags can give
WEIGHTS = {"bt709": (0.2126, 0.0722), "smpte170m": (0.299, 0.114), "bt470bg": (0.299, 0.114), "fcc": (0.30, 0.11),
           "smpte240m": (0.212, 0.087), "bt2020nc": (0.2627, 0.0593)}


def _take(root: Path, name: str) -> tuple:
    """(clip, shot id, take id, res) of the take `name`: a file of 06_generations/, by path or by name."""
    gen = (root / folders.GENERATIONS).resolve()
    path = next((p.resolve() for p in (Path(name), root / name, gen / name) if p.is_file()), None)
    found = path and re.fullmatch(rf"({shotfile.SHOT_ID})_(T\d+)_([^_.]+)\.mp4", path.name)
    if not found or path.parent != gen or not shotfile.shot_path(root, found.group(1)).exists():
        raise ProjectError(f"{name} is not a take: name a {folders.GENERATIONS}/<shot>_<take>_<res>.mp4 of a shot "
                           f"with a {folders.PROMPTS} file")
    return (path, *found.groups())


def _layout(clip) -> tuple:
    """(the pixel format to read the clip in as it is stored, its planar name, colour tags, chroma location or "")."""
    out = media._probe(["-select_streams", "v:0", "-show_entries", "stream=pix_fmt,chroma_location", "-of",
                        "default=nw=1", str(clip)])
    fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    stored, tags = fields.get("pix_fmt", "").strip(), media.colour_tags(clip)
    fmt = stored.replace("yuvj", "yuv")
    if stored.startswith("yuvj"):  # the old name for full range
        tags["range"] = "pc"
    if fmt not in PLANAR:
        stored = fmt = next(iter(PLANAR))
    sited = fields.get("chroma_location", "").strip()
    return stored, fmt, tags, "" if sited == "unspecified" else sited


def _planes(clip, size):
    """Yield the clip's frames as (y, u, v) arrays of the values it stores (see _layout)."""
    import numpy as np

    stored, fmt, _, _ = _layout(clip)
    w, h = size
    sx, sy = PLANAR[fmt]
    cw, ch = -(-w // sx), -(-h // sy)
    total = w * h + 2 * cw * ch
    with tempfile.TemporaryFile() as err:
        with subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(clip), "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt",
                               stored, "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err) as p:
            done = False
            try:
                while len(raw := p.stdout.read(total)) == total:
                    all_of = np.frombuffer(raw, np.uint8)
                    yield (all_of[:w * h].reshape(h, w), all_of[w * h:w * h + cw * ch].reshape(ch, cw),
                           all_of[w * h + cw * ch:].reshape(ch, cw))
                done = True
            finally:
                if not done:
                    p.kill()
        if p.returncode != 0:
            err.seek(0)
            raise ProjectError(f"ffmpeg failed: {media.stderr_tail(err.read())}")


def _to_planes(picture, fmt: str, tags: dict):
    """A bgr picture as (y, u, v) in the take's format, matrix and range."""
    import numpy as np

    h, w = picture.shape[:2]
    sx, sy = PLANAR[fmt]
    cw, ch = -(-w // sx), -(-h // sy)
    raw = media.capture(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-i", "-",
                         "-vf", media.encode_filter(tags, fmt), "-sws_flags", media.EXACT, "-f", "rawvideo",
                         "-pix_fmt", fmt, "-"], np.ascontiguousarray(picture).tobytes())
    all_of = np.frombuffer(raw, np.uint8)
    return (all_of[:w * h].reshape(h, w), all_of[w * h:w * h + cw * ch].reshape(ch, cw),
            all_of[w * h + cw * ch:].reshape(ch, cw))


def _yuv_change(change, tags: dict):
    """A difference of bgr values as the difference of y, u and v it makes."""
    kr, kb = WEIGHTS[tags["matrix"]]
    blue, green, red = change[..., 0], change[..., 1], change[..., 2]
    y = kr * red + (1 - kr - kb) * green + kb * blue
    u, v = (blue - y) / (2 * (1 - kb)), (red - y) / (2 * (1 - kr))
    if tags["range"] != "pc":
        y, u, v = y * (219 / 255), u * (224 / 255), v * (224 / 255)
    return y, u, v


def _shared(values, sub: tuple):
    """The mean of `values` over each block of pixels that shares a chroma sample."""
    sx, sy = sub
    h, w = values.shape
    return values.reshape(h // sy, sy, w // sx, sx).mean(axis=(1, 3))


def _lay(planes, plate, change, alpha, whole, area, sub: tuple):
    """A copy of the frame's `planes` with the plate, moved by `change` (the light), blended in by `alpha` over `area`.
    A chroma sample is changed only when every pixel that shares it is in the mask (`whole`), so one that a pixel
    outside also uses stays the take's own."""
    import numpy as np

    sx, sy = sub
    rows, cols = area
    chroma = (slice(rows.start // sy, -(-rows.stop // sy)), slice(cols.start // sx, -(-cols.stop // sx)))
    out = []
    for i, (plane, over, moved) in enumerate(zip(planes, plate, change)):
        cut = chroma if i else area
        weight = _shared(alpha, sub) * whole if i else alpha
        if i:
            moved = _shared(moved, sub)
        new = plane.copy()
        new[cut] = np.clip(np.rint(plane[cut] * (1 - weight) + (over[cut] + moved) * weight), 0, 255)
        out.append(new)
    return out


class _Camera:
    """How far the background of a frame has shifted from the first one given. Points of the set outside the mask are
    followed, and the median is taken within each sixteenth of the frame and then over those, so something passing
    does not count. Grain and a change of light are taken out first: both would read as movement."""

    def __init__(self, first, mask):
        import cv2
        import numpy as np

        self.ref = self._flat(first)
        away = cv2.dilate(mask.astype(np.uint8), np.ones((15, 15), np.uint8)) == 0  # clear of the mask's edge
        points = cv2.goodFeaturesToTrack(self.ref, maxCorners=400, qualityLevel=0.05,
                                         minDistance=max(5, mask.shape[1] // 80), mask=away.astype(np.uint8))
        self.points = points if points is not None and len(points) >= MIN_POINTS else None  # None: cannot judge

    @staticmethod
    def _flat(frame):
        import cv2
        import numpy as np

        gray = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), 2.5)
        return np.clip((gray - cv2.GaussianBlur(gray, (0, 0), 12)) * 2 + 128, 0, 255).astype(np.uint8)

    def shift(self, frame) -> float:
        """The shift in px; inf when too little of the set can be found again."""
        import cv2
        import numpy as np

        now = self._flat(frame)
        there, found, _ = cv2.calcOpticalFlowPyrLK(self.ref, now, self.points, None)
        back, again, _ = cv2.calcOpticalFlowPyrLK(now, self.ref, there, None)
        ok = (found[:, 0] == 1) & (again[:, 0] == 1) & (np.linalg.norm(back - self.points, axis=2)[:, 0] < 0.5)
        if ok.sum() < MIN_POINTS:
            return math.inf
        moved = np.linalg.norm(there - self.points, axis=2)[:, 0][ok]
        x, y = self.points[ok][:, 0].T
        cell = (y * 4 // self.ref.shape[0]).astype(int) * 4 + (x * 4 // self.ref.shape[1]).astype(int)
        parts = [np.median(moved[cell == c]) for c in np.unique(cell) if (cell == c).sum() >= 3]
        return float(np.median(parts if len(parts) >= 2 else moved))


def _level(image) -> tuple:
    """(the image lightly blurred, its median level): what `_moving` compares."""
    import cv2
    import numpy as np

    soft = cv2.GaussianBlur(image.astype(np.float32), (0, 0), 1.5)
    return soft, np.median(soft[::8, ::8])


def _moving(frame, still):
    """Where `frame` shows something the still background does not, as a bool array. `still` is the background's
    `_level`, worked out once for a whole take."""
    import cv2
    import numpy as np

    f, level = _level(frame)
    b, of_still = still
    light = level / max(float(of_still), 1.0)  # a fade or a flicker is not a mover
    blue, green, red = cv2.split(cv2.absdiff(f, b * light))  # cv2's maximum: numpy's over the channels is slow
    changed = (cv2.max(cv2.max(blue, green), red) > MOVING).astype(np.uint8)
    changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    size = 2 * MOVING_GROW + 1
    return cv2.dilate(changed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))) > 0


def _around(mask) -> tuple:
    """The slices of the frame a patch of `mask` has to work on: its bounding box, and as far around it as the
    relight's blur reaches, so what is worked out inside the box is what the whole frame would give. They start and end
    on even pixels, where chroma samples do."""
    import cv2
    import numpy as np

    x, y, w, h = cv2.boundingRect(mask.astype(np.uint8))
    reach = 4 * RELIGHT_SIGMA  # half the width of OpenCV's kernel for a float image
    top, left = (max(0, y - reach) // 2) * 2, (max(0, x - reach) // 2) * 2
    bottom, right = (y + h + reach + 1) // 2 * 2, (x + w + reach + 1) // 2 * 2
    return np.s_[top:min(bottom, mask.shape[0]), left:min(right, mask.shape[1])]


def _relit(plate, frame, use, area):
    """The `area` (slices) of the plate in the frame's light: scaled per pixel and channel by how much brighter
    `frame` is than the plate nearby, judged on the pixels of `use` (the whole frame's figure where there are none
    near), so the patch follows the take's light drift, flicker and soft shadows."""
    import cv2
    import numpy as np

    seen_all = use.astype(np.uint8)
    weight = use[area].astype(np.float32)
    near = cv2.GaussianBlur(weight, (0, 0), RELIGHT_SIGMA)[..., None]
    means = []
    for img in (frame, plate):
        overall = np.float32(cv2.mean(img, seen_all)[:3])  # 0 where nothing is seen
        seen = img[area].astype(np.float32) * weight[..., None]
        means.append((cv2.GaussianBlur(seen, (0, 0), RELIGHT_SIGMA) + 0.01 * overall) / (near + 0.01) + LIFT)
    gain = np.clip(means[0] / means[1], *RELIGHT_RANGE)
    return np.clip((plate[area] + float(LIFT)) * gain - LIFT, 0, 255)


def _still_plate(root: Path, name: str, size):
    """A still plate as bgr at the take's size."""
    import cv2
    import numpy as np

    path = next((p for p in (Path(name), root / name) if p.is_file()), None)
    if path is None:
        raise ProjectError(f"--plate {name}: give frame:N (a frame of the take) or a picture file")
    try:
        with media.open_upright(path) as img:
            plate = np.asarray(img.convert("RGB"))[..., ::-1]
    except OSError as e:
        raise ProjectError(f"could not read the plate {name} ({e})") from None
    w, h = size
    ph, pw = plate.shape[:2]
    if (pw, ph) != (w, h):
        if abs(pw * h - ph * w) > max(pw, ph):
            raise ProjectError(f"the plate is {pw}x{ph}, not the shape of the {w}x{h} take")
        plate = cv2.resize(plate, (w, h), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(plate)


def _outside(clip, out, mask, size) -> tuple:
    """(mean luma shift, 99.9th percentile of the luma difference) outside the mask, from the two files' own Y."""
    import numpy as np

    total, counts = 0, np.zeros(256, np.int64)
    for (before, *_), (after, *_) in zip(_planes(clip, size), _planes(out, size)):
        diff = after[~mask].astype(np.int16) - before[~mask]
        total += int(diff.sum(dtype=np.int64))
        counts += np.bincount(np.abs(diff), minlength=256)
    return total / counts.sum(), int(np.searchsorted(np.cumsum(counts), 0.999 * counts.sum()))


def _sheet(out: Path, rows, mask) -> None:
    """One row per (frame number, before, after): before, after, and six times their difference."""
    import cv2
    import numpy as np

    edge = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
    lines = []
    for n, before, after in rows:
        diff = np.clip(cv2.absdiff(before, after).astype(np.int32) * 6, 0, 255).astype(np.uint8)
        diff[edge] = (0, 220, 255)
        line = cv2.hconcat([before, after, diff])
        line = cv2.resize(line, (round(line.shape[1] * 360 / line.shape[0]), 360), interpolation=cv2.INTER_AREA)
        cv2.putText(line, f"frame {n}: before / after / difference x6", (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (0, 220, 255), 1, cv2.LINE_AA)
        lines.append(line)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".png", cv2.vconcat(lines))[1].tofile(str(out))  # imwrite fails silently on a non-ASCII path


def patch_take(root: Path, name: str, *, plate: str, boxes=(), mask_png: str = None, start_s: float = None,
               end_s: float = None, feather: float = FEATHER, solid: bool = False,
               allow_camera_move: bool = False) -> str:
    """Write a patched copy of the take as the shot's next take and return its take id. `solid` replaces the whole
    mask in every frame, also where something moves (for a set piece that moved and nothing passes in front of)."""
    import numpy as np

    from story_shorts import edit_compare
    from story_shorts.take_cmd import new_take

    root = Path(root).resolve()
    clip, sid, source, res = _take(root, name)
    size, fps, total = media.clip_size(clip), media.clip_fps(clip), media.clip_frames(clip)
    start = 0 if start_s is None else round(start_s * fps)
    end = total if end_s is None else min(round(end_s * fps), total)
    if not 0 <= start < end:
        raise ProjectError(f"--from and --to must give a part of the take, which is {total / fps:.2f} s long")
    mask = read_mask(root, size, boxes, mask_png)
    if mask.all():
        raise ProjectError("the mask covers the whole frame; patch replaces an area of it")
    still = None
    from_frame = re.fullmatch(r"frame:(\d+)", plate)
    plate_n = int(from_frame.group(1)) if from_frame else None
    if from_frame:
        if plate_n >= total:
            raise ProjectError(f"--plate {plate}: the take has frames 0 to {total - 1}")
    else:
        still = _still_plate(root, plate, size)

    # first pass: the plate frame, samples of the background, and whether the camera holds still
    wanted = {int(i) for i in np.linspace(start, end - 1, min(SAMPLES, end - start))}
    samples, camera, moved, plate_frame = [], None, 0.0, None
    for i, frame in enumerate(media.read_frames(clip)):
        if i == plate_n:
            plate_frame = frame
        if i in wanted:
            samples.append(frame)
        in_range = start <= i < end
        if in_range and camera is None:
            camera = _Camera(frame, mask)
        if in_range and camera.points is not None and ((i - start) % CHECK_EVERY == 0 or i == end - 1):
            moved = max(moved, camera.shift(frame))
    if plate_n is not None and camera.points is not None:
        moved = max(moved, camera.shift(plate_frame))
    if camera.points is None and not allow_camera_move:
        raise ProjectError("cannot tell whether the camera holds still: there is too little textured area outside the "
                           "mask; if it is locked, pass --allow-camera-move")
    if moved >= STILL_PX:
        how = f"shifts {moved:.1f} px" if math.isfinite(moved) else "can no longer be followed"
        if not allow_camera_move:
            raise ProjectError(f"the camera moves (the background {how}), so a plate would slide on it; patch needs "
                               "a still camera. --from/--to can keep to a still part, or --allow-camera-move patches "
                               "anyway")
        print(f"warning: the background {how}; look at the patched area for sliding")
    background = np.median(np.stack(samples), axis=0).astype(np.uint8)
    stored, fmt, tags, sited = _layout(clip)
    sub = PLANAR[fmt]
    if still is None:
        still = plate_frame
        plate_planes = next(itertools.islice(_planes(clip, size), plate_n, None))
    else:
        plate_planes = _to_planes(still, fmt, tags)
    if from_frame is None and camera.points is not None:
        set_of_take = _Camera(background, mask)
        off = set_of_take.shift(still) if set_of_take.points is not None else 0.0
        if off >= STILL_PX:
            how = f"sits {off:.1f} px off" if math.isfinite(off) else "does not match"
            print(f"warning: the plate {how} the take's background; look for a doubled edge")

    soft = soft_alpha(mask, feather)
    area = _around(soft > 0)  # only here is the frame changed, so only here is the plate relit and blended
    soft, core = soft[area], soft[area] >= 0.5
    whole = _shared(mask[area].astype(np.float32), sub) == 1
    level = _level(background)
    steady = ~mask & ~_moving(still, level)  # plate and take show the same set there: the light is read from it
    coverage = []
    shown = {start, (start + end - 1) // 2, end - 1}

    def patched():
        import cv2

        for i, (frame, planes) in enumerate(zip(media.read_frames(clip), _planes(clip, size))):
            if not start <= i < end:
                yield from planes
                continue
            moving = _moving(frame, level)
            alpha = soft
            if not solid:
                alpha = soft * (1 - cv2.GaussianBlur(moving[area].astype(np.float32), (0, 0), 1.5))
                coverage.append((float((alpha[core] >= 0.5).mean()), i))
            ramp = min(1.0, (i - start + 1) / RAMP if start else 1.0, (end - i) / RAMP if end < total else 1.0)
            light = _relit(still, frame, steady & ~moving, area) - still[area]
            yield from _lay(planes, plate_planes, _yuv_change(light, tags), alpha * ramp, whole, area, sub)

    gen = root / folders.GENERATIONS
    with tempfile.TemporaryDirectory(prefix="patch-", dir=gen) as tmp:  # its own folder: no half file looks like a take
        video, part = Path(tmp) / "picture.mp4", Path(tmp) / "patched.mp4"
        rate = str(Fraction(fps).limit_denominator(1001))  # 24000/1001 stays that, not 23.976
        media.feed(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", fmt, "-s", f"{size[0]}x{size[1]}",
                    "-r", rate, "-i", "-", "-vf", media.tag_filter(tags), "-c:v", "libx264", "-crf", "12",
                    "-pix_fmt", fmt, *(["-chroma_sample_location", sited] if sited else []), str(video)],
                   (np.ascontiguousarray(plane) for plane in patched()), f"writing {video.name}")
        media._ffmpeg(["-i", str(video), "-i", str(clip), "-map", "0:v:0", "-map", "1:a?", "-c", "copy",
                       "-movflags", "+faststart", str(part)])  # the sound as it is, not encoded again
        if media.clip_frames(part) != total:
            raise ProjectError(f"the patched video has {media.clip_frames(part)} frames, the take {total}")
        shift, spread = _outside(clip, part, mask, size)
        if abs(shift) > LUMA_SHIFT:
            raise ProjectError(f"the mean luma outside the mask moved by {shift:+.2f} (limit {LUMA_SHIFT}) when the "
                               "video was written again; no take was added: fix the flaw another way, such as a paid "
                               "edit of the take")
        with new_take(root, sid) as tid:
            target = gen / f"{sid}_{tid}_{res}.mp4"
            part.replace(target)
            shotfile.append_take(root, sid, tid, res, _notes(root, sid, source, plate, start / fps, end / fps))

    edit_compare.record(root, sid, tid, target, clip, source,  # check-clip then puts the two side by side
                        f"replace one area of the frame with a clean plate ({plate}) from {start / fps:g}s to "
                        f"{end / fps:g}s, and change nothing else")
    report = root / OUT_DIR / f"{target.stem}.png"
    pairs = enumerate(zip(media.read_frames(clip), media.read_frames(target)))
    _sheet(report, [(i, before, after) for i, (before, after) in pairs if i in shown], mask)
    least = min(coverage, default=(1.0, start))
    shift_px = round(moved, 2) if camera.points is not None and math.isfinite(moved) else None  # None: not measured
    records.write_json(report.with_suffix(".json"), {
        "source": f"{folders.GENERATIONS}/{clip.name}", "plate": plate, "boxes": list(boxes or []), "mask": mask_png,
        "frames": [start, end], "solid": solid, "camera_shift_px": shift_px,
        "outside_luma_shift": round(shift, 3), "outside_p999": spread,
        "least_replaced": round(least[0], 2)})
    print(f"saved {folders.GENERATIONS}/{target.name}  (free; {source} is unchanged)")
    print(f"outside the mask: mean luma shift {shift:+.2f}, 99.9 % of pixels within {spread} of 255")
    if spread > CODEC_LEVELS:
        print(f"warning: more than the usual codec noise ({CODEC_LEVELS}) outside the mask; compare the two takes")
    if least[0] < HELD_NOTE:
        print(f"note: on frame {least[1]} only {100 * least[0]:.0f} % of the masked area was replaced: the rest "
              "differs from the take's still background, so it was left as something passing in front. If it is the "
              "fault itself, there for only part of the take, patch that part with --from/--to; if nothing passes "
              "there, --solid replaces it all")
    print(f"before/after: {OUT_DIR}/{report.name}. Look at it and play the take; to keep it: story-shorts take keep "
          f"{sid} {tid}")
    print(f"next: story-shorts check-clip {sid} --take {tid} (it compares it with {source})")
    return tid


def _notes(root: Path, sid: str, source: str, plate: str, start_s: float, end_s: float) -> str:
    """The new take's row: what it is, and the source's cut points and recorded length, which still hold."""
    row = next((t for t in shotfile.takes(root, sid) if t.take == source), None)
    carried = ""
    if row is not None:
        carried += f", trim {row.trim:g}s" if row.trim is not None else ""
        carried += f", head {row.head:g}s" if row.head is not None else ""
        length = shotfile.recorded_seconds(row.notes)
        carried += f", trim to {length:g}s" if length is not None else ""
    # without spaces a file's name cannot read as a cut point ("trim 3s") or end the table's cell
    what = plate if plate.startswith("frame:") else re.sub(r"[\s|]+", "_", Path(plate).name)
    return f"{paid_results.PATCHED}{source}{carried}: plate {what}, {start_s:g}s to {end_s:g}s, US$0"


def register(sub) -> None:
    p = sub.add_parser("patch", help="Replace an area of a still-camera take with a clean plate (free, no model); "
                                     "the result is a new take.")
    p.add_argument("take", help=f"the take's clip, e.g. {folders.GENERATIONS}/S01_T02_480p.mp4")
    p.add_argument("--plate", required=True, metavar="frame:N|PNG",
                   help="what to put there: frame N of the take (counted from 0; N = seconds x fps) or a still of the "
                        "take's shape")
    p.add_argument("--box", action="append", default=[], metavar="x0,y0,x1,y1",
                   help="a rectangle to replace, in the take's pixels (repeatable)")
    p.add_argument("--mask", metavar="PNG", help="a mask of the take's size: white is replaced")
    p.add_argument("--from", dest="start_s", type=float, metavar="S",
                   help="patch from this second (default: the start)")
    p.add_argument("--to", dest="end_s", type=float, metavar="S", help="patch up to this second (default: the end)")
    p.add_argument("--feather", type=float, default=FEATHER, help=f"px the patch fades over (default {FEATHER})")
    p.add_argument("--solid", action="store_true",
                   help="replace the whole mask even where it moves; only when nothing passes in front of it")
    p.add_argument("--allow-camera-move", action="store_true",
                   help="patch although the camera moves or cannot be judged; look for sliding")


def run(args) -> int:
    patch_take(find_root(), args.take, plate=args.plate, boxes=args.box, mask_png=args.mask, start_s=args.start_s,
               end_s=args.end_s, feather=args.feather, solid=args.solid, allow_camera_move=args.allow_camera_move)
    return 0
