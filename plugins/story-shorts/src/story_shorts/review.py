"""Shared review helpers: flags, JPEG stills, the Gemini reviewer and the report writer.

Used by `check-clip` and by the later review commands (the report writer is generic)."""
import json
import math
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from story_shorts import media, spend, versions
from story_shorts.project import ProjectError

SEVERITIES = ("high", "medium", "low")


@dataclass
class Flag:
    category: str
    severity: str  # "high", "medium" or "low"
    text: str
    at: "float | None" = None
    fix: "str | None" = None  # the fix the kind suggests (flaw_fixes); written into reports of takes and groups only
    until: "float | None" = None  # the end of a flaw that lasts from `at`; in a report only when set
    between: "str | None" = None  # "S01/S02": the two shots of a cut the flaw lies between; in a report only when set
    who: "str | None" = None  # the character a lens_look is about; in a report only when known


class Reviewer(Protocol):
    def review(self, images: list, prompt: str, schema: dict, video_fps: "float | None" = None) -> dict:
        """Studies the JPEG `images` (in order) against `prompt` and returns the JSON answer as a dict. `video_fps`
        is only given by `check-cuts --blind`, whose `images` hold one video."""
        ...


class ReviewFailed(Exception):
    """A review that did not give a usable answer. `billed` is True when the call was made and charged."""

    def __init__(self, message: str, billed: bool = False):
        super().__init__(message)
        self.billed = billed


def _mime(data: bytes) -> str:
    """JPEG stills are the usual input; `check-cuts --listen` also sends its soundtrack (an mp3) and
    `check-cuts --blind` a small mp4 (it has `ftyp` at bytes 4 to 8; an mp3 never does)."""
    if data[4:8] == b"ftyp":
        return "video/mp4"
    return "image/jpeg" if data[:2] == b"\xff\xd8" else "audio/mp3"


class GeminiReviewer:
    def __init__(self, api_key: str, model: str, temperature: float = 0.2):
        self.api_key = api_key
        self.model = model
        self.temperature = temperature  # low for judging; the narration draft asks for a high one, to vary
        self.last_usage = None  # {"prompt_tokens", "reply_tokens", "total_tokens"} of the latest call, None if unknown

    def review(self, images: list, prompt: str, schema: dict, *, video_fps: "float | None" = None) -> dict:
        """With `video_fps`, each video/mp4 part is read at that many frames a second (the model's default is 1)."""
        from google import genai
        from google.genai import types

        self.last_usage = None
        parts = []
        for data in images:
            mime = _mime(data)
            if mime == "video/mp4" and video_fps is not None:
                parts.append(types.Part(inline_data=types.Blob(data=data, mime_type=mime),
                                        video_metadata=types.VideoMetadata(fps=video_fps)))
            else:
                parts.append(types.Part.from_bytes(data=data, mime_type=mime))
        parts.append(types.Part.from_text(text=prompt))
        client = genai.Client(api_key=self.api_key)
        resp = client.models.generate_content(
            model=self.model, contents=[types.Content(role="user", parts=parts)],
            config=types.GenerateContentConfig(response_mime_type="application/json",
                                               response_json_schema=schema, temperature=self.temperature))
        usage = getattr(resp, "usage_metadata", None)
        if usage is not None:
            self.last_usage = {"prompt_tokens": getattr(usage, "prompt_token_count", None),
                               "reply_tokens": getattr(usage, "candidates_token_count", None),
                               "total_tokens": getattr(usage, "total_token_count", None)}
        try:
            out = json.loads(resp.text)
        except (TypeError, ValueError) as e:
            raise ReviewFailed(f"reply was not JSON ({e})", billed=True) from None
        if not isinstance(out, dict):
            raise ReviewFailed("reply was not a JSON object", billed=True)
        return out


def imread(path):
    """A BGR image, or None when the file is missing or not an image. Unlike cv2.imread, it works on any
    path, including non-ASCII ones on Windows."""
    import cv2
    import numpy as np

    try:
        data = np.fromfile(str(path), np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def imwrite(path, img, params=()) -> None:
    """Write `img` in the format of the path's extension. Unlike cv2.imwrite, it works on any path,
    including non-ASCII ones on Windows, and a failure raises instead of passing silently."""
    import cv2

    ok, data = cv2.imencode(Path(path).suffix, img, list(params))
    if not ok:
        raise ProjectError(f"could not encode {Path(path).name}")
    data.tofile(str(path))


def jpeg(path, size: int = 768) -> bytes:
    import io

    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((size, size))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def video_seconds(clip) -> float:
    """The length of the clip's video stream, in seconds; the container's length when the stream gives none. A clip
    whose audio runs past its video has a container longer than anything there is to see."""
    media.require_ffmpeg()
    for args in (["-select_streams", "v:0", "-show_entries", "stream=duration"], ["-show_entries", "format=duration"]):
        r = subprocess.run(["ffprobe", "-v", "error", *args, "-of", "csv=p=0", str(clip)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
        try:
            return float(r.stdout.strip().splitlines()[0])
        except (ValueError, IndexError):
            continue
    raise ProjectError(f"could not read the length of {Path(clip).name}")


def stills(clip, step: float = 0.5) -> list:
    """(time, JPEG bytes) every `step` seconds, plus the very last frame (of the video, not of a longer audio)."""
    dur = video_seconds(clip)
    times = [round(i * step, 2) for i in range(int(dur / step) + 1) if i * step < dur - 0.05]
    times.append(round(max(dur - 0.05, 0), 2))
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for t in times:
            f = media.frame_at(clip, Path(tmp) / "f.png", t)
            out.append((t, jpeg(f, 640)))
    return out


def _same_picture(a: float, b: float, fps: float) -> bool:
    """Whether the times `a` and `b` (s) show one frame of a clip at `fps`: `media.frame_at` seeks with `-ss` before
    `-i`, which returns the first frame at or after the time, so the frame of time t is number ceil(t * fps). Two
    times a hundredth of a second apart can still be two frames, so there is no nearness rule beyond this."""
    return math.ceil(a * fps - 1e-6) == math.ceil(b * fps - 1e-6)


def dense_times(times, duration: float, *, count: int = 5, gap_frames: int = 2, fps: int = media.FPS,
                limit: int = 12, exclude=()) -> tuple:
    """(times, cut): `count` closely spaced moments (`gap_frames` apart) centred on each of `times`, clamped into the
    clip, without repeats or any moment that falls on the same frame as one of `exclude` (the plain grid's own
    stills), in time order: two such times give one picture.
    At most `limit` are kept, the centres of every time first so that no time loses all its close-ups; `cut`
    is how many were left out."""
    last = max(duration - 0.05, 0.0)
    half = count // 2
    ranks = [0] + [k for n in range(1, half + 1) for k in (-n, n)]
    chosen, seen = [], set()
    for k in ranks:
        for t in times:
            at = round(min(max(t + k * gap_frames / fps, 0.0), last), 2)
            if at in seen or any(_same_picture(at, e, fps) for e in exclude):
                continue
            seen.add(at)
            chosen.append(at)
    return sorted(chosen[:limit]), max(len(chosen) - limit, 0)


def stills_at(clip, times) -> list:
    """(time, JPEG bytes) at each of `times`: the close-ups around a flagged moment (`stills` is the plain grid)."""
    media.require_ffmpeg()
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for t in times:
            out.append((t, jpeg(media.frame_at(clip, Path(tmp) / "f.png", t), 640)))
    return out


def needs_review(report: Path, local_only: bool) -> bool:
    """Whether `--all` should (re)check the item whose JSON report is `report`: it has no report, or (when a review
    is wanted) its report has no review, or its review failed before the call was billed (a network error or a
    429), so trying again costs nothing twice. A review that failed after it was billed is not re-billed."""
    if not report.exists():
        return True
    if local_only:
        return False
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except ValueError:
        return True
    review = data.get("review") if isinstance(data, dict) else None
    if not isinstance(review, dict):
        return True
    return review.get("verdict") == "error" and review.get("billed") is False


def print_dry_run(command: str, items: list, calls: int, price: float, notes=(), root=None, cfg=None) -> None:
    """A check command's dry run: what a real run would review, then the estimate (and any `notes` about what could
    cost more); with `root` and `cfg`, a line about the budget cap. Nothing is sent."""
    for item in items:
        print(f"check  {item}")
    if calls:
        print(spend.format_estimate([(f"{command}: {calls} review call(s)", calls * price)], root, cfg))
        for n in notes:
            print(n)
    else:
        print("nothing paid is sent: local measurements only")
    print("dry run: nothing sent")


PAID_RESULTS = ("review", "listen", "blind")  # report keys that hold what a paid review call returned


def _keep_paid(folder: Path, item: str, data: dict) -> None:
    """A report written again must not destroy a paid review the old one holds: the old .json and .md move to
    _old/ in the same folder, unless the new report carries the same paid results (a free re-measure does)."""
    path = folder / f"{item}.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(old, dict) or all(old.get(k) in (None, data.get(k)) for k in PAID_RESULTS):
        return
    for f in (path, path.with_suffix(".md")):
        if f.is_file():
            versions.move_aside(f)


def kept_issue_flags(old) -> list:
    """The flags of the paid review a stored report holds (its review's issues), for a free re-measure that keeps
    that review: the new report's own flags are only the free measures, so the take's suggested fix must also see
    these. A flag the report lowered (a withdrawn issue) keeps its stored severity. [] for a report with no review."""
    review = old.get("review") if isinstance(old, dict) else None
    issues = review.get("issues") if isinstance(review, dict) and isinstance(review.get("issues"), list) else []
    stored = [f for f in (old.get("flags") if isinstance(old.get("flags"), list) else []) if isinstance(f, dict)]
    from story_shorts.clip_review import issue_flag  # lazily: clip_review imports this module

    out = []
    for i in issues:
        if not isinstance(i, dict):
            continue
        flag = issue_flag(i)
        same = next((f for f in stored if f.get("category") == flag.category and f.get("at") == flag.at
                     and str(f.get("text", "")).endswith(flag.text)), None)  # (a withdrawn one ends with its text)
        if same and same.get("severity") in SEVERITIES:
            flag.severity = same["severity"]
        out.append(flag)
    return out


def write_report(root, kind: str, item: str, flags: list, extra: dict, kept_flags=()) -> Path:
    """Write qc/<kind>/<item>.json and .md; returns the .md path.

    `extra` is merged into the JSON; its "notes" (list of str) and "summary" (str) also show in the .md.
    A report of a take or a group (`kind` in flaw_fixes.TAKE_REPORT_KINDS) also gives each flag its suggested `fix` and
    the take's `suggested_fix`; other reports are unchanged. `kept_flags` are the flags of a paid review the report
    carries over from an earlier run (kept_issue_flags): they count towards `suggested_fix` but are not written as flags."""
    from story_shorts import flaw_fixes

    suggested = None
    if kind in flaw_fixes.TAKE_REPORT_KINDS:
        video_s = flaw_fixes.video_s(extra)
        route = flaw_fixes.route_of(root, item.split("_")[0])
        for f in flags:
            if f.fix is None:
                f.fix = flaw_fixes.suggest_fix(f, video_s, route)
        suggested = flaw_fixes.suggest_for_flags([*flags, *kept_flags], video_s, route)
    folder = Path(root) / "qc" / kind
    folder.mkdir(parents=True, exist_ok=True)
    stored = [{k: v for k, v in asdict(f).items() if k not in ("until", "between", "who") or v is not None} for f in flags]
    data = {"item": item, **extra, "flags": stored}
    if kind in flaw_fixes.TAKE_REPORT_KINDS:
        data["suggested_fix"] = suggested
    _keep_paid(folder, item, data)
    (folder / f"{item}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [f"# {item}", ""]
    if extra.get("summary"):
        lines += [str(extra["summary"]), ""]
    for note in extra.get("notes", []):
        lines.append(f"- {note}")
    if extra.get("notes"):
        lines.append("")
    if not flags:
        lines.append("No flags.")
    for f in sorted(flags, key=lambda x: SEVERITIES.index(x.severity) if x.severity in SEVERITIES else 3):
        lasts = f.until not in (None, f.at)
        when = "" if f.at is None else f" from {f.at:g}s to {f.until:g}s" if lasts else f" at {f.at:g}s"
        fix = f" (suggested fix: {f.fix})" if f.fix else ""
        lines.append(f"- **{f.severity.upper()}** [{f.category}]{when}: {f.text}{fix}")
    if suggested:
        lines += ["", f"Suggested fix for the take: {suggested} (a starting point; the user decides)."]
    md = folder / f"{item}.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md
