"""`story-shorts export`: the rough cut to the finished film in 08_exports/.

Captions burned in (phrases of at most five words timed over each narration line), an optional music bed at
MUSIC_DB ducked under the narration, and the 2.39 letterbox when story-shorts.toml asks for it."""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from story_shorts import folders
from story_shorts.captions import phrases, render_caption, timed
from story_shorts.cut import _tail, duck_envelope, read_audio
from story_shorts.media import FPS, SR, clip_duration, clip_size, require_ffmpeg
from story_shorts.project import ProjectError, find_root, load_config

MUSIC_DB = -18.0
EXPORT_DIR = folders.EXPORTS
LETTERBOX_RATIO = 2.39


def latest_cut(root: Path) -> Path | None:
    """The highest-numbered 07_edit/roughcut_vN.mp4, or None."""
    found = []
    for p in (Path(root) / folders.EDIT).glob("roughcut_v*.mp4"):
        m = re.fullmatch(r"roughcut_v(\d+)\.mp4", p.name)
        if m:
            found.append((int(m.group(1)), p))
    return max(found)[1] if found else None


def _next_export(root: Path, slug: str) -> Path:
    n = 1
    while (Path(root) / EXPORT_DIR / f"{slug}_v{n}.mp4").exists():
        n += 1
    return Path(root) / EXPORT_DIR / f"{slug}_v{n}.mp4"


def band_height(width: int) -> int:
    """Height of the 2.39 picture band: round(width / 2.39), made even."""
    b = round(width / LETTERBOX_RATIO)
    return b + (b % 2)


def _narration_spans(cut: Path) -> list[dict]:
    edl = cut.with_suffix(".edl.json")
    if not edl.is_file():
        return []
    return json.loads(edl.read_text(encoding="utf-8")).get("narration") or []


def caption_cues(root: Path, cut: Path) -> list[tuple[float, float, str]]:
    """(start_s, end_s, phrase) for every narration line of the cut, from its EDL and 01_story/narration.json."""
    from story_shorts.narrate import NARRATION_FILE, _load_narration
    placed = _narration_spans(cut)
    if not placed or not (Path(root) / NARRATION_FILE).is_file():
        return []
    texts = {x["id"]: x["text"] for x in _load_narration(root)["lines"]}
    cues = []
    for p in placed:
        if p["id"] in texts:
            cues += timed(phrases(texts[p["id"]]), p["at_s"], p["dur_s"])
    return cues


def _duck_envelope(n: int, spans):
    """The music's gain per sample: ducked under each (at_s, dur_s) narration span."""
    return duck_envelope(n, [(at, at + dur) for at, dur in spans])


def mix_music(cut: Path, music: Path, spans, out_raw: Path) -> None:
    """The cut's own sound plus the music (looped or cut to length, faded out over the last second) at MUSIC_DB,
    ducked by DUCK_DB under each narration span; written as raw stereo f32 at SR."""
    import numpy as np
    base = read_audio(cut)
    n = max(len(base), round(clip_duration(cut) * SR))
    mix = np.zeros((n, 2), np.float32)
    mix[:len(base)] = base[:n]
    bed = read_audio(music)
    if not len(bed):
        raise ProjectError(f"{music} has no audio")
    bed = np.tile(bed, (-(-n // len(bed)), 1))[:n]
    fade = min(n, SR)
    bed[n - fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
    mix += bed * np.float32(10 ** (MUSIC_DB / 20)) * _duck_envelope(n, spans)[:, None]
    peak = float(np.abs(mix).max())
    if peak > 10 ** (-1 / 20):
        mix *= np.float32(10 ** (-1 / 20) / peak)
    out_raw.write_bytes(mix.astype(np.float32).tobytes())


def run_export(root, *, cut: Path | None = None, music: Path | None = None, captions: bool = True) -> Path:
    """Write 08_exports/<slug>_vN.mp4 from the latest rough cut (or `cut`); returns its path."""
    require_ffmpeg()
    root = Path(root)
    cfg = load_config(root)
    explicit = cut is not None
    cut = Path(cut) if explicit else latest_cut(root)
    if cut is None:
        raise ProjectError("no rough cut to export: run `story-shorts cut` first")
    if not cut.is_file():
        raise ProjectError(f"{cut} does not exist")
    if music is not None and not Path(music).is_file():
        raise ProjectError(f"music file {music} does not exist")
    w, h = clip_size(cut)
    cues = caption_cues(root, cut) if captions else []
    spans = [(p["at_s"], p["dur_s"]) for p in _narration_spans(cut)]
    out = _next_export(root, cfg.slug)
    out.parent.mkdir(parents=True, exist_ok=True)
    letter = cfg.letterbox == "2.39" and cfg.aspect == "16:9"
    tmp = Path(tempfile.mkdtemp(prefix="export_", dir=out.parent))
    try:
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(cut)]
        for i, (_, _, text) in enumerate(cues):
            png = tmp / f"cap{i:04d}.png"
            render_caption(text, w, h, cfg.aspect, cfg.letterbox).save(png)
            cmd += ["-i", str(png)]
        steps, last = [], "[0:v]"
        for i, (a, b, _) in enumerate(cues):
            steps.append(f"{last}[{i + 1}:v]overlay=0:0:enable='between(t,{a:.3f},{b:.3f})'[v{i}]")
            last = f"[v{i}]"
        if letter:
            bar = (h - band_height(w)) // 2
            steps.append(f"{last}drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,"
                         f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill[vout]")
            last = "[vout]"
        audio = ["-map", "0:a?", "-c:a", "copy"]
        if music is not None:
            raw = tmp / "sound.f32"
            mix_music(cut, Path(music), spans, raw)
            cmd += ["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(raw)]
            audio = ["-map", f"{len(cues) + 1}:a", "-c:a", "aac", "-b:a", "192k"]
        if steps:
            cmd += ["-filter_complex", ";".join(steps), "-map", last,
                    "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"]
        else:
            cmd += ["-map", "0:v", "-c:v", "copy"]
        part = tmp / out.name  # written whole, then moved: a failure never leaves half a film at `out`
        cmd += [*audio, "-shortest", str(part)]
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
        if r.returncode != 0:
            raise ProjectError(f"ffmpeg failed: {_tail(r.stderr)}")
        os.replace(part, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def register(sub) -> None:
    p = sub.add_parser("export", help="Finish the film: captions, optional music bed and the 2.39 letterbox.")
    p.add_argument("--cut", help=f"the cut to export (default: the latest {folders.EDIT}/roughcut_vN.mp4)")
    p.add_argument("--music", help=f"a music file, looped to the film's length at {MUSIC_DB:g} dB, "
                                   "ducked under the narration")
    p.add_argument("--no-captions", action="store_true", help="leave the captions out")


def _print_known_flaws(root, cut) -> None:
    """After the export: the kept rejects in the cut, from its edit list. No edit list, nothing printed."""
    from story_shorts.known_flaws import format_known_flaws, known_flaws

    cut = cut or latest_cut(root)
    try:
        rows = json.loads(cut.with_suffix(".edl.json").read_text(encoding="utf-8")).get("shots")
    except (AttributeError, OSError, ValueError):
        return
    for line in format_known_flaws(known_flaws(root, rows if isinstance(rows, list) else [])):
        print(line)


def run(args) -> int:
    root = find_root()
    out = run_export(root, cut=Path(args.cut) if args.cut else None,
                     music=Path(args.music) if args.music else None, captions=not args.no_captions)
    try:
        shown = out.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        shown = str(out)
    print(f"saved {shown}")
    _print_known_flaws(root, Path(args.cut) if args.cut else None)
    return 0
