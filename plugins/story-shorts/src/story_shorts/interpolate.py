"""Retiming a piece of a clip to more frames by interpolating the in-between ones with a local model: FILM, on a
ComfyUI the user runs (comfy.py). Optional: whatever needs new frames (a slow-down) asks `available` first and passes
its reason on.

ComfyUI interpolates a whole multiple of the frames, so it is asked for a high one (MULTIPLIER) and each output frame
takes the nearest: at most 1/(2 x MULTIPLIER) of a source frame off in time. A frame that falls on a source frame is the
source's own, so the first and last are kept exactly."""
import io
import subprocess
import tempfile
from pathlib import Path

from story_shorts import comfy, media
from story_shorts.project import ProjectError

NEEDS = "needs a local ComfyUI with the FILM model"
MULTIPLIER = 8
INTERVALS = 16  # source frame pairs sent in one call, so ComfyUI never holds a whole shot's in-betweens in memory
LEVELS_OFF = 2.0  # an in-between whose colour is further than this from its neighbours' is not a rounding matter
LUMA_SHIFT = 0.3  # the most the mean luma of the source's own frames may move on the way through
# 4x4 ordered dither: adds a fraction of a level to an 8-bit picture on average
_DITHER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


def _reason(why: str) -> str:
    return f"{NEEDS} ({why})" if why else NEEDS


def available(root) -> "tuple[bool, str]":
    """(True, "") when frames can be interpolated for the film at `root`, else (False, why)."""
    client, _, why = comfy.ready(root, "film")
    return (True, "") if client else (False, _reason(why))


def _lossless(frames, size) -> bytes:
    """The bgr frames as an RGB H.264 video that decodes to exactly these pixels, so no colour matrix is involved in
    what ComfyUI reads."""
    w, h = size
    with tempfile.TemporaryDirectory(prefix="story-shorts-retime-") as tmp:
        out = Path(tmp) / "frames.mp4"
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
                            "-r", str(media.FPS), "-i", "-", "-c:v", "libx264rgb", "-qp", "0", "-preset", "ultrafast",
                            str(out)], input=b"".join(f.tobytes() for f in frames), capture_output=True)
        if r.returncode != 0:
            raise ProjectError(f"ffmpeg failed: {r.stderr.decode('utf-8', 'replace').strip()[-400:]}")
        return out.read_bytes()


def _level(data: bytes, before, after, t: float):
    """An interpolated picture as ComfyUI returned it, brought to the colour level its neighbours give it. ComfyUI
    writes its pictures by cutting off the fraction, half a level dark on average."""
    import numpy as np
    from PIL import Image

    try:
        frame = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))[..., ::-1]
    except OSError:
        raise ProjectError("ComfyUI returned something that is not a picture") from None
    if frame.shape != before.shape:
        raise ProjectError(f"ComfyUI returned a {frame.shape[1]}x{frame.shape[0]} frame, not the clip's size")
    expected = before.mean(axis=(0, 1)) * (1 - t) + after.mean(axis=(0, 1)) * t
    off = expected - frame.mean(axis=(0, 1))
    if np.abs(off).max() > LEVELS_OFF:
        raise ProjectError(f"the interpolated frames came back {np.abs(off).max():.1f} levels off the clip's colour")
    h, w = frame.shape[:2]
    dither = np.tile((np.array(_DITHER) + 0.5) / 16, (h // 4 + 1, w // 4 + 1))[:h, :w, None]
    return np.clip(np.floor(frame + off + dither), 0, 255).astype(np.uint8)


def retime(clip, first: int, count: int, out_n: int, out, root) -> Path:
    """Write to `out` the `count` frames of `clip` from frame `first` (0-based) as `out_n` frames, the in-between
    ones interpolated: picture only, in the clip's own colour tags; returns `out`. ProjectError when not
    `available`."""
    from itertools import islice

    clip, out = Path(clip), Path(out)
    client, graph, why = comfy.ready(root, "film")
    if client is None:
        raise ProjectError(f"cannot retime {clip.name}: it {_reason(why)}")
    total = media.clip_frames(clip)
    if first < 0 or count < 1 or out_n < 1 or first + count > total:
        raise ProjectError(f"cannot retime {clip.name}: frames {first} to {first + count - 1} are not in its {total}")
    size, fps, tags = media.clip_size(clip), media.clip_fps(clip), media.colour_tags(clip)
    reader = media.read_frames(clip)
    source = list(islice(reader, first, first + count))
    reader.close()
    if len(source) != count:
        raise ProjectError(f"cannot retime {clip.name}: only {len(source)} of {count} frames could be read")

    # each output frame as a position on the MULTIPLIER-times timeline
    step = (count - 1) / (out_n - 1) if out_n > 1 else 0
    picks = [round(j * step * MULTIPLIER) for j in range(out_n)]
    made = {g: source[g // MULTIPLIER] for g in picks if g % MULTIPLIER == 0}
    between = sorted({g for g in picks if g % MULTIPLIER})
    graph["4"]["inputs"]["multiplier"] = MULTIPLIER
    for chunk in sorted({g // MULTIPLIER // INTERVALS for g in between}):
        lo = chunk * INTERVALS
        hi = min(lo + INTERVALS, count - 1)
        graph["1"]["inputs"]["file"] = client.upload(_lossless(source[lo:hi + 1], size), ".mp4")
        items = client.run(graph, "5")
        if len(items) != (hi - lo) * MULTIPLIER + 1:
            raise ProjectError(f"ComfyUI returned {len(items)} frames for {hi - lo + 1}, not "
                               f"{(hi - lo) * MULTIPLIER + 1}")
        for g in between:
            i = g // MULTIPLIER
            if lo <= i < hi:
                made[g] = _level(client.fetch(items[g - lo * MULTIPLIER]), source[i], source[i + 1],
                                 (g % MULTIPLIER) / MULTIPLIER)

    part = out.with_name(f"{out.stem}.part{out.suffix}")
    try:
        media.write_frames((made[g] for g in picks), part, size, f"{fps:g}", tags, options=["-crf", "12"])
        if media.clip_frames(part) != out_n:
            raise ProjectError(f"the retimed video has {media.clip_frames(part)} frames, not {out_n}")
        kept = {g // MULTIPLIER: j for j, g in enumerate(picks) if g % MULTIPLIER == 0}  # source frame -> output frame
        shift = (media.mean_luma(part, frames=kept.values())
                 - media.mean_luma(clip, frames=[first + i for i in kept]))
        if abs(shift) > LUMA_SHIFT:
            raise ProjectError(f"retiming moved the mean luma by {shift:+.2f} (limit {LUMA_SHIFT})")
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)
    return out
