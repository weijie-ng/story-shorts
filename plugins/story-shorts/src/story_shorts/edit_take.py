"""A take with a shot's range edits applied, as a file of its own that the cut then reads like any take.

The picture frames are picked from the take as it stores them (yuv420p, in its own colour tags, no RGB round trip) and
written lossless; only a slow-down makes new ones (interpolate). The sound follows the picture: a dropped range is cut
out with 10 ms crossfades, reversed footage is silent, a speed change keeps the pitch (atempo), and frames added at the
end get the quietest stretch of the shot's own sound. The take itself is only read."""
import subprocess
import tempfile
from pathlib import Path

from story_shorts import edit_ops, interpolate, media
from story_shorts.check_cuts import rms_db
from story_shorts.media import FPS, SR
from story_shorts.project import ProjectError

SAMPLES = SR // FPS          # sound samples per frame
XF = round(0.005 * SR)       # half of the 10 ms crossfade at a join of sound
ROOM_S = 0.75                # the stretch of quiet sound that is repeated under added frames


def quietest_stretch(a, length: int, x: int) -> int:
    """Where the quietest `x` samples of the last 1.5 s before sample `length` of `a` start."""
    lo = max(0, length - round(1.5 * SR))
    best, best_db = lo, 1e9
    for s in range(lo, max(lo, length - x) + 1, SR // 20):
        w = a[s:s + x]
        if len(w) < x:
            break
        if (db := rms_db(w)) < best_db:
            best, best_db = s, db
    return best


def write(root, row: dict, sound, out: Path) -> Path:
    """Write to `out` (a .mov) the shot of the edit-list row `row` (one with a "range") made from its take row["clip"],
    `sound` being the take's own sound as the cut reads it (stereo float at 48 kHz, empty when it has none)."""
    root = Path(root)
    clip = root / row["clip"]
    first, end = row["range"]
    p = edit_ops.plan(first, end, row.get("edit") or {})
    tags, size = media.colour_tags(clip), media.clip_size(clip)
    taken = _planes(clip, first, end - first, tags, size)
    shown = [taken[k - first] for k in p.frames]
    if p.slow:
        base, slowed = out.with_name(out.stem + "_base.mov"), out.with_name(out.stem + "_slow.mp4")
        _encode(shown, base, size, tags)
        interpolate.retime(base, 0, len(shown), p.length, slowed, root)
        shown = list(_planes(slowed, 0, p.length, tags, size))
    else:
        shown = [shown[i] for i in p.picks()]
    shown += [shown[i] for i in p.tail]
    _encode(shown, out, size, tags, _sound(sound, first, end, p))
    return out


def _planes(clip, first: int, n: int, tags: dict, size):
    """Frames first..first+n-1 of `clip` at 24 fps as it stores them: an (n, bytes) array of yuv420p planes."""
    import numpy as np

    w, h = size
    each = w * h + 2 * ((w + 1) // 2) * ((h + 1) // 2)
    vf = (f"trim=start_frame={first}:end_frame={first + n},setpts=PTS-STARTPTS,fps={FPS},"
          f"scale=in_range={tags['range']}:out_range={tags['range']}:flags={media.EXACT},format=yuv420p")
    raw = _run(["ffmpeg", "-v", "error", "-i", str(clip), "-map", "0:v:0", "-vf", vf, "-sws_flags", media.EXACT,
                "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"])
    if len(raw) < n * each:
        raise ProjectError(f"{Path(clip).name} has fewer frames than the {first + n} the cut needs")
    return np.frombuffer(raw, np.uint8, n * each).reshape(n, each)


def _encode(frames, out: Path, size, tags: dict, sound=None) -> None:
    """The yuv420p `frames` as lossless H.264 tagged `tags`, with `sound` as 32-bit PCM when there is any."""
    w, h = size
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r", str(FPS),
           "-i", "-"]
    keep = ["-map", "0:v", "-vf", media.tag_filter(tags), "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p"]
    if sound is not None and len(sound):
        raw = out.with_suffix(".f32")
        raw.write_bytes(sound.astype("float32").tobytes())
        cmd += ["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(raw)]
        keep += ["-map", "1:a", "-c:a", "pcm_f32le"]
    with tempfile.TemporaryFile() as err:
        try:
            enc = subprocess.Popen([*cmd, *keep, str(out)], stdin=subprocess.PIPE, stderr=err)
        except OSError as e:
            raise ProjectError(f"could not start ffmpeg: {e}") from None
        broken = False
        try:
            for frame in frames:
                enc.stdin.write(memoryview(frame))
        except OSError:  # BrokenPipeError: the encoder died; its log says why
            broken = True
        finally:
            try:
                enc.stdin.close()
            except OSError:
                broken = True
            code = enc.wait()
        if code != 0 or broken:
            err.seek(0)
            raise ProjectError(f"ffmpeg failed writing an edited take: {_tail(err.read())}")


def _tail(err: bytes) -> str:
    return (err or b"").decode("utf-8", errors="replace").strip()[-400:]


def _run(cmd: list, data: "bytes | None" = None) -> bytes:
    how = {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}
    r = subprocess.run(cmd, capture_output=True, **how)
    if r.returncode != 0:
        raise ProjectError(f"ffmpeg failed: {_tail(r.stderr)}")
    return r.stdout


def _zeros(n: int):
    import numpy as np

    return np.zeros((n, 2), np.float32)


def _take(a, i0: int, i1: int):
    """a[i0:i1], silent where that runs outside `a`."""
    out = _zeros(i1 - i0)
    lo, hi = max(i0, 0), min(i1, len(a))
    if lo < hi:
        out[lo - i0:hi - i0] = a[lo:hi]
    return out


def _joined(a, spans):
    """The samples of the (start, end) `spans` of `a` one after another, each join a 10 ms crossfade centred on it, so
    the length is the spans' sum."""
    import numpy as np

    down = np.linspace(1, 0, 2 * XF, dtype=np.float32)[:, None]
    parts = []
    for k, (s, e) in enumerate(spans):
        last = k == len(spans) - 1
        parts.append(_take(a, s + (XF if k else 0), e - (0 if last else XF)))
        if not last:
            after = spans[k + 1][0]
            parts.append(_take(a, e - XF, e + XF) * down + _take(a, after - XF, after + XF) * (1 - down))
    return np.concatenate(parts)


def _tempo(a, n: int):
    """`a` played in n samples at its own pitch."""
    import numpy as np

    ratio, steps = len(a) / n, []
    while ratio < 0.5:  # one atempo goes down to half speed
        steps.append("atempo=0.5")
        ratio /= 0.5
    steps.append(f"atempo={ratio:.8f}")
    pipe = ["-f", "f32le", "-ar", str(SR), "-ac", "2"]
    raw = _run(["ffmpeg", "-v", "error", *pipe, "-i", "-", "-af", ",".join(steps), *pipe, "-"],
               a.astype(np.float32).tobytes())
    return _take(np.frombuffer(raw, np.float32).reshape(-1, 2), 0, n)


def _room(a, n: int):
    """n samples of the quietest stretch of the end of `a`, repeated with crossfades."""
    import numpy as np

    x = min(round(ROOM_S * SR), len(a))
    s = quietest_stretch(a, len(a), x)
    one = a[s:s + x]
    ramp = np.linspace(0, 1, XF, dtype=np.float32)[:, None]
    out = _zeros(n + x)
    for at in range(0, n, x - XF):
        piece = one.copy()
        piece[:XF] *= ramp
        piece[-XF:] *= 1 - ramp
        out[at:at + x] += piece
    return out[:n]


def _sound(a, first: int, end: int, p: "edit_ops.Plan"):
    """The take's sound `a` as the shot's Plan makes it: the frames' samples, plus, after a plain forward shot that
    ends where its range does, the take's sound past it, for the cut to carry under the next shot."""
    import numpy as np

    if not len(a):
        return a
    runs = []
    for k in sorted(p.frames):
        if runs and k == runs[-1][1]:
            runs[-1][1] = k + 1
        else:
            runs.append([k, k + 1])
    kept = _joined(a, [(s * SAMPLES, e * SAMPLES) for s, e in runs])
    if p.reverse:
        out = np.zeros_like(kept)
    elif p.length != len(p.frames):
        out = _tempo(kept, p.length * SAMPLES)
    else:
        out = kept.copy()
    if p.tail:
        more = _zeros(len(p.tail) * SAMPLES) if p.reverse else _room(kept, len(p.tail) * SAMPLES)
        out[-XF:] *= np.linspace(1, 0, XF, dtype=np.float32)[:, None]  # `more` fades in by itself
        out = np.concatenate([out, more])
    elif not p.reverse and p.length == len(p.frames) and p.frames[-1] == end - 1:
        out = np.concatenate([out, a[end * SAMPLES:]])
    return out
