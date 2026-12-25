"""ffmpeg/ffprobe helpers, each of which checks the tools exist first, and the one way to open a picture."""
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from story_shorts.project import ProjectError

FPS = 24
SR = 48000

# Exact colour. swscale's default flags lose 1.5-2 luma levels per YUV -> RGB -> YUV trip, and more on every further
# one. A global `-sws_flags` before `-i` does nothing: the flags go in every `scale` filter or are an output option,
# on the decode and on the encode. decode_args and encode_args below do both.
EXACT = "accurate_rnd+full_chroma_int"
BT709 = {"matrix": "bt709", "range": "tv", "primaries": "bt709", "transfer": "bt709"}  # what an untagged clip is
_TAG_FIELDS = {"matrix": "color_space", "range": "color_range", "primaries": "color_primaries",
               "transfer": "color_transfer"}
_MATRICES = ("bt709", "smpte170m", "bt470bg", "fcc", "smpte240m", "bt2020nc")  # what `scale` can convert with
# The same coefficients under the names every ffmpeg's `scale` knows.
_SCALE_NAMES = {"bt470bg": "smpte170m", "bt2020nc": "bt2020"}


def open_upright(path):
    """The picture at `path` as a PIL image the way it is shown. A phone stores a photo on its side and says in its EXIF
    tag how to turn it: the face check reads it turned (cv2 does), and PIL does not. A picture with nothing to turn
    comes back as opened, so its format stays known; a turned one has none."""
    from PIL import Image, ImageOps

    img = Image.open(path)
    if img.getexif().get(0x0112, 1) == 1:  # the Orientation tag
        return img
    with img:
        return ImageOps.exif_transpose(img)


def require_ffmpeg() -> None:
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise ProjectError("ffmpeg not found on PATH; install ffmpeg and ffprobe")


def _ffmpeg(args: list):
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise ProjectError(f"ffmpeg failed: {(r.stderr or '').strip()[-400:]}")


def _probe(args: list) -> str:
    r = subprocess.run(["ffprobe", "-v", "error", *args], stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise ProjectError(f"ffprobe failed: {(r.stderr or '').strip()[-400:]}")
    return r.stdout


def _cut_box(path) -> bool:
    """True when an MP4 ends before a box it declares does: cut between two packets, ffmpeg reads it to the "end"
    without a word."""
    size, at = Path(path).stat().st_size, 0
    with open(path, "rb") as f:
        if f.read(8)[4:] != b"ftyp":
            return False  # not an MP4: ffmpeg's reading is all there is
        while at < size:
            f.seek(at)
            head = f.read(16)
            length = int.from_bytes(head[:4], "big")
            if length == 0:  # the last box, to the end of the file
                return False
            if length == 1 and len(head) == 16:
                length = int.from_bytes(head[8:], "big")
            if len(head) < 8 or length < 8:
                return True
            at += length
    return at > size


def video_fault(path) -> str:
    """"" when every packet of the video at `path` is there to read, else what is wrong. A cut file can still open and
    show its full length, so the whole of it is read (copied to nowhere: well under a second). Raises ProjectError
    without ffmpeg, when nothing can be said either way."""
    require_ffmpeg()
    try:
        if _cut_box(path):
            return "the file ends early"
        _ffmpeg(["-xerror", "-i", str(path), "-map", "0:v", "-map", "0:a?", "-c", "copy", "-f", "null", "-"])
        return "" if clip_frames(path) > 0 else "it has no frames"
    except (ProjectError, OSError) as e:
        return str(e).strip().splitlines()[-1][-200:]


def stderr_tail(err: bytes) -> str:
    """The end of what ffmpeg wrote about a failure, for the message."""
    return (err or b"").decode("utf-8", errors="replace").strip()[-400:]


def capture(cmd: list, data: "bytes | None" = None) -> bytes:
    """Run an ffmpeg command, `data` on its stdin, and return its stdout; a failure is a ProjectError."""
    how = {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}
    r = subprocess.run(cmd, capture_output=True, **how)
    if r.returncode != 0:
        raise ProjectError(f"ffmpeg failed: {stderr_tail(r.stderr)}")
    return r.stdout


def feed(cmd: list, chunks, doing: str) -> None:
    """Run an ffmpeg command, writing each of `chunks` (bytes-like, never copied) to its stdin; a failure is a
    ProjectError "ffmpeg failed <doing>"."""
    with tempfile.TemporaryFile() as err:
        try:
            enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err)
        except OSError as e:
            raise ProjectError(f"could not start ffmpeg: {e}") from None
        broken = False
        try:
            for chunk in chunks:
                enc.stdin.write(memoryview(chunk).cast("B"))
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
            raise ProjectError(f"ffmpeg failed {doing}: {stderr_tail(err.read())}")


def frame_times(clip) -> tuple:
    """(the second each frame of the clip's first video stream starts at, counted from the first; the second the last
    one ends at). ValueError when a frame has no time of its own, ProjectError when there are no frames to list."""
    require_ffmpeg()
    out = _probe(["-select_streams", "v:0", "-show_entries", "packet=pts_time,duration_time", "-of", "csv=p=0",
                  str(clip)])
    packets = sorted((float(x[0]), x[1]) for x in (line.split(",") for line in out.split()) if len(x) > 1)
    if not packets:
        raise ProjectError(f"no video stream in {Path(clip).name}")
    start, (last, length) = packets[0][0], packets[-1]
    times = [t - start for t, _ in packets]
    return times, last - start + (float(length) if length != "N/A" else 1 / FPS)


def on_film_frames(clip) -> bool:
    """True when each frame of the clip sits on its own 24th of a second, so that its frame k is the one at k/24 s. True
    too for a file ffprobe cannot read: the reader that follows then says what is wrong with it."""
    try:
        times, end = frame_times(clip)
    except ProjectError:
        return True
    except ValueError:
        return False
    return abs(end - len(times) / FPS) <= 0.5 / FPS and all(abs(t - i / FPS) <= 0.25 / FPS for i, t in enumerate(times))


def trim_filter(first: int, end: "int | None" = None) -> str:
    """The filters that pick the frames first..end-1 (all from `first` when `end` is None) of a take as the film reads
    it: at 24 fps by time, so that a take at another rate, or a variable one, is cut at the seconds its notes give. A
    24 fps take passes through unchanged. Every reader that picks a frame of a take by its number starts with this."""
    to = "" if end is None else f":end_frame={end}"
    return f"fps={FPS},trim=start_frame={first}{to},setpts=PTS-STARTPTS"


def film_frames(clip) -> int:
    """How many frames a take has as the film reads it (trim_filter); clip_frames counts the ones it stores."""
    if on_film_frames(clip):
        return clip_frames(clip)
    out = capture(["ffmpeg", "-v", "error", "-i", str(clip), "-map", "0:v:0", "-vf", trim_filter(0), "-f", "framecrc",
                   "-"])
    return sum(not line.startswith(b"#") for line in out.splitlines())


def clip_frames(clip) -> int:
    require_ffmpeg()
    out = _probe(["-select_streams", "v", "-count_packets", "-show_entries", "stream=nb_read_packets",
                  "-of", "csv=p=0", str(clip)])
    try:
        return int(out.strip().strip(","))
    except ValueError:
        raise ProjectError(f"no video stream in {Path(clip).name}") from None


def clip_size(clip) -> tuple:
    """The (width, height) of the clip's first video stream."""
    require_ffmpeg()
    out = _probe(["-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(clip)])
    try:
        w, h = (int(x) for x in out.strip().strip(",").split(",")[:2])
    except ValueError:
        raise ProjectError(f"no video stream in {Path(clip).name}") from None
    return w, h


def aspect_ok(w: int, h: int, aspect: str) -> bool:
    """True when w:h is the film's aspect ("9:16") to within 1 px of rounding: |w*ah - h*aw| <= max(aw, ah).

    A 480p clip is 854x480 in 16:9 (853.3 rounded up), which the exact cross-multiplied test refuses."""
    aw, ah = (int(n) for n in aspect.split(":"))
    return abs(w * ah - h * aw) <= max(aw, ah)


def matches_aspect(clip, aspect: str) -> bool:
    """Whether the clip has the film's aspect ("9:16"), to within 1 px of rounding (see aspect_ok)."""
    w, h = clip_size(clip)
    return aspect_ok(w, h, aspect)


def has_audio(clip) -> bool:
    require_ffmpeg()
    return "audio" in _probe(["-show_entries", "stream=codec_type", "-of", "csv=p=0", str(clip)])


def audio_channels(clip) -> int:
    """How many channels `clip`'s first sound stream has."""
    require_ffmpeg()
    return int(_probe(["-select_streams", "a:0", "-show_entries", "stream=channels", "-of", "csv=p=0",
                       str(clip)]).split()[0].strip(","))


def _rate(text: str) -> float:
    """A frame rate as ffprobe writes it ("24/1", "2997/125"); 0.0 when it is "0/0" or not a rate."""
    try:
        num, _, den = text.strip().partition("/")
        return float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def clip_fps(clip) -> float:
    """The clip's average frame rate (a variable-rate clip has no single rate, so the average is what it plays at);
    ProjectError when it has no video stream."""
    require_ffmpeg()
    out = _probe(["-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate,r_frame_rate", "-of",
                  "default=nw=1", str(clip)]).strip()
    if not out:
        raise ProjectError(f"no video stream in {Path(clip).name}")
    # ffprobe prints the fields in its own order, so they are read by key: the average, else the nominal rate.
    fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    rate = _rate(fields.get("avg_frame_rate", "")) or _rate(fields.get("r_frame_rate", ""))
    if not rate:
        raise ProjectError(f"could not read the frame rate of {Path(clip).name}")
    return rate


def colour_tags(clip) -> dict:
    """{"matrix", "range", "primaries", "transfer"} of the clip's first video stream, in ffmpeg's names; a tag the
    clip does not carry (or a matrix that is not a YUV one) reads as BT709's. Providers differ (bt709 and smpte170m
    matrices both come back), so convert each clip with its own."""
    require_ffmpeg()
    out = _probe(["-select_streams", "v:0", "-show_entries", "stream=codec_type," + ",".join(_TAG_FIELDS.values()),
                  "-of", "default=nw=1", str(clip)])
    fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    if not fields:
        raise ProjectError(f"no video stream in {Path(clip).name}")
    tags = dict(BT709)
    for tag, field in _TAG_FIELDS.items():
        value = fields.get(field, "").strip()
        if value not in ("", "unknown", "reserved") and (tag != "matrix" or value in _MATRICES):
            tags[tag] = value
    return tags


def _scale_matrix(matrix: str) -> str:
    return _SCALE_NAMES.get(matrix, matrix)


def _to_rgb(tags: dict, size=None) -> str:
    """The `scale` filter that reads a picture with the matrix and range of `tags` exactly, ready for an RGB format."""
    to = f"{size[0]}:{size[1]}:" if size else ""
    return f"scale={to}in_color_matrix={_scale_matrix(tags['matrix'])}:in_range={tags['range']}:flags={EXACT}"


def decode_args(clip, size=None, pix_fmt: str = "bgr24", *, filters: str = "") -> list:
    """The whole ffmpeg command that writes the clip's video to stdout as raw `pix_fmt` (an RGB format) frames,
    converted exactly from the clip's own matrix and range (colour_tags). `size` (w, h) scales; `filters` run first,
    on the source frames (for example trim_filter(10))."""
    vf = ",".join(x for x in (filters, _to_rgb(colour_tags(clip), size), f"format={pix_fmt}") if x)
    return ["ffmpeg", "-v", "error", "-i", str(clip), "-map", "0:v:0", "-vf", vf, "-sws_flags", EXACT,
            "-f", "rawvideo", "-pix_fmt", pix_fmt, "-"]


def tag_filter(tags: dict = BT709) -> str:
    """The filter that marks a picture with `tags` without converting it. Plain `-color_*` output options lose tags on
    a raw pipe; `setparams` keeps all four."""
    return (f"setparams=colorspace={tags['matrix']}:color_primaries={tags['primaries']}:"
            f"color_trc={tags['transfer']}:range={tags['range']}")


def encode_filter(tags: dict = BT709, pix_fmt: str = "yuv420p") -> str:
    """The filter chain that turns RGB frames into `pix_fmt` (a YUV format) in the matrix and range of `tags`
    (colour_tags' shape) and tags them so."""
    return (f"scale=out_color_matrix={_scale_matrix(tags['matrix'])}:out_range={tags['range']}:flags={EXACT},"
            f"format={pix_fmt},{tag_filter(tags)}")


def conform_filter(src: dict, dst: dict, size) -> str:
    """The filter chain that scales a yuv clip with the tags `src` to `size` (w, h) as yuv420p with the tags `dst`.
    With one matrix and range it never leaves YUV; otherwise it goes through RGB, which converts on any ffmpeg."""
    if (src["matrix"], src["range"]) == (dst["matrix"], dst["range"]):
        return f"scale={size[0]}:{size[1]}:flags={EXACT},format=yuv420p,{tag_filter(dst)}"
    return f"{_to_rgb(src, size)},format=gbrp,{encode_filter(dst)}"


def encode_args(size, fps, tags: dict = BT709, *, pix_fmt: str = "bgr24") -> list:
    """The ffmpeg command that reads raw `pix_fmt` frames of `size` (w, h) at `fps` from stdin and writes H.264
    (crf 18) converted exactly and tagged with `tags`; append further output options, then the output path."""
    w, h = size
    return ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pix_fmt, "-s", f"{w}x{h}", "-r", str(fps),
            "-i", "-", "-vf", encode_filter(tags), "-sws_flags", EXACT, "-c:v", "libx264", "-crf", "18",
            "-pix_fmt", "yuv420p"]


def read_frames(clip, size=None):
    """Yield the clip's frames as (h, w, 3) bgr24 arrays at `size` (w, h; its own when None), converted exactly
    (decode_args). Close the generator to stop early."""
    import numpy as np

    w, h = size or clip_size(clip)
    with tempfile.TemporaryFile() as err:
        with subprocess.Popen(decode_args(clip, size), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=err) as p:
            done = False
            try:
                while len(raw := p.stdout.read(w * h * 3)) == w * h * 3:
                    yield np.frombuffer(raw, np.uint8).reshape(h, w, 3)
                done = True
            finally:
                if not done:
                    p.kill()
        if p.returncode != 0:
            err.seek(0)
            raise ProjectError(f"ffmpeg failed: {stderr_tail(err.read())}")


def write_frames(frames, out, size, fps, tags: dict = BT709, *, options=()) -> Path:
    """Write bgr24 `frames` of `size` (w, h) to `out` as encode_args does; `options` are further output options."""
    import numpy as np

    out = Path(out)
    feed([*encode_args(size, fps, tags), *options, str(out)], (np.ascontiguousarray(f) for f in frames),
         f"writing {out.name}")
    return out


def mean_luma(clip, frames=None, mask=None) -> float:
    """The mean of the Y plane as the clip stores it (native yuv420p, no colour conversion), over `frames` (0-based
    indices; None is every frame) and, with `mask` (an (h, w) array at the clip's size), only where it is non-zero.
    Compare two clips that should look alike with this: an exact round trip stays within 0.3."""
    import numpy as np

    w, h = clip_size(clip)
    keep = slice(None) if mask is None else np.asarray(mask) > 0
    if mask is not None and keep.shape != (h, w):
        raise ProjectError(f"the mask is {keep.shape}, but {Path(clip).name} is {(h, w)} (height, width)")
    want = None if frames is None else set(frames)
    last = None if want is None else max(want, default=-1)
    total = count = n = 0
    with tempfile.TemporaryFile() as err:
        with subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(clip), "-map", "0:v:0", "-vf",
                               "format=yuv420p,extractplanes=y", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err) as p:
            while last is None or n <= last:
                raw = p.stdout.read(w * h)
                if len(raw) < w * h:
                    break
                if want is None or n in want:
                    y = np.frombuffer(raw, np.uint8).reshape(h, w)[keep]
                    total += int(y.sum(dtype=np.int64))
                    count += y.size
                n += 1
            stopped = last is not None and n > last
            if stopped:
                p.kill()  # the rest of the clip is not asked for
        if p.returncode != 0 and not stopped:
            err.seek(0)
            raise ProjectError(f"ffmpeg failed: {err.read().decode('utf-8', 'replace').strip()[-400:]}")
    if not count:
        raise ProjectError(f"no pixels to measure in {Path(clip).name}: check the frames and the mask")
    return total / count


def _still_args(clip) -> list:
    """The output options that turn a frame of `clip` into an exact RGB still, from the clip's own colour tags. None
    for a file ffprobe cannot read: ffmpeg then says what is wrong with it."""
    try:
        tags = colour_tags(clip)
    except ProjectError:
        return []
    return ["-vf", f"{_to_rgb(tags)},format=rgb24", "-sws_flags", EXACT]


def frame_at(clip, out: Path, at: float) -> Path:
    """The frame at `at` seconds, its colour converted exactly."""
    require_ffmpeg()
    out = Path(out)
    _ffmpeg(["-ss", f"{max(at, 0):.3f}", "-i", str(clip), "-frames:v", "1", *_still_args(clip), str(out)])
    return out


def film_still(clip, n: int, out: Path) -> Path:
    """Frame n of the take as the film reads it (trim_filter), its colour converted exactly; no file when the take ends
    before it."""
    require_ffmpeg()
    out = Path(out)
    vf = f"{trim_filter(n, n + 1)},{_to_rgb(colour_tags(clip))},format=rgb24"
    _ffmpeg(["-i", str(clip), "-map", "0:v:0", "-vf", vf, "-sws_flags", EXACT, "-frames:v", "1", str(out)])
    return out


def last_frame(clip, out: Path) -> Path:
    """The clip's final frame, of a take at another rate the last one a cut shows.
    -update 1 rewrites the image for every frame of the last half second,
    leaving the final one; a tighter -sseof can land past the last frame and write nothing while exiting 0."""
    require_ffmpeg()
    out = Path(out)
    out.unlink(missing_ok=True)
    if not on_film_frames(clip):
        return film_still(clip, film_frames(clip) - 1, out)
    _ffmpeg(["-sseof", "-0.5", "-i", str(clip), *_still_args(clip), "-update", "1", str(out)])
    if not out.exists() or out.stat().st_size == 0:
        raise ProjectError(f"could not extract the last frame from {Path(clip).name}")
    return out


def cut_frame(clip, trim: float, out: Path) -> Path:
    """The last frame shown before a cut at `trim` seconds: the frame just before the trim point."""
    end = min(math.ceil(trim * FPS - 1e-6), film_frames(clip))  # edit_ops.frame_range's rule
    return film_still(clip, max(end - 1, 0), out)


def clip_duration(clip) -> float:
    """Seconds in the clip's first video stream (the container's duration when the stream has none)."""
    require_ffmpeg()
    for entry in (["-select_streams", "v:0", "-show_entries", "stream=duration"], ["-show_entries", "format=duration"]):
        out = _probe([*entry, "-of", "csv=p=0", str(clip)]).strip().strip(",")
        try:
            return float(out)
        except ValueError:
            continue
    raise ProjectError(f"could not read the length of {Path(clip).name}")


def whole_seconds(clip, tol: float = 0.1, family: str = "Omni") -> int:
    """The clip's length as whole seconds; ProjectError when it is more than `tol` from a whole number.
    A restyle model that takes whole seconds only (`family` names it) refuses an input that isn't."""
    seconds = clip_duration(clip)
    n = round(seconds)
    if n < 1 or abs(seconds - n) > tol:
        raise ProjectError(f"{Path(clip).name} is {seconds:.2f} s; {family} takes whole seconds only (±{tol:g} s), "
                           "so pad it to whole seconds first")
    return n


# H.264 for clay and trims: near-lossless flat colours, no metadata that changes between runs
_H264 = ["-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
_STABLE = ["-map_metadata", "-1", "-fflags", "+bitexact"]


def encode_images(images, out: Path, *, hold: int = 1, frames: int | None = None) -> Path:
    """A 24 fps H.264 of `images` in order, each held `hold` frames (2 for drawings on twos), cut to `frames`;
    converted exactly and tagged bt709."""
    require_ffmpeg()
    images = [Path(p) for p in images]
    if not images:
        raise ProjectError("no images to encode")
    out = Path(out)
    with tempfile.TemporaryDirectory() as tmp:
        for i, src in enumerate(images):  # the image demuxer needs one unbroken number sequence
            shutil.copyfile(src, Path(tmp) / f"d_{i:05d}{src.suffix}")
        count = ["-frames:v", str(frames)] if frames else []
        _ffmpeg(["-framerate", f"{FPS}/{hold}", "-start_number", "0", "-i", str(Path(tmp) / f"d_%05d{images[0].suffix}"),
                 "-r", str(FPS), *count, "-vf", encode_filter(), "-sws_flags", EXACT, *_H264, *_STABLE, str(out)])
    return out


def pad_to_whole_seconds(src: Path, out: Path) -> tuple[float, int]:
    """Copy a 24 fps clip to `out`, holding its last frame until the length is whole seconds (video only).
    Returns (real_s, padded_s): the source length and the padded length."""
    frames = clip_frames(src)
    padded = max(-(-frames // FPS), 1)
    extra = padded * FPS - frames
    vf = f"tpad=stop_mode=clone:stop={extra}" if extra else "null"
    _ffmpeg(["-i", str(src), "-an", "-vf", vf, "-frames:v", str(padded * FPS), *_H264, *_STABLE, str(out)])
    return round(frames / FPS, 4), padded


def hold_to(src: Path, out: Path, seconds: float) -> Path:
    """Copy a clip that is under a second short of `seconds` to `out`, its last frame (and silence) held up to them."""
    require_ffmpeg()
    out = Path(out)
    _ffmpeg(["-i", str(src), "-vf", "tpad=stop_mode=clone:stop_duration=1", "-af", "apad", "-t", f"{seconds:.4f}",
             *_H264, "-c:a", "aac", "-ar", str(SR), str(out)])
    return out


def trim(src: Path, out: Path, seconds: float) -> Path:
    """The first `seconds` of `src`, re-encoded so the cut is frame-accurate; sound is kept when there is any."""
    if seconds <= 0:
        raise ProjectError(f"trim length must be more than 0 s (got {seconds})")
    require_ffmpeg()
    out = Path(out)
    _ffmpeg(["-i", str(src), "-t", f"{seconds:.4f}", *_H264, "-c:a", "aac", "-ar", str(SR), str(out)])
    return out


def cut_segment(src, out: Path, start_s: float, end_s: float) -> Path:
    """`[start_s, end_s)` of `src`, re-encoded so the cut is frame-accurate; sound is kept when there is any."""
    if end_s <= start_s:
        raise ProjectError(f"a segment must end after it starts (got {start_s:.3f} s to {end_s:.3f} s)")
    require_ffmpeg()
    out = Path(out)
    _ffmpeg(["-i", str(src), "-ss", f"{start_s:.4f}", "-t", f"{end_s - start_s:.4f}", *_H264, "-c:a", "aac",
             "-ar", str(SR), str(out)])
    return out


def frame_size(aspect: str, res: str) -> tuple[int, int]:
    """(width, height) of a frame: 360p or 720p is the short side, 9:16 is vertical and 16:9 widescreen."""
    short = {"360p": 360, "720p": 720}[res]
    long = short * 16 // 9
    return (short, long) if aspect == "9:16" else (long, short)
