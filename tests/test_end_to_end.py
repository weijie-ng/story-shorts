"""The whole pipeline through the Python functions, with fakes: no network, no key, no spend."""
import json
import shutil

import pytest
from fakes import FakeVideo
from PIL import Image

from story_shorts.check_clip import check_clip
from story_shorts.cut import build_cut
from story_shorts.init import init_project
from story_shorts.media import clip_frames
from story_shorts.prompts import build_prompts
from story_shorts.shot import run_shot
from story_shorts.shotfile import kept_take, takes
from story_shorts.status import parse_production

pytestmark = pytest.mark.ffmpeg


def _shot(sid, **kw):
    base = {"id": sid, "dur": "6s", "route": "frames", "mode": "ING", "camera": "Slow push in.", "lighting": "Soft.",
            "location": "A glade.", "action": "Hero walks.", "sound": "Wind."}
    return {**base, **kw}


def _png(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (90, 160), (200, 100, 50)).save(path)


def test_whole_pipeline_with_fakes(tmp_path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg and ffprobe are not on PATH")
    root = tmp_path / "my-short"

    # 1. init with the example
    init_project(root, title="My Short", with_example=True)
    assert (root / "story-shorts.toml").exists() and (root / "02_references" / "refs.json").exists()

    # the example has no shot list; write one with a plain shot and a chained one
    (root / "05_prompts").mkdir(exist_ok=True)
    spec = {"defaults": {"style": "STY", "voice": "No dialogue.", "text": "none"},
            "shots": [_shot("S01", attach=["hero"]),
                      _shot("S02", mode="F2V", chain=True, frames=["-", "S02_end"])]}
    (root / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    _png(root / "02_references" / "hero.png")
    _png(root / "04_frames" / "S02_end.png")

    # 2. prompts
    assert build_prompts(root)
    assert (root / "05_prompts" / "S01.md").exists() and (root / "05_prompts" / "S02.md").exists()

    # 3. shot S01, keep T01 with a trim
    video = FakeVideo()
    assert run_shot(root, "S01", video=video, check=False) == ["T01"]
    f = root / "05_prompts" / "S01.md"
    text = f.read_text(encoding="utf-8")
    row = next(ln for ln in text.splitlines() if ln.startswith("| T01 |"))
    f.write_text(text.replace(row, "| T01 | 360p | ✓ | trim 1.50s |"), encoding="utf-8")
    clip, take = kept_take(root, "S01")
    assert clip is not None and take.trim == 1.5

    # 4. the chained shot starts from the cut frame of S01
    assert run_shot(root, "S02", video=video, check=False) == ["T01"]
    assert video.calls[1]["images"][0].name == "S02_start_from_S01_T01_at1.5s.png"
    f2 = root / "05_prompts" / "S02.md"
    text2 = f2.read_text(encoding="utf-8")
    row2 = next(ln for ln in text2.splitlines() if ln.startswith("| T01 |"))
    f2.write_text(text2.replace(row2, "| T01 | 360p | ✓ |  |"), encoding="utf-8")
    assert [t.kept for t in takes(root, "S02")] == [True]

    # 5. local-only clip check
    reports = check_clip(root, "S01", local_only=True)
    assert reports and all(p.exists() for p in reports)

    # 6. cut
    out = build_cut(root, root / "07_edit" / "e2e.mp4")
    assert out.exists() and out.with_suffix(".edl.json").exists()
    edl = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in edl["shots"]] == ["S01", "S02"]
    assert clip_frames(out) == edl["frames"] == 36 + 48

    # the stage table is still readable
    prod = parse_production((root / "production.md").read_text(encoding="utf-8"))
    assert len(prod.rows) == 14
