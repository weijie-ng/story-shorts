"""Test helpers for grouped takes: a clip made of flat-colour segments (a clip with hard cuts), a fake video backend
that writes one, and a film with a group of three shots."""
import json
import subprocess
from pathlib import Path

from fakes import FakeVideo


def make_cut_clip(path, segments, size=(180, 320), fps=24, audio=True) -> Path:
    """A small mp4 of flat colours one after the other. `segments`: [(seconds, "color name"), ...], so the clip cuts
    hard where one colour gives way to the next. With `audio`, a sine track runs under it all."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    total = sum(s for s, _ in segments)
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for seconds, color in segments:
        cmd += ["-f", "lavfi", "-i", f"color=c={color}:size={w}x{h}:rate={fps}:duration={seconds}"]
    n = len(segments)
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={total}"]
    graph = "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]"
    cmd += ["-filter_complex", graph, "-map", "[v]"] + (["-map", f"{n}:a", "-c:a", "aac", "-ar", "48000"] if audio else ["-an"])
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-500:])
    return path


class CutVideo(FakeVideo):
    """A FakeVideo whose clips have hard cuts: `segments` as for make_cut_clip. It costs 0.1 per second asked for."""

    def __init__(self, segments, **kw):
        super().__init__(**kw)
        self.segments = segments

    def _write(self, out):
        make_cut_clip(out, self.segments, self.size)
        self.last_file = out

    def generate(self, prompt, images, roles, res, duration, out, audio=True):
        self.calls.append({"prompt": prompt, "images": list(images), "roles": roles, "res": res,
                           "duration": duration, "out": out, "audio": audio})
        self.last_id = None
        self.last_shape = "generate, frames or references"
        if self.fail:
            print("fake failure")
            return None
        self.last_id = f"fake-{len(self.calls)}"
        self._write(out)
        return round(0.1 * duration, 4)

    def recover(self, interaction_id, out):
        self.calls.append({"recover": interaction_id, "out": out})
        if self.fail:
            print("fake failure")
            return False
        self._write(out)
        return True


def build_group_film(root, *, model="alibaba/happywan", durs=(7, 5, 5), mode="ING", scene="attic") -> Path:
    """A HappyWan film with a group G01 of three Frames shots S01 to S03 (`durs` seconds), references on disk and the
    prompts built. S02 and S03 carry "chain": true, so a lone retake starts from the piece before it. `mode` "ING" is a
    reference group; "F2V" is a frame group that starts from S01's start frame."""
    from story_shorts.prompts import build_prompts
    from test_shot import _png, happywan_film

    happywan_film(root, model)
    names = ("S01", "S02", "S03")
    shots = []
    for i, (sid, d) in enumerate(zip(names, durs)):
        shot = {"id": sid, "dur": f"{d}s", "route": "frames", "scene": scene, "group": "G01",
                "camera": f"Camera move {i + 1}.", "lighting": "Soft.", "location": "A room.",
                "action": f"Hero does thing {i + 1}.", "sound": "Wind."}
        if i == 0:
            shot.update(mode=mode, attach=["hero"])
            if mode == "F2V":
                shot["frames"] = ["S01_start"]
        else:
            shot.update(chain=True, attach=["hero"])
        shots.append(shot)
    spec = {"defaults": {"style": "STY", "voice": "No dialogue.", "text": "none"}, "shots": shots,
            "groups": {"G01": {"map": "Image 1 is Hero: face and costume only."}}}
    (root / "05_prompts").mkdir(parents=True, exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    _png(root / "02_references" / "hero.png")
    _png(root / "04_frames" / "S01_start.png")
    build_prompts(root)
    return root
