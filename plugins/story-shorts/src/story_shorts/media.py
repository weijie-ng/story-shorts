"""ffmpeg/ffprobe helpers. Every function checks the tools exist first."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from story_shorts.project import ProjectError

FPS = 24
SR = 48000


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


def frame_at(clip, out: Path, at: float) -> Path:
    """The frame at `at` seconds."""
    require_ffmpeg()
    out = Path(out)
    _ffmpeg(["-ss", f"{max(at, 0):.3f}", "-i", str(clip), "-frames:v", "1", str(out)])
    return out


def last_frame(clip, out: Path) -> Path:
    """The clip's final frame. -update 1 rewrites the image for every frame of the last half second,
    leaving the final one; a tighter -sseof can land past the last frame and write nothing while exiting 0."""
    require_ffmpeg()
    out = Path(out)
    out.unlink(missing_ok=True)
    _ffmpeg(["-sseof", "-0.5", "-i", str(clip), "-update", "1", str(out)])
    if not out.exists() or out.stat().st_size == 0:
        raise ProjectError(f"could not extract the last frame from {Path(clip).name}")
    return out


def cut_frame(clip, trim: float, out: Path) -> Path:
    """The last frame shown before a cut at `trim` seconds: the frame just before the trim point."""
    return frame_at(clip, out, max(trim - 1 / FPS, 0))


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
    """A 24 fps H.264 of `images` in order, each held `hold` frames (2 for drawings on twos), cut to `frames`."""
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
                 "-r", str(FPS), *count, *_H264, *_STABLE, str(out)])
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
