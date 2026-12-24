"""The "edit" keys that pick, reorder, add, join and sound a shot's frames (edit_ops.py, edit_take.py, cut.py)."""
import hashlib
import json
import subprocess

import numpy as np
import pytest
from fakes_comfy import FakeComfy, use
from helpers import make_clip

from story_shorts import edit_ops, interpolate, media
from story_shorts.cli import main
from story_shorts.edit_ops import check_edit, plan, shot_s
from story_shorts.project import ProjectError

STEP = 4  # frame k of a counting clip has luma 16 + STEP*k


def _run(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, capture_output=True,
                   stdin=subprocess.DEVNULL)


def _counting(path, frames=48, hz=None, audio=True):
    """A clip whose every frame says which one it is (its luma), with a tone of `hz` per second (400, 1000, ...)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["-f", "lavfi", "-i", f"color=c=black:size=180x320:rate=24:duration={frames / 24}"]
    if audio:
        hz = hz or [440]
        expr = "+".join(f"0.3*sin(2*PI*{f}*t)*gte(t,{i})*lt(t,{i + 1 if i < len(hz) - 1 else 999})"
                        for i, f in enumerate(hz))
        cmd += ["-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d={frames / 24}", "-c:a", "aac", "-b:a", "192k"]
    _run(*cmd, "-vf", f"format=yuv420p,geq=lum='16+{STEP}*N':cb=128:cr=128", "-c:v", "libx264", "-qp", "0", path)
    return path


def _film(root, shots, takes=None):
    """`shots` is a list of shots.json rows; every id in `takes` (default: each row without "from") gets one kept
    48-frame counting take."""
    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(json.dumps({"shots": shots}), encoding="utf-8")
    if takes is None:
        takes = {s["id"]: {} for s in shots if "from" not in s.get("edit", {})}
    for sid, how in takes.items():
        (root / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 2s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | |\n",
            encoding="utf-8")
        _counting(root / "06_generations" / f"{sid}_T01_360p.mp4", **how)


def _shot(sid, edit=None, scene=None):
    return {"id": sid, "scene": scene or sid, **({"edit": edit} if edit else {})}


def _cut(root, name="t", smooth=True, **kw):
    from story_shorts.cut import build_cut

    out = build_cut(root, root / "07_edit" / f"{name}.mp4", smooth=smooth, **kw)
    return out, json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))


def _lumas(path) -> list:
    w, h = media.clip_size(path)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    planes = np.frombuffer(raw, np.uint8).reshape(-1, w * h * 3 // 2)
    return [float(p[:w * h].mean()) for p in planes]


def _frames(path) -> list:
    """Which counting frame each frame of the cut shows."""
    return [round((y - 16) / STEP) for y in _lumas(path)]


def _sound(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    return np.frombuffer(raw, np.float32)


def _level(path, t0, t1) -> float:
    x = _sound(path)[round(t0 * 48000):round(t1 * 48000)]
    return float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9))


def _pitch(path, t0, t1) -> float:
    x = _sound(path)[round(t0 * 48000):round(t1 * 48000)]
    return float(np.argmax(np.abs(np.fft.rfft(x * np.hanning(len(x))))) * 48000 / len(x))


def _hashes(root) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "06_generations").glob("*.mp4")}


# ---- the rules, without ffmpeg

@pytest.mark.parametrize("edit, says", [
    ({"drop": [[0.5, 1.0], [0.9, 1.2]]}, "overlap"),
    ({"drop": [[1.0, 0.5]]}, '"drop" must be'),
    ({"drop": []}, '"drop" must be'),
    ({"from": "S02"}, '"from" must be'),
    ({"from": {"shot": "S01", "start_s": 1.0, "end_s": 1.0}}, '"from" must be'),
    ({"from": {"shot": "one", "start_s": 0, "end_s": 1}}, '"from" must be'),
    ({"from": {"shot": "S01", "take": "best", "start_s": 0, "end_s": 1}}, '"from" must be'),
    ({"reverse": "yes"}, "true or false"),
    ({"speed": 0}, '"speed" must be a number above 0'),
    ({"hold_s": -1}, '"hold_s"'),
    ({"pingpong_s": True}, '"pingpong_s"'),
    ({"dissolve_s": "0.5"}, '"dissolve_s"'),
    ({"sfx": {"shot": "S01"}}, '"sfx" must be a list'),
    ({"sfx": [{"shot": "S01", "in_s": 1.0, "out_s": 0.5, "at_s": 0}]}, '"sfx" must be'),
    ({"sfx": [{"shot": "S01", "in_s": 0, "out_s": 1}]}, '"sfx" must be'),
    ({"sfx": [{"shot": "S01", "in_s": 0, "out_s": 1, "at_s": 0, "gain": 3}]}, '"sfx" must be'),
])
def test_a_bad_edit_value_is_refused_with_its_key(edit, says):
    with pytest.raises(ProjectError, match="S01: .*" + says.replace("[", r"\[")):
        check_edit(edit, "S01")


def test_null_and_good_values_pass():
    check_edit({"from": None, "drop": None, "sfx": None, "dissolve_s": None}, "S01")
    check_edit({"drop": [[0.5, 1.0], [1.0, 1.2]], "reverse": False, "speed": None, "hold_s": 0.5,
                "from": {"shot": "S02", "take": "T02", "start_s": 0, "end_s": 1.5},
                "sfx": [{"shot": "S03", "in_s": 1.0, "out_s": 1.6, "at_s": -0.2, "gain_db": -6,
                         "under_narration": True}]}, "S01")


def test_the_plan_picks_the_frames_in_order():
    edit = {"drop": [[0.25, 0.5]], "reverse": True}
    p = plan(0, 24, edit)
    assert p.frames == [*range(23, 11, -1), *range(5, -1, -1)] and p.length == 18 and not p.tail
    fast = plan(0, 9, {"speed": 2})
    assert fast.positions() == [0, 2, 4, 6, 8] and not fast.slow
    slow = plan(10, 13, {"speed": 0.6})
    assert slow.slow and slow.positions() == [10, 10.5, 11, 11.5, 12]
    assert plan(0, 4, {"pingpong_s": 5 / 24}).positions() == [0, 1, 2, 3, 2, 1, 0, 1, 2]
    held = plan(0, 4, {"pingpong_s": 2 / 24, "hold_s": 2 / 24})
    assert held.positions() == [0, 1, 2, 3, 2, 1, 1, 1]
    assert plan(0, 1, {"pingpong_s": 2 / 24}).positions() == [0, 0, 0]


def test_the_timeline_takes_a_takes_time_to_the_shots():
    row = {"range": [0, 48], "edit": {"drop": [[0.5, 1.0]], "speed": 2}}
    assert shot_s(row, 0.25) == pytest.approx(3 / 24, abs=1 / 24)
    assert shot_s(row, 0.75) is None  # dropped
    assert shot_s(row, 1.5) == pytest.approx(0.5, abs=2 / 24)  # 0.5 s dropped before it, then twice as fast
    assert shot_s({"range": [0, 48], "edit": {"reverse": True}}, 0.0) == pytest.approx(47 / 24)
    assert shot_s({"first_frame": 12, "frames": 24}, 1.0) == 0.5 and shot_s({"frames": 24}, 1.5) is None


# ---- the cut

pytestmark_cut = pytest.mark.ffmpeg

# one film with every retiming key: S02 is made from S01's take
EDITS = [_shot("S01", {"drop": [[0.5, 1.5]]}),
         _shot("S02", {"from": {"shot": "S01", "start_s": 0.5, "end_s": 1.0}, "reverse": True}),
         _shot("S03", {"speed": 2}),
         _shot("S04", {"pingpong_s": 0.25, "hold_s": 0.125})]
SHOWN = [*range(12), *range(36, 48),                      # S01: 1 s dropped
         *range(23, 11, -1),                              # S02: frames 12-23 of S01, backwards
         *[int(j * 47 / 23 + 0.5) for j in range(24)],    # S03: twice as fast
         *range(48), *range(46, 40, -1), 41, 41, 41]      # S04: back over its last 6, then held


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_every_retiming_key_rebuilds_from_shots_json_and_the_takes(film, smooth):
    _film(film, EDITS)
    before = _hashes(film)
    out, edl = _cut(film, smooth=smooth)
    assert _frames(out) == SHOWN and media.clip_frames(out) == edl["frames"] == len(SHOWN)
    rows = edl["shots"]
    assert [r["frames"] for r in rows] == [24, 12, 24, 57]
    assert [r["start_frame"] for r in rows] == [0, 24, 36, 60]
    assert rows[1]["clip"] == "06_generations/S01_T01_360p.mp4"
    assert [op["op"] for r in rows for op in r["ops"]] == ["drop", "from", "reverse", "speed", "pingpong", "hold"]
    assert rows[1]["ops"][0] == {"op": "from", "shot": "S01", "take": "T01", "start_s": 0.5, "end_s": 1.0}
    assert _hashes(film) == before  # the takes are only read
    again, _ = _cut(film, "again", smooth=smooth)
    assert _lumas(again) == _lumas(out)


@pytest.mark.ffmpeg
def test_the_cut_prints_each_operation(film, monkeypatch, capsys):
    _film(film, EDITS)
    monkeypatch.chdir(film)
    assert main(["cut", "--no-narration"]) == 0
    text = capsys.readouterr().out
    for said in ("drop 0.5-1.5s (24 frames)", "from S01 T01 0.5-1s; reverse (its sound is silent)",
                 "speed 2x (48 -> 24 frames)", "pingpong +6 frames; hold +3 frames"):
        assert said in text


@pytest.mark.ffmpeg
def test_a_film_without_edit_keys_gets_the_same_edit_list(film):
    _film(film, [_shot("S01"), _shot("S02", {"reframe": {"zoom": 1.05}})])
    _, edl = _cut(film)
    assert edl["frames"] == 96
    base = {"trim": None, "size": [180, 320], "frames": 48, "dur": 2.0, "sound": ""}
    first, second = edl["shots"]
    first.pop("sound_tail")
    assert first == {**base, "id": "S01", "scene": "S01", "clip": "06_generations/S01_T01_360p.mp4",
                     "start_frame": 0, "start": 0.0}
    assert second == {**base, "id": "S02", "scene": "S02", "clip": "06_generations/S02_T01_360p.mp4",
                      "start_frame": 48, "start": 2.0, "edit": {"reframe": {"zoom": 1.05}}}


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_the_sound_follows_the_picture(film, smooth):
    _film(film, [_shot("S01", {"drop": [[1.0, 2.0]]}),
                 _shot("S02", {"reverse": True}),
                 _shot("S03", {"speed": 1.6}),
                 _shot("S04", {"hold_s": 1.0})],
          takes={"S01": {"frames": 72, "hz": [400, 1000, 2500]}, "S02": {}, "S03": {"hz": [600]},
                 "S04": {"hz": [800]}})
    out, edl = _cut(film, smooth=smooth, narration=False)
    assert [r["frames"] for r in edl["shots"]] == [48, 48, 30, 72]
    assert _pitch(out, 0.2, 0.9) == pytest.approx(400, abs=5)   # the second of 1000 Hz is gone,
    assert _pitch(out, 1.1, 1.8) == pytest.approx(2500, abs=5)  # and the third follows at once
    assert _level(out, 0.9, 1.1) > -20                          # with no hole at the join
    # reversed footage is silent (in the smooth build the shot before it carries on under its first 0.75 s)
    assert _level(out, 2.0 + (0.9 if smooth else 0.05), 3.9) < -60
    assert _pitch(out, 4.2, 5.0) == pytest.approx(600, abs=6)   # faster, at its own pitch
    assert _pitch(out, 6.4, 7.0) == pytest.approx(800, abs=6) and _level(out, 6.4, 7.0) > -20
    assert _level(out, 7.4, 7.9) > -20                          # the held second has the shot's quiet sound under it


@pytest.mark.ffmpeg
def test_narration_and_later_shots_use_the_frames_after_the_edits(film):
    _film(film, [_shot("S01", {"drop": [[0.5, 1.5]]}), _shot("S02")])
    (film / "01_story" / "narration.json").write_text(
        json.dumps({"voice": "", "lines": [{"id": "N01", "shot": "S02", "offset_s": 0.25, "text": "go"}]}),
        encoding="utf-8")
    vo = film / "07_edit" / "vo"
    vo.mkdir(parents=True, exist_ok=True)
    _run("-f", "lavfi", "-i", "sine=frequency=1500:duration=0.5:sample_rate=48000", "-ac", "1", "-c:a", "pcm_s16le",
         vo / "N01.wav")
    (vo / "takes.json").write_text("{}", encoding="utf-8")
    _, edl = _cut(film)
    assert edl["narration"] == [{"id": "N01", "at_s": 1.25, "dur_s": 0.5}]  # S02 starts after 1 s, not 2


@pytest.mark.ffmpeg
def test_a_from_shot_can_name_its_take(film):
    _film(film, [_shot("S01"), _shot("S02", {"from": {"shot": "S01", "take": "T02", "start_s": 0, "end_s": 0.5}})])
    f = film / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8") + "| T02 | 360p |  | |\n", encoding="utf-8")
    _counting(film / "06_generations" / "S01_T02_360p.mp4", frames=24)
    _, edl = _cut(film)
    assert edl["shots"][1]["clip"] == "06_generations/S01_T02_360p.mp4" and edl["shots"][1]["frames"] == 12


@pytest.mark.ffmpeg
@pytest.mark.parametrize("edit, says", [
    ({"from": {"shot": "S01", "start_s": 1.0, "end_s": 2.5}}, r"S02: \"from\" goes to 2.5s, past the end of "
                                                             r"S01_T01_360p.mp4 \(2.00s\)"),
    ({"from": {"shot": "S09", "start_s": 0, "end_s": 1}}, "S02: its edit uses S09, which has no kept take"),
    ({"from": {"shot": "S01", "take": "T07", "start_s": 0, "end_s": 1}}, "S01 T07, which is not a take on disk"),
    ({"from": {"shot": "S01", "start_s": 0, "end_s": 1}, "drop": [[0, 1]]}, '"drop" leaves no frames'),
    ({"from": {"shot": "S01", "start_s": 0, "end_s": 1}, "dissolve_s": 1.5}, "dissolve_s 1.5 is longer than"),
    ({"from": {"shot": "S01", "start_s": 0, "end_s": 1},
      "sfx": [{"shot": "S01", "in_s": 1.5, "out_s": 2.5, "at_s": 0}]}, '"sfx" goes to 2.5s, past the end'),
    ({"from": {"shot": "S01", "start_s": 0.01, "end_s": 0.02}}, 'S02: "from" 0.01-0.02s leaves no frames'),
])
def test_the_cut_refuses_what_the_takes_cannot_give(film, edit, says):
    _film(film, [_shot("S01"), _shot("S02", edit)], takes={"S01": {}})
    with pytest.raises(ProjectError, match=says):
        _cut(film)


@pytest.mark.ffmpeg
def test_a_drop_past_the_takes_end_is_refused(film):
    _film(film, [_shot("S01", {"drop": [[1.5, 3.0]]})])
    with pytest.raises(ProjectError, match=r'S01: "drop" goes to 3s, past the end'):
        _cut(film)


@pytest.mark.ffmpeg
def test_slowing_down_is_refused_without_an_interpolator(film):
    _film(film, [_shot("S01", {"speed": 0.8})])
    with pytest.raises(ProjectError, match=r'S01: "speed" 0.8 slows the take down, which needs a local ComfyUI'):
        _cut(film)


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_slowing_down_uses_the_interpolator_on_the_frames_after_the_range_edits(film, monkeypatch, smooth):
    asked = []

    def retime(clip, first, count, out_n, out, root):
        """A stand-in engine: the nearest frame instead of an interpolated one."""
        from story_shorts import edit_take

        tags, size = media.colour_tags(clip), media.clip_size(clip)
        planes = edit_take._planes(clip, first, count, tags, size)
        asked.append((count, out_n, _frames(clip)))
        edit_take._encode([planes[int(j * (count - 1) / (out_n - 1) + 0.5)] for j in range(out_n)], out, size, tags)
        return out

    monkeypatch.setattr(interpolate, "available", lambda root: (True, ""))
    monkeypatch.setattr(interpolate, "retime", retime)
    _film(film, [_shot("S01", {"drop": [[0.0, 1.0]], "reverse": True, "speed": 0.5})])
    out, edl = _cut(film, smooth=smooth)
    assert asked == [(24, 48, list(range(47, 23, -1)))]  # dropped and reversed first
    assert _frames(out) == [47 - int(j * 23 / 47 + 0.5) for j in range(48)]
    assert edl["shots"][0]["ops"][-1] == {"op": "speed", "speed": 0.5, "frames_in": 24, "frames_out": 48,
                                          "interpolated": True}
    assert _level(out, 0.1, 1.9) < -60  # reversed, so silent


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_a_dissolve_blends_into_the_shot_and_shortens_the_cut(film, smooth):
    # S02 opens on a high frame number (bright), so the blend with S01's dark tail can be told apart
    _film(film, [_shot("S01", {"from": {"shot": "S03", "start_s": 0, "end_s": 1}}),
                 _shot("S02", {"from": {"shot": "S03", "start_s": 1.5, "end_s": 2.0}, "dissolve_s": 0.25}),
                 _shot("S03")], takes={"S03": {"hz": [700]}})
    out, edl = _cut(film, smooth=smooth, narration=False)
    assert [r["start_frame"] for r in edl["shots"]] == [0, 18, 30] and edl["frames"] == 78
    assert media.clip_frames(out) == 78
    assert edl["shots"][1]["ops"][-1] == {"op": "dissolve", "with": "S01", "frames": 6}
    got = _lumas(out)
    for k in range(6):
        u = (k + 1) / 7
        assert got[18 + k] == pytest.approx((16 + STEP * (18 + k)) * (1 - u) + (16 + STEP * (36 + k)) * u, abs=1.5)
    assert got[17] == pytest.approx(16 + STEP * 17, abs=1) and got[24] == pytest.approx(16 + STEP * 42, abs=1)
    assert got[30] == pytest.approx(16, abs=1)
    assert _level(out, 0.75, 1.0) == pytest.approx(_level(out, 0.3, 0.6), abs=2)  # the sounds cross, without a dip


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_one_frame_dissolves_lose_no_frame_and_no_sound(film, smooth):
    _film(film, [_shot("S01"), *[_shot(s, {"dissolve_s": 0.05}) for s in ("S02", "S03", "S04")]])
    out, edl = _cut(film, smooth=smooth, narration=False)
    assert edl["frames"] == 189 and media.clip_frames(out) == 189
    assert len(_sound(out)) == 189 * media.SR // media.FPS
    got = _frames(out)
    assert [got[48], got[95], got[142], got[188]] == [1, 1, 1, 47]  # what follows a dissolve sits in its own slot


@pytest.mark.ffmpeg
def test_the_two_dissolves_of_a_shot_must_fit_in_it(film):
    short = {"from": {"shot": "S01", "start_s": 0, "end_s": 0.5}, "dissolve_s": 0.25}
    _film(film, [_shot("S01"), _shot("S02", short), _shot("S03", {"dissolve_s": 0.25})])
    with pytest.raises(ProjectError, match="S03: dissolve_s 0.25 is longer than a side allows: S02 shows 0.50s"):
        _cut(film)


@pytest.mark.ffmpeg
def test_a_dissolve_with_no_shot_before_it_is_left_out(film, capsys):
    _film(film, [_shot("S01", {"dissolve_s": 0.5})])
    _, edl = _cut(film)
    assert edl["frames"] == 48 and "no shot before it" in capsys.readouterr().out


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_sfx_lands_at_its_second_of_the_shot_and_ducks_only_when_asked(film, smooth):
    sfx = [{"shot": "S03", "in_s": 1.0, "out_s": 1.5, "at_s": 0.5},
           {"shot": "S03", "take": "T01", "in_s": 1.0, "out_s": 1.5, "at_s": 1.25, "under_narration": True}]
    _film(film, [_shot("S01", {"audio": None}), _shot("S02", {"sfx": sfx})],
          takes={"S01": {"audio": False}, "S02": {"audio": False}, "S03": {"hz": [300, 3000]}})
    (film / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [_shot("S01"), _shot("S02", {"sfx": sfx})]}), encoding="utf-8")
    plain, edl = _cut(film, "plain_voice", smooth=smooth, narration=False)
    assert _level(plain, 0.5, 2.4) < -60
    assert _pitch(plain, 2.55, 2.95) == pytest.approx(3000, abs=5) and _level(plain, 2.55, 2.95) > -16
    assert [op["at_s"] for op in edl["shots"][1]["ops"]] == [0.5, 1.25]
    (film / "01_story" / "narration.json").write_text(
        json.dumps({"voice": "", "lines": [{"id": "N01", "shot": "S02", "offset_s": 0.0, "text": "go"}]}),
        encoding="utf-8")
    vo = film / "07_edit" / "vo"
    vo.mkdir(parents=True, exist_ok=True)
    # a line that is loud all through, so the shot sound under it is ducked, pitched away from the effect
    _run("-f", "lavfi", "-i", "sine=frequency=100:duration=2:sample_rate=48000", "-af", "volume=0.1", "-ac", "1",
         "-c:a", "pcm_s16le", vo / "N01.wav")
    (vo / "takes.json").write_text("{}", encoding="utf-8")
    voiced, _ = _cut(film, "voiced", smooth=smooth)

    def at_3000(path, t0, t1):
        x = _sound(path)[round(t0 * 48000):round(t1 * 48000)]
        return 20 * np.log10(np.abs(np.fft.rfft(x))[round(3000 * len(x) / 48000)] + 1e-9)

    assert at_3000(voiced, 2.6, 2.9) == pytest.approx(at_3000(plain, 2.6, 2.9), abs=0.5)        # not ducked
    assert at_3000(voiced, 3.35, 3.65) == pytest.approx(at_3000(plain, 3.35, 3.65) - 8, abs=0.5)  # ducked 8 dB


@pytest.mark.ffmpeg
def test_known_flaws_give_their_time_in_the_edited_cut(film, capsys, monkeypatch):
    _film(film, [_shot("S01"), _shot("S02", {"drop": [[0.0, 0.5]]})])
    monkeypatch.chdir(film)
    assert main(["flaw", "S02", "T01", "a hand flickers at 1.5s and again at 0.25s"]) == 0
    qc = film / "qc" / "clips"
    qc.mkdir(parents=True, exist_ok=True)
    (qc / "S02_T01.json").write_text(json.dumps(
        {"adjusted_verdict": "reject", "review": {"score": 3},
         "flags": [{"severity": "high", "text": "the door melts", "at": 1.0}]}), encoding="utf-8")
    capsys.readouterr()
    assert main(["cut", "--no-narration"]) == 0
    text = capsys.readouterr().out
    assert "the take's 1.5s is at 3.00s of the cut; the take's 0.25s is not in this cut" in text
    assert "the door melts [the take's 1s is at 2.50s of the cut]" in text


@pytest.mark.ffmpeg
def test_a_flaw_of_a_reused_range_names_the_take_it_came_from(film, capsys, monkeypatch):
    _film(film, [_shot("S01"), _shot("S02", {"from": {"shot": "S01", "start_s": 1.0, "end_s": 2.0},
                                             "reverse": True})], takes={"S01": {}})
    monkeypatch.chdir(film)
    assert main(["flaw", "S01", "T01", "a wobble at 1.5s"]) == 0
    capsys.readouterr()
    assert main(["cut", "--no-narration"]) == 0
    text = capsys.readouterr().out
    assert "S02 (from S01) T01 must-fix #1 at 2.00s: a wobble at 1.5s [the take's 1.5s is at 2.46s of the cut]" in text


@pytest.mark.ffmpeg
def test_every_key_together_rebuilds_through_cut_and_export(film, monkeypatch, capsys):
    sfx = [{"shot": "S01", "in_s": 0.25, "out_s": 0.75, "at_s": 0.25, "gain_db": -6}]
    _film(film, [_shot("S01", {"drop": [[0.5, 1.0]], "tone": "match_next"}, "a"),
                 _shot("S02", {"dissolve_s": 0.5, "sfx": sfx, "reframe": {"zoom": 1.05}}, "a"),
                 _shot("S03", {"from": {"shot": "S01", "start_s": 0, "end_s": 1}, "reverse": True, "speed": 1.5,
                               "pingpong_s": 0.25, "hold_s": 0.25}, "a")])
    monkeypatch.chdir(film)
    before = _hashes(film)
    assert main(["cut"]) == 0
    assert main(["check-cuts", "07_edit/roughcut_v1.mp4"]) == 0
    assert main(["export"]) == 0
    assert main(["cut"]) == 0
    cut = film / "07_edit" / "roughcut_v1.mp4"
    assert _lumas(film / "07_edit" / "roughcut_v2.mp4") == _lumas(cut)
    assert _hashes(film) == before
    report = json.loads((film / "qc" / "cuts" / "roughcut_v1" / "report.json").read_text(encoding="utf-8"))
    assert [c["frame"] for c in report["cuts"]] == [24, 72]  # S02 starts 12 frames into the end of S01
    assert media.clip_frames(film / "08_exports" / "test-film_v1.mp4") == edit_ops.total_frames(report["shots"]) == 100


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_an_edited_take_keeps_its_colour(film, smooth):
    """Frames picked from a smpte170m take come out as the same frames of the whole take do."""
    _film(film, [_shot("S01")])
    take = film / "06_generations" / "S01_T01_360p.mp4"
    tags = {"matrix": "smpte170m", "range": "tv", "primaries": "bt709", "transfer": "iec61966-2-1"}
    _run("-f", "lavfi", "-i", "testsrc2=size=180x320:rate=24:duration=1", "-vf", media.encode_filter(tags),
         "-c:v", "libx264", "-crf", "12", take)

    def decoded(path):
        raw = subprocess.run(media.decode_args(path), capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 320, 180, 3).astype(int)

    whole = decoded(_cut(film, "whole", smooth=smooth)[0])
    spec = film / "05_prompts" / "shots.json"
    spec.write_text(json.dumps({"shots": [_shot("S01", {"drop": [[0.5, 1.0]]})]}), encoding="utf-8")
    edited = decoded(_cut(film, "edited", smooth=smooth)[0])
    assert len(edited) == 12
    assert abs(edited - whole[:12]).mean() < 1.0 and abs(edited.mean() - whole[:12].mean()) < 0.3


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_a_slow_down_through_comfyui_keeps_the_count_the_colour_and_the_tags(film, monkeypatch, smooth):
    tags = {"matrix": "smpte170m", "range": "tv", "primaries": "bt709", "transfer": "bt709"}
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "S01.md").write_text("| T01 | 360p | ✓ | |\n", encoding="utf-8")
    take = film / "06_generations" / "S01_T01_360p.mp4"
    take.parent.mkdir(parents=True, exist_ok=True)
    media.write_frames((np.full((320, 180, 3), (60 + 2 * i, 90 + i, 190 - i), np.uint8) for i in range(48)),
                       take, (180, 320), 24, tags, options=["-crf", "8"])
    spec = film / "05_prompts" / "shots.json"
    spec.write_text(json.dumps({"shots": [_shot("S01")]}), encoding="utf-8")
    plain, _ = _cut(film, "plain", narration=False, smooth=smooth)
    spec.write_text(json.dumps({"shots": [_shot("S01", {"speed": 0.5})]}), encoding="utf-8")
    with pytest.raises(ProjectError, match=r'"speed" 0.5 slows the take down, which needs a local ComfyUI with the '
                                           r'FILM model; leave it out, or use "hold_s" or "pingpong_s"'):
        _cut(film, narration=False, smooth=smooth)
    made, real = [], interpolate.retime

    def retime(clip, first, count, out_n, out, root):
        real(clip, first, count, out_n, out, root)
        made.append((out_n, media.clip_frames(out), media.colour_tags(out)))
        return out

    monkeypatch.setattr(interpolate, "retime", retime)
    with FakeComfy() as fake:
        use(film, fake.url)
        out, edl = _cut(film, narration=False, smooth=smooth)
        assert fake.graphs
    assert made == [(96, 96, tags)]  # in the take's own colour tags
    assert media.clip_frames(out) == edl["frames"] == 96 and media.colour_tags(out) == media.colour_tags(plain)
    want = np.interp(np.arange(96) * 47 / 95, np.arange(48), _lumas(plain))
    off = np.array(_lumas(out)) - want
    assert np.abs(off).max() < 1.5 and abs(float(off.mean())) < 0.3  # in-betweens are dithered to their level
