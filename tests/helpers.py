"""Test helpers importable as `from helpers import make_clip`."""
import json
import subprocess
from pathlib import Path


def make_clip(path, seconds=2.0, size=(180, 320), freeze_tail=0.0, audio=True, audio_expr=None, fps=24) -> Path:
    """A small synthetic mp4: testsrc2 at `fps` (24), optional 440 Hz sine (or an aevalsrc expression of t), optional frozen last frame."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate={fps}:duration={seconds}"]
    if audio:
        src = (f"aevalsrc='{audio_expr}':s=48000:d={seconds + freeze_tail}" if audio_expr
               else f"sine=frequency=440:duration={seconds + freeze_tail}")
        cmd += ["-f", "lavfi", "-i", src]
    if freeze_tail:
        cmd += ["-vf", f"tpad=stop_mode=clone:stop_duration={freeze_tail}"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-c:a", "aac", "-ar", "48000"]
    cmd += [str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-500:])
    return path


def make_color_clip(path, colors, seconds=1.0, size=(180, 320)) -> Path:
    """A small synthetic mp4 made of flat colours (ffmpeg colour names), one after the other for equal parts of
    `seconds`, with a sine track. One colour name makes a clip of one colour."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    colors = [colors] if isinstance(colors, str) else list(colors)
    w, h = size
    part = seconds / len(colors)
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for c in colors:
        cmd += ["-f", "lavfi", "-i", f"color=c={c}:size={w}x{h}:rate=24:duration={part}"]
    cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    n = len(colors)
    graph = "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]"
    cmd += ["-filter_complex", graph, "-map", "[v]", "-map", f"{n}:a", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-500:])
    return path


def _encode(cmd, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(path)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-500:])
    return path


def make_dissolve_clip(path, seconds=3.0, fade_at=1.0, fade_s=0.5, size=(180, 320)) -> Path:
    """A synthetic mp4 of two different pictures (colour bars, then a test pattern) that cross-fade over `fade_s`
    seconds starting at `fade_at`: no single big frame step, a double exposure in the middle."""
    w, h = size
    a, b = fade_at + fade_s, seconds - fade_at
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"smptebars=size={w}x{h}:rate=24:duration={a}",
           "-f", "lavfi", "-i", f"testsrc=size={w}x{h}:rate=24:duration={b}",
           "-filter_complex", f"[0][1]xfade=transition=fade:duration={fade_s}:offset={fade_at}"]
    return _encode(cmd, path)


def make_pan_clip(path, seconds=3.0, size=(180, 320), fade=False) -> Path:
    """A synthetic mp4 of one picture: a slow pan across a wide test pattern, or (`fade`) the same still picture
    losing contrast and brightness over the clip. Neither is a dissolve."""
    w, h = size
    if fade:
        vf = f"testsrc=size={w}x{h}:rate=24:duration={seconds},eq=contrast='1-0.8*t/{seconds}':brightness='-0.3*t/{seconds}':eval=frame"
    else:
        vf = f"testsrc=size={w * 3}x{h}:rate=24:duration={seconds},crop={w}:{h}:'t*{w * 0.6 / seconds * 2}':0"
    return _encode(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", vf], path)


# A film's shot list (05_prompts/shots.json) and its references, for the `story-shorts prompts` tests.
def _shots(root, shots, **extra):
    spec = {
        "defaults": {"style": "STY", "voice": "No dialogue.", "text": "none"},
        "shots": shots,
        **extra,
    }
    (root / "05_prompts").mkdir(parents=True, exist_ok=True)
    path = root / "05_prompts" / "shots.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def _shot(sid, **kw):
    """A Frames-route row; _clay_shot is a row on the default (Blender) route."""
    base = {"id": sid, "dur": "5s", "route": "frames", "mode": "ING", "camera": "Slow push in.", "lighting": "Soft.",
            "location": "A {PLACE}.", "action": "Hero walks.", "sound": "Wind."}
    return {**base, **kw}


def _clay_shot(sid, **kw):
    return {k: v for k, v in _shot(sid, **kw).items() if k not in ("route", "mode") or k in kw}


def _png(path, color=(200, 100, 50)):
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (90, 160), color).save(path)


def build_film(root, shots=None, extra_frames=("S02_start", "S02_end", "S03_end")):
    """A film with a written shot list (by default three Frames-route shots), its frames and its built prompts."""
    from story_shorts.prompts import build_prompts

    def row(sid, **kw):
        return _shot(sid, dur="6s", location="A glade.", **kw)

    _shots(root, shots or [
        row("S01", attach=["hero"]),
        row("S02", mode="F2V", frames=["S02_start", "S02_end"]),
        row("S03", mode="F2V", chain=True, frames=["-", "S03_end"]),
    ])
    _png(root / "02_references" / "hero.png")
    for name in extra_frames:
        _png(root / "04_frames" / f"{name}.png")
    build_prompts(root)
    return root


def _refs(root):
    (root / "02_references").mkdir(exist_ok=True)
    (root / "02_references" / "refs.json").write_text(
        json.dumps({"variables": {"PLACE": "mossy glade"}}), encoding="utf-8")


def _prop(root, folder, heading, text):
    d = root / "02_references/props" / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "prop.md").write_text(f"# Prop: {heading}\n\n## Locked description\n> {text}\n", encoding="utf-8")
