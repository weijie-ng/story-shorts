import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from helpers import make_clip

from story_shorts.cli import main
from story_shorts.export import run_export
from story_shorts.media import clip_frames, clip_size
from story_shorts.project import ProjectError

pytestmark = pytest.mark.ffmpeg


def _film(root, aspect, letterbox=False):
    cfg = root / "story-shorts.toml"
    text = cfg.read_text(encoding="utf-8").replace('aspect = "9:16"', f'aspect = "{aspect}"')
    if letterbox:
        text = text.replace('backend = "api"', 'backend = "api"\nletterbox = "2.39"')
    cfg.write_text(text, encoding="utf-8")


def _frame(path, t=1.0):
    w, h = clip_size(path)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def _cut(root, size, n=1, narration=False):
    out = root / "07_edit" / f"roughcut_v{n}.mp4"
    make_clip(out, seconds=3.0, size=size)
    if narration:
        (root / "01_story").mkdir(exist_ok=True)
        (root / "01_story" / "narration.json").write_text(json.dumps(
            {"voice": "", "lines": [{"id": "N01", "shot": "S01", "text": "A small rabbit found a scarf."}]}),
            encoding="utf-8")
        out.with_suffix(".edl.json").write_text(json.dumps(
            {"narration": [{"id": "N01", "at_s": 0.5, "dur_s": 2.0}], "shots": []}), encoding="utf-8")
    return out


def test_export_letterbox_bars(film):
    _film(film, "16:9", letterbox=True)
    _cut(film, (1280, 720), narration=True)
    out = run_export(film)
    assert out == film / "08_exports" / "test-film_v1.mp4"
    assert clip_size(out) == (1280, 720)
    f = _frame(out).astype(int)
    assert f[:92].max() <= 20 and f[-92:].max() <= 20
    assert f[92:-92].max() > 100
    assert f[92:96].max() > 20 or f[96:100].max() > 20  # the band starts at row 92


def test_export_no_letterbox_in_9_16(film):
    _cut(film, (360, 640))
    out = run_export(film, captions=False)
    f = _frame(out).astype(int)
    assert clip_size(out) == (360, 640)
    assert f[:20].max() > 100 and f[-20:].max() > 100
    assert clip_frames(out) == clip_frames(film / "07_edit" / "roughcut_v1.mp4")


def test_export_versions_increment(film):
    _cut(film, (360, 640))
    assert run_export(film, captions=False).name == "test-film_v1.mp4"
    assert run_export(film, captions=False).name == "test-film_v2.mp4"


def test_export_music_and_captions_cli(film, monkeypatch, capsys):
    _cut(film, (360, 640), narration=True)
    music = film / "bed.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=1",
                    str(music)], check=True)
    monkeypatch.chdir(film)
    assert main(["export", "--music", str(music)]) == 0
    out = film / "08_exports" / "test-film_v1.mp4"
    assert out.is_file()
    assert "test-film_v1.mp4" in capsys.readouterr().out
    # looped to the cut's length: audio present for the whole film
    d = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=duration",
                              "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.strip())
    assert d > 2.8
    from test_cut import _tone_db

    cut = film / "07_edit" / "roughcut_v1.mp4"
    # the 220 Hz bed is in the export's sound (before the line at 0.5 s and its ramp), and not in the cut's
    assert _tone_db(out, 220, 0.05, 0.3) > _tone_db(cut, 220, 0.05, 0.3) + 20
    assert _tone_db(out, 220, 2.8, 2.95) > _tone_db(cut, 220, 2.8, 2.95) + 20  # still there at the end: looped
    # a caption is burned in over the line (0.5-2.5 s): the picture differs from the cut's
    assert (np.abs(_frame(out) - _frame(cut).astype(int)) > 60).sum() > 200


def test_export_missing_cut_errors(film):
    with pytest.raises(ProjectError):
        run_export(film)


def test_music_duck_clamps_spans_past_the_end():
    from story_shorts.export import _duck_envelope

    n = 2 * 48000
    assert (_duck_envelope(n, [(2.5, 1.0)]) == 1).all()
    assert len(_duck_envelope(n, [(1.95, 1.0)])) == n


def test_failed_export_leaves_no_partial_file(film, monkeypatch):
    """ffmpeg writes to a temporary name; a failure part way leaves nothing at the export's name."""
    from story_shorts import export

    cut = make_clip(film / "07_edit" / "roughcut_v1.mp4")
    real = subprocess.run

    def broken(cmd, **kw):
        if "08_exports" not in str(cmd[-1]):  # the probes of the cut run as usual
            return real(cmd, **kw)
        Path(cmd[-1]).write_bytes(b"half a film")
        return subprocess.CompletedProcess(cmd, 1, b"", b"disk full")

    monkeypatch.setattr(export.subprocess, "run", broken)
    with pytest.raises(ProjectError, match="disk full"):
        export.run_export(film, cut=cut)
    assert list((film / "08_exports").glob("*")) == []


def test_export_prints_known_flaws(film, monkeypatch, capsys):
    _cut(film, (360, 640))
    cut = film / "07_edit" / "roughcut_v1.mp4"
    cut.with_suffix(".edl.json").write_text(json.dumps(
        {"narration": [], "shots": [{"id": "S01", "start": 1.5, "clip": "06_generations/S01_T01_360p.mp4"}]}),
        encoding="utf-8")
    report = film / "qc" / "clips" / "S01_T01.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"adjusted_verdict": "reject", "review": {"score": 4, "summary": "the cat jumps"}}),
                      encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["export", "--no-captions"]) == 0
    out = capsys.readouterr().out
    assert out.index("saved") < out.index("Known flaws")
    assert "S01 T01 reject 4/10 at 1.50s: the cat jumps" in out
    assert (film / "08_exports" / "test-film_v1.mp4").is_file()
    cut.with_suffix(".edl.json").unlink()
    assert main(["export", "--no-captions"]) == 0
    assert "Known flaws" not in capsys.readouterr().out


def test_captions_are_burned_without_changing_the_films_colour(film):
    from story_shorts import media

    out = _cut(film, (360, 640), narration=True)
    part = out.with_name("src.mp4")
    out.rename(part)  # a smooth mid-grey-to-colour film tagged as a cut is
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(part), "-vf",
                    "setparams=colorspace=bt709:color_primaries=bt709:color_trc=iec61966-2-1:range=tv", "-c:v",
                    "libx264", "-crf", "12", "-c:a", "copy", str(out)], check=True)
    done = run_export(film)
    top = np.zeros((640, 360), np.uint8)
    top[:320] = 1  # captions sit in the lower part
    assert media.mean_luma(done, mask=top) == pytest.approx(media.mean_luma(out, mask=top), abs=0.3)
    assert media.colour_tags(done) == media.colour_tags(out)
    assert media.mean_luma(done, frames=[24]) != pytest.approx(media.mean_luma(out, frames=[24]), abs=0.3)
