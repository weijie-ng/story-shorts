import json
import subprocess

import numpy as np
import pytest
from helpers import make_clip

from story_shorts.cli import main
from story_shorts.init import init_project
from story_shorts.media import clip_frames
from story_shorts.project import ProjectError

pytestmark = pytest.mark.ffmpeg


def _setup(root, shots, **clip_kw):
    """shots: list of (id, scene, trim, head). One kept take each, a 2 s (48 frame) clip."""
    spec = {"shots": [{"id": sid, "scene": scene} for sid, scene, _, _ in shots]}
    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    for sid, _scene, trim, head in shots:
        notes = " ".join(x for x in (f"trim {trim}s" if trim else "", f"head {head}s" if head else "") if x)
        (root / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 2s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"
            f"| T01 | 360p | ✓ | {notes} |\n", encoding="utf-8")
        make_clip(root / "06_generations" / f"{sid}_T01_360p.mp4", **clip_kw)


def _probe(path, entry):
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", f"stream={entry}",
                           "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout.strip().strip(",")


def test_total_frames_match_trims(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", 1.0, None), ("S02", "A", 1.5, 0.5), ("S03", "B", None, None)])
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=False)
    assert clip_frames(out) == 24 + 24 + 48


def test_edl_start_frames(film):
    from story_shorts.cut import build_cut, edit_list

    _setup(film, [("S01", "A", 1.0, None), ("S02", "A", 1.5, 0.5), ("S03", "B", None, None)])
    rows = edit_list(film)
    assert [r["frames"] for r in rows] == [24, 24, 48]
    assert [r["start_frame"] for r in rows] == [0, 24, 48]
    assert rows[1]["head"] == 0.5 and rows[1]["first_frame"] == 12
    assert "head" not in rows[0] and rows[0]["clip"] == "06_generations/S01_T01_360p.mp4"
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=False)
    edl = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    assert edl["frames"] == 96 and [r["start_frame"] for r in edl["shots"]] == [0, 24, 48]
    assert edl["shots"][1]["start"] == 1.0 and edl["shots"][1]["dur"] == 1.0


def test_order_follows_shots_json(film):
    from story_shorts.cut import edit_list

    ids = ["S9", "S10", "S10a", "S10b"]
    _setup(film, [(i, "A", 0.5, None) for i in ids], seconds=1.0)
    assert [r["id"] for r in edit_list(film)] == ids
    assert [r["id"] for r in edit_list(film, only=["S10", "S10a"])] == ["S10", "S10a"]


def test_plain_and_smooth_same_length(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", 1.0, None), ("S02", "A", 1.5, 0.5)])
    a = build_cut(film, film / "07_edit" / "plain.mp4", smooth=False)
    b = build_cut(film, film / "07_edit" / "smooth.mp4", smooth=True)
    assert clip_frames(a) == clip_frames(b) == 48
    assert _probe(a, "width,height") == _probe(b, "width,height") == "180,320"  # the keepers' own size
    edl = json.loads(b.with_suffix(".edl.json").read_text(encoding="utf-8"))
    assert edl["smooth"] is True and "gain_db" in edl


def test_reframe_keeps_size(film):
    import numpy as np

    from story_shorts.cut import build_cut, reframe

    frames = np.random.default_rng(0).integers(0, 255, (6, 1280, 720, 3), dtype=np.uint8)
    before = frames.copy()
    out = reframe(frames, {"zoom": 1.08, "anchor_y": 0.2, "ease_in_s": 0.2})
    assert out is frames and out.shape == (6, 1280, 720, 3)  # in place, at the frames' own size
    assert not np.array_equal(out[-1], before[-1]) and np.array_equal(out[0], before[0])

    _setup(film, [("S01", "A", 1.0, None)])
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    spec["shots"][0]["edit"] = {"reframe": {"zoom": 1.1}}
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    cut = build_cut(film, film / "07_edit" / "r.mp4")
    assert _probe(cut, "width,height") == "180,320" and clip_frames(cut) == 24


def test_cut_in_unicode_space_path(tmp_path, capsys, monkeypatch):
    root = tmp_path / "My Films" / "ショート"
    init_project(root, title="Test Film")
    _setup(root, [("S01", "A", 1.0, None), ("S02", "A", None, None)], seconds=1.5)
    monkeypatch.chdir(root)
    assert main(["cut", "--plain"]) == 0
    assert main(["cut"]) == 0
    assert (root / "07_edit" / "roughcut_v1.mp4").exists() and (root / "07_edit" / "roughcut_v2.mp4").exists()
    edl = json.loads((root / "07_edit" / "roughcut_v2.edl.json").read_text(encoding="utf-8"))
    assert edl["frames"] == 24 + 36 and edl["smooth"] is True
    assert clip_frames(root / "07_edit" / "roughcut_v2.mp4") == 60


def test_cli_only_range(film, monkeypatch):
    _setup(film, [(f"S0{i}", "A", 0.5, None) for i in range(1, 5)], seconds=1.0)
    monkeypatch.chdir(film)
    assert main(["cut", "--plain", "--only", "S02-S03", "--out", "07_edit/part.mp4"]) == 0
    edl = json.loads((film / "07_edit" / "part.edl.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in edl["shots"]] == ["S02", "S03"]


def test_shot_without_keeper_errors(film):
    from story_shorts.cut import edit_list

    _setup(film, [("S01", "A", 1.0, None), ("S02", "A", 1.0, None)])
    (film / "06_generations" / "S02_T01_360p.mp4").unlink()
    with pytest.raises(ProjectError, match="S02: no kept take"):
        edit_list(film)


def test_relative_out_is_root_relative_from_subfolder(film, monkeypatch):
    _setup(film, [("S01", "A", 0.5, None)], seconds=1.0)
    sub = film / "05_prompts"
    monkeypatch.chdir(sub)
    assert main(["cut", "--plain", "--out", "07_edit/rel.mp4"]) == 0
    assert (film / "07_edit" / "rel.mp4").exists() and (film / "07_edit" / "rel.edl.json").exists()
    assert not (sub / "07_edit").exists()


def test_corrupt_clip_is_project_error(film):
    from story_shorts.cut import build_cut, read_audio, read_frames

    _setup(film, [("S01", "A", 0.5, None)], seconds=1.0)
    bad = film / "06_generations" / "S01_T01_360p.mp4"
    bad.write_bytes(b"not a video" * 50)
    with pytest.raises(ProjectError, match="ffmpeg|ffprobe|video"):
        read_frames(bad, 3)
    with pytest.raises(ProjectError):
        read_audio(bad)
    for smooth in (True, False):
        with pytest.raises(ProjectError):
            build_cut(film, film / "07_edit" / "x.mp4", smooth=smooth)
    assert not list((film / "07_edit").glob("cut_*"))


def test_ease_tail_changes_last_frame_only_at_the_end():
    import numpy as np

    from story_shorts.cut import ease_tail

    frames = np.random.default_rng(1).integers(0, 255, (10, 1280, 720, 3), dtype=np.uint8)
    before = frames.copy()
    out = ease_tail(frames, {"scale": 1.03, "lab_shift": [2.0, 0.5, -0.5]})
    assert out is frames and out.shape == (10, 1280, 720, 3)  # in place, at the frames' own size
    assert np.array_equal(out[0], before[0])
    assert not np.array_equal(out[-1], before[-1])


def test_encoder_start_failure_leaves_no_temp_dir(film, monkeypatch):
    from story_shorts import cut

    _setup(film, [("S01", "A", 0.5, None)], seconds=1.0)

    real = cut.subprocess.Popen

    def boom(cmd, *a, **k):
        if k.get("stdin") is subprocess.PIPE:  # only the encoder pipe; the decoders and subprocess.run use Popen too
            raise OSError("cannot start ffmpeg")
        return real(cmd, *a, **k)

    monkeypatch.setattr(cut.subprocess, "Popen", boom)
    with pytest.raises(ProjectError, match="ffmpeg"):
        cut.build_cut(film, film / "07_edit" / "x.mp4")
    assert not list((film / "07_edit").glob("cut_*"))


def _size(out):
    return json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))["size"]


def test_cut_keeps_720p_keepers(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", 0.5, None), ("S02", "B", None, None)], seconds=1.0, size=(720, 1280))
    for smooth in (True, False):
        out = build_cut(film, film / "07_edit" / f"k{int(smooth)}.mp4", smooth=smooth)
        assert _probe(out, "width,height") == "720,1280"
        assert _size(out) == [720, 1280] and clip_frames(out) == 12 + 24


def test_mixed_sizes_larger_wins_with_warning(film, capsys):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None), ("S02", "B", None, None)], seconds=1.0, size=(360, 640))
    make_clip(film / "06_generations" / "S02_T01_360p.mp4", seconds=1.0, size=(720, 1280))
    out = build_cut(film, film / "07_edit" / "m.mp4")
    assert _probe(out, "width,height") == "720,1280" and _size(out) == [720, 1280]
    text = capsys.readouterr().out
    assert "warn" in text and "360x640 (S01)" in text and "720x1280 (S02)" in text


def test_cut_never_goes_above_720p(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None)], seconds=0.5, size=(1080, 1920))
    out = build_cut(film, film / "07_edit" / "big.mp4", smooth=False)
    assert _probe(out, "width,height") == "720,1280" and _size(out) == [720, 1280]


def test_chained_match_measures_at_any_size(tmp_path):
    import cv2

    from story_shorts.cut import chained_match, read_frames

    clip = make_clip(tmp_path / "a.mp4", seconds=0.5, size=(720, 1280))
    a = read_frames(clip, 1, size=(720, 1280))[0]
    assert a.shape == (1280, 720, 3)
    b = cv2.warpAffine(a, cv2.getRotationMatrix2D((360, 640), 0, 1.025), (720, 1280),
                       flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
    m = chained_match(a, b)
    assert m and m["scale"] == pytest.approx(1.025, abs=0.003)


def test_chained_cut_eases_at_720p(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None), ("S02", "A", None, None)], seconds=1.0, size=(720, 1280))
    gen = film / "06_generations"
    last = film / "last.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.5", "-i", str(gen / "S01_T01_360p.mp4"),
                    "-update", "1", str(last)], check=True, capture_output=True)
    # S02 opens on S01's last frame 2.5% closer, as Omni does to a chained shot
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(last), "-f", "lavfi", "-i", "sine=duration=1",
                    "-t", "1", "-r", "24", "-vf", "scale=738:1312,crop=720:1280", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", "-shortest", str(gen / "S02_T01_360p.mp4")], check=True, capture_output=True)
    out = build_cut(film, film / "07_edit" / "c.mp4")
    edl = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    assert edl["shots"][0]["eased_into_next"]["zoom_pct"] == pytest.approx(2.5, abs=0.3)
    assert _probe(out, "width,height") == "720,1280" and clip_frames(out) == 48


@pytest.mark.parametrize("edit", [{"reframe": {"anchor_y": 0.2}}, {"reframe": {"zoom": "big"}}, {"reframe": 1.1},
                                  "reframe", {"reframe": {"zoom": 1.1, "ease_in_s": "slow"}}])
def test_bad_reframe_is_a_project_error(film, edit):
    from story_shorts.cut import edit_list

    _setup(film, [("S01", "A", None, None)], seconds=0.5)
    f = film / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    spec["shots"][0]["edit"] = edit
    f.write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ProjectError, match="shots.json.*S01.*edit"):
        edit_list(film)


def test_head_comes_from_the_kept_take_used(film):
    from story_shorts.cut import edit_list

    _setup(film, [("S01", "A", None, None)], seconds=1.0)
    f = film / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").replace("| T01 | 360p | ✓ |  |", "| T01 | 360p | ✓ | head 0.75s |\n"
                                                       "| T02 | 360p | ✓ | head 0.5s |"), encoding="utf-8")
    (film / "06_generations" / "S01_T01_360p.mp4").rename(film / "06_generations" / "S01_T02_360p.mp4")
    (row,) = edit_list(film)  # T01 is marked kept but has no clip, so T02 is cut, from its own head
    assert row["clip"].endswith("S01_T02_360p.mp4") and row["head"] == 0.5 and row["first_frame"] == 12


def test_cut_landscape(film):
    from story_shorts.cut import build_cut, cut_size

    cfg = film / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('aspect = "9:16"', 'aspect = "16:9"'), encoding="utf-8")
    _setup(film, [("S01", "A", None, None), ("S02", "B", None, None)], seconds=0.5, size=(1280, 720))
    out = build_cut(film, film / "07_edit" / "wide.mp4", smooth=True)
    assert _size(out) == [1280, 720]
    assert cut_size([{"id": "S01", "size": [1920, 1080]}], "16:9") == (1280, 720)


def _narrate(root, lines, dur=1.0, amp=0.5, hz=1000):
    """01_story/narration.json + 07_edit/vo/<id>.wav (a loud 1 kHz tone, away from the clips' 440 Hz) + takes.json."""
    import wave

    import numpy as np
    (root / "01_story").mkdir(exist_ok=True)
    (root / "01_story" / "narration.json").write_text(
        json.dumps({"voice": "", "lines": [{"id": i, "shot": s, "offset_s": o, "text": "x"} for i, s, o in lines]}),
        encoding="utf-8")
    vo = root / "07_edit" / "vo"
    vo.mkdir(parents=True, exist_ok=True)
    t = np.arange(round(dur * 48000)) / 48000
    pcm = (amp * np.sin(2 * np.pi * hz * t) * 32767).astype("<i2")
    for i, _, _ in lines:
        with wave.open(str(vo / f"{i}.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
            w.writeframes(pcm.tobytes())
    (vo / "takes.json").write_text(json.dumps({i: {"dur_s": dur} for i, _, _ in lines}), encoding="utf-8")


def _tone_db(path, hz, t0, t1):
    """Level (dB) of the `hz` component of the cut's sound between t0 and t1 s: a projection on sine and cosine,
    so the other tone in the mix does not count."""
    import numpy as np

    from story_shorts.cut import read_audio
    x = read_audio(path).mean(axis=1)[round(t0 * 48000):round(t1 * 48000)]
    t = np.arange(len(x)) / 48000
    c = np.hypot(np.mean(x * np.cos(2 * np.pi * hz * t)), np.mean(x * np.sin(2 * np.pi * hz * t))) * 2
    return 20 * np.log10(c + 1e-9)


@pytest.mark.parametrize("smooth", [True, False])
def test_narration_placed_at_offset(film, smooth):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", 1.0, None), ("S02", "B", None, None)])
    _narrate(film, [("N01", "S02", 0.25), ("N02", "S01", 0.0)])
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=smooth)
    edl = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    assert edl["narration"] == [{"id": "N01", "at_s": 1.25, "dur_s": 1.0}, {"id": "N02", "at_s": 0.0, "dur_s": 1.0}]
    assert _tone_db(out, 1000, 1.45, 2.05) > _tone_db(out, 1000, 2.6, 3.0) + 30  # the line is in the sound


def test_shot_sound_ducked_under_line(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None)], seconds=3.0)
    _narrate(film, [("N01", "S01", 0.5)])  # speech 0.5-1.5 s
    with_n = build_cut(film, film / "07_edit" / "with.mp4")
    without = build_cut(film, film / "07_edit" / "without.mp4", narration=False)
    # the shot's own 440 Hz band, which the 1 kHz voice does not touch, in the middle of the line
    drop = _tone_db(with_n, 440, 0.8, 1.2) - _tone_db(without, 440, 0.8, 1.2)
    assert drop == pytest.approx(-8.0, abs=1.5)
    # outside the line and its ramps the shot sound is untouched
    assert _tone_db(with_n, 440, 2.2, 2.8) - _tone_db(without, 440, 2.2, 2.8) == pytest.approx(0.0, abs=0.5)


def test_no_narration_flag(film, monkeypatch):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None)])
    _narrate(film, [("N01", "S01", 0.0)])
    out = build_cut(film, film / "07_edit" / "t.mp4", narration=False)
    assert "narration" not in json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    assert _tone_db(out, 1000, 0.2, 0.8) < -60
    monkeypatch.chdir(film)  # the flag on the command line
    assert main(["cut", "--no-narration", "--out", "07_edit/c.mp4"]) == 0
    assert "narration" not in json.loads((film / "07_edit" / "c.edl.json").read_text(encoding="utf-8"))
    assert main(["cut", "--out", "07_edit/d.mp4"]) == 0
    assert json.loads((film / "07_edit" / "d.edl.json").read_text(encoding="utf-8"))["narration"][0]["id"] == "N01"


def test_narration_line_for_unknown_shot(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None)])
    _narrate(film, [("N01", "S09", 0.0)])
    with pytest.raises(ProjectError, match="S09"):
        build_cut(film, film / "07_edit" / "t.mp4")


def test_no_narration_files_no_narration(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None)])
    out = build_cut(film, film / "07_edit" / "t.mp4")
    assert "narration" not in json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))


def _set_audio(root, shot, audio):
    f = root / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    for s in spec["shots"]:
        if s["id"] == shot:
            s["audio"] = audio
    f.write_text(json.dumps(spec), encoding="utf-8")


@pytest.mark.parametrize("smooth", [True, False])
def test_shot_audio_mute(film, smooth):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None), ("S02", "B", None, None)])
    base = build_cut(film, film / "07_edit" / "base.mp4", smooth=smooth)
    _set_audio(film, "S02", {"mute": True})
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=smooth)
    assert _tone_db(out, 440, 2.9, 3.7) < _tone_db(base, 440, 2.9, 3.7) - 50
    assert _tone_db(out, 440, 0.3, 1.7) == pytest.approx(_tone_db(base, 440, 0.3, 1.7), abs=0.5)  # S01 untouched
    edl = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    assert edl["shots"][1]["audio"] == {"mute": True} and "audio" not in edl["shots"][0]


@pytest.mark.parametrize("smooth", [True, False])
def test_shot_audio_duck(film, smooth):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None), ("S02", "B", None, None)])
    base = build_cut(film, film / "07_edit" / "base.mp4", smooth=smooth)
    _set_audio(film, "S02", {"duck": 6})
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=smooth)
    assert _tone_db(out, 440, 2.9, 3.7) - _tone_db(base, 440, 2.9, 3.7) == pytest.approx(-6.0, abs=1.5)


def test_shot_audio_duck_stacks_with_narration(film):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None)], seconds=3.0)
    _narrate(film, [("N01", "S01", 0.5)])
    base = build_cut(film, film / "07_edit" / "base.mp4", narration=False)
    _set_audio(film, "S01", {"duck": 6})
    out = build_cut(film, film / "07_edit" / "t.mp4")
    assert _tone_db(out, 440, 0.8, 1.2) - _tone_db(base, 440, 0.8, 1.2) == pytest.approx(-14.0, abs=1.5)


def test_unknown_audio_key_warns(film, capsys):
    from story_shorts.cut import edit_list

    _setup(film, [("S01", "A", None, None)])
    _set_audio(film, "S01", {"mute": False, "sfx": [], "post": {}})
    edit_list(film)
    out = capsys.readouterr().out
    assert "warn  S01: audio.sfx is not supported" in out and "warn  S01: audio.post is not supported" in out


@pytest.mark.parametrize("audio", [{"duck": -1}, {"duck": 61}, {"duck": "6"}, {"duck": True}, {"mute": "yes"}, {"mute": 1}, 5])
def test_bad_duck_value_raises(film, audio):
    from story_shorts.cut import edit_list

    _setup(film, [("S01", "A", None, None)])
    _set_audio(film, "S01", audio)
    with pytest.raises(ProjectError, match="S01"):
        edit_list(film)


@pytest.mark.parametrize("smooth", [True, False])
def test_line_at_or_past_the_cut_end_is_left_out(film, capsys, smooth):
    """A line placed at or after the cut's end (an --only cut, or a last shot trimmed shorter than the line's
    offset) is left out with a warning: no crash, and neither the edit list nor the captions carry it."""
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None)])  # a 2 s cut
    _narrate(film, [("N01", "S01", 2.5), ("N02", "S01", 2.0), ("N03", "S01", 0.0)])
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=smooth)
    edl = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    assert [x["id"] for x in edl["narration"]] == ["N03"]
    text = capsys.readouterr().out
    assert "warn  narration N01" in text and "warn  narration N02" in text and "left out" in text


def test_duck_envelope_clamps_ramps_to_the_mix():
    """Ramps that would run before the start or past the end of the mix are cut to it, not a numpy error."""
    from story_shorts.cut import DUCK_DB, duck_envelope

    g = 10 ** (DUCK_DB / 20)
    n = 2 * 48000
    assert (duck_envelope(n, [(2.5, 3.5)]) == 1).all()  # wholly past the end
    env = duck_envelope(n, [(1.99, 3.0)])  # the down-ramp runs into the end
    assert len(env) == n and env[-1] < 1 and env[: round(1.8 * 48000)].min() == 1
    env = duck_envelope(n, [(0.05, 1.0)])  # the down-ramp would start before 0
    assert env[0] < 1 and env[round(0.5 * 48000)] == pytest.approx(g)
    env = duck_envelope(n, [(1.0, 1.95)])  # the up-ramp runs past the end
    assert env[-1] > g and env[round(1.5 * 48000)] == pytest.approx(g)


def _reject_report(root, item):
    f = root / "qc" / "clips" / f"{item}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"item": item, "adjusted_verdict": "reject", "review": {"score": 3},
                             "flags": [{"severity": "high", "text": "the lid never opens"}]}), encoding="utf-8")


def test_cut_prints_known_flaws(film, monkeypatch, capsys):
    _setup(film, [("S01", "A", 0.5, None), ("S02", "A", 0.5, None)], seconds=1.0)
    monkeypatch.chdir(film)
    assert main(["cut", "--plain", "--out", "07_edit/a.mp4"]) == 0
    assert "Known flaws" not in capsys.readouterr().out
    _reject_report(film, "S02_T01")
    assert main(["cut", "--plain", "--out", "07_edit/b.mp4"]) == 0
    out = capsys.readouterr().out
    assert "Known flaws" in out and "S02 T01 reject 3/10 at 0.50s: the lid never opens" in out
    assert main(["cut", "--plain", "--only", "S01", "--out", "07_edit/c.mp4"]) == 0
    assert "Known flaws" not in capsys.readouterr().out


def test_cut_says_an_unusable_flaws_file(film, monkeypatch, capsys):
    _setup(film, [("S01", "A", 0.5, None), ("S02", "A", 0.5, None)], seconds=1.0)
    monkeypatch.chdir(film)
    (film / "qc").mkdir(exist_ok=True)
    (film / "qc" / "flaws.json").write_text("{nope", encoding="utf-8")
    assert main(["cut", "--plain", "--out", "07_edit/a.mp4"]) == 0
    assert "qc/flaws.json could not be read" in capsys.readouterr().out


def test_the_cut_refuses_an_unknown_edit_key_and_names_the_known_ones(film):
    from story_shorts.cut import _shots
    from story_shorts.edit_ops import EDIT_KEYS

    f = film / "05_prompts" / "shots.json"
    f.write_text(json.dumps({"shots": [{"id": "S01", "edit": {"sped": 2}}]}), encoding="utf-8")
    with pytest.raises(ProjectError, match=r"""S01: unknown "edit" key\(s\) 'sped'; the known keys are reframe, from,"""):
        _shots(film)
    f.write_text(json.dumps({"shots": [{"id": "S01", "edit": {k: None for k in EDIT_KEYS if k != "reframe"}}]}),
                 encoding="utf-8")
    assert _shots(film)[0]["id"] == "S01"


@pytest.mark.parametrize("out", ["06_generations/S01_T01_360p.mp4", "06_generations/_raw/new.mp4",
                                 "07_edit/../06_Generations/new.mp4"])
def test_a_cut_is_never_written_over_a_take(film, monkeypatch, capsys, out):
    take = film / "06_generations" / "S01_T01_360p.mp4"
    take.parent.mkdir(exist_ok=True)
    take.write_bytes(b"a paid take")
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": [{"id": "S01"}]}), encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["cut", "--out", out]) == 2
    assert "a take is paid for and never overwritten" in capsys.readouterr().err
    assert take.read_bytes() == b"a paid take" and [p.name for p in take.parent.iterdir()] == [take.name]


@pytest.mark.parametrize("edit", [{"hold_s": 0.5}, {"drop": [[0.5, 1.0]]},
                                  {"from": {"shot": "S01", "start_s": 0.2, "end_s": 1.0}}])
def test_a_retimed_take_that_is_not_24_fps_is_refused_for_its_frame_rate(film, edit):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None)], fps=30)
    shots = [{"id": "S01", "edit": edit}]
    if "from" in edit:
        shots = [{"id": "S01"}, {"id": "S02", "edit": edit}]
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": shots}), encoding="utf-8")
    with pytest.raises(ProjectError, match=r"S01_T01_360p.mp4 is 30 fps.*take add S01 S01_24fps.mp4"):
        build_cut(film, film / "07_edit" / "c.mp4")


def test_cut_out_writes_over_no_file_but_an_earlier_cut_or_export(film, monkeypatch, capsys):
    _setup(film, [("S01", "A", 0.5, None)], seconds=1.0)
    monkeypatch.chdir(film)
    for name in ("07_edit/vo/L01.wav", "04_frames/S01_start.png", "07_edit/other.mp4"):
        (film / name).parent.mkdir(parents=True, exist_ok=True)
        (film / name).write_bytes(b"keep me")
        assert main(["cut", "--plain", "--out", name]) == 2
        assert "is not an earlier cut or export" in capsys.readouterr().err
        assert (film / name).read_bytes() == b"keep me"
    assert main(["cut", "--plain", "--out", "07_edit/part.mp4"]) == 0
    assert main(["cut", "--plain", "--out", "07_edit/part.mp4"]) == 0
    export = film / "08_exports" / "test-film_v1.mp4"
    export.parent.mkdir(exist_ok=True)
    export.write_bytes(b"an earlier export")
    assert main(["cut", "--plain", "--out", export.relative_to(film).as_posix()]) == 0


def test_cut_is_numbered_above_the_highest(film, monkeypatch):
    _setup(film, [("S01", "s", None, None)])
    (film / "07_edit").mkdir(exist_ok=True)
    (film / "07_edit" / "roughcut_v5.mp4").write_bytes(b"an earlier cut")
    monkeypatch.chdir(film)
    assert main(["cut"]) == 0
    assert (film / "07_edit" / "roughcut_v6.mp4").is_file()


def test_a_pipe_read_is_never_offered_the_whole_take(monkeypatch):
    """On Windows a read offered the rest of a long take's buffer is many times slower than a capped one."""
    import io

    import numpy as np

    from story_shorts import cut

    frames, offered = bytes(range(256)) * (3 * cut.READ_BYTES // 256), []

    class Pipe(io.BytesIO):
        def readinto(self, buf):
            offered.append(len(buf))
            return super().readinto(buf)

    class Ffmpeg:
        def __init__(self, *args, **kwargs):
            self.stdout = Pipe(frames)

        def wait(self):
            return 0

    monkeypatch.setattr(cut.subprocess, "Popen", Ffmpeg)
    out = np.zeros(len(frames), np.uint8)
    assert cut._read_into(["ffmpeg"], out) == len(frames) and out.tobytes() == frames
    assert max(offered) <= cut.READ_BYTES


def test_cut_says_when_two_lines_speak_at_once(film, capsys):
    from story_shorts.cut import build_cut

    _setup(film, [("S01", "A", None, None), ("S02", "B", None, None)])
    _narrate(film, [("N01", "S01", 0.0), ("N02", "S01", 0.5), ("N03", "S02", 0.0)])  # N03 starts after both
    build_cut(film, film / "07_edit" / "t.mp4")
    said = capsys.readouterr().out
    assert "warn  narration N01 and N02 speak at once for 0.50s" in said and said.count("speak at once") == 1


@pytest.mark.parametrize("fps", [24, 30])
@pytest.mark.parametrize("smooth", [True, False])
def test_a_take_whose_sound_ends_before_its_picture_is_cut_with_silence_there(film, fps, smooth):
    from story_shorts.cut import build_cut, read_audio

    _setup(film, [("S01", "A", None, None), ("S02", "B", None, None)], fps=fps)
    clip = film / "06_generations" / "S01_T01_360p.mp4"
    short = clip.with_name("short.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-f", "lavfi", "-i", "sine=frequency=440:d=0.4",
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", str(short)], check=True)
    short.replace(clip)
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=smooth)
    assert np.abs(read_audio(out)[48000:90000]).max() < 0.01  # 1.0 to 1.9 s: S01 has no sound left
