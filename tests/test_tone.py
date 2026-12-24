"""Exact colour through the cut, the light step at a cut and the free tone match (tone.py, "edit": {"tone": ...})."""
import json
import subprocess

import numpy as np
import pytest
from helpers import make_clip, make_color_clip

from story_shorts import look_light, media, tone
from story_shorts.cli import main
from story_shorts.edit_ops import check_tone, curve_points, tone_at_join
from story_shorts.project import ProjectError

pytestmark = pytest.mark.ffmpeg

SRGB = "iec61966-2-1"  # the transfer providers' takes carry
PANELS = ("0xc86428", "0x289696", "0x8c50a0", "0x808080")  # flat colours well inside every gamut


def _run(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, capture_output=True)


def _panels(path, matrix="bt709", colors=PANELS, seconds=2.0):
    """Flat colour panels side by side, written in `matrix` and tagged so, with a tone for sound."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = []
    for c in colors:
        cmd += ["-f", "lavfi", "-i", f"color=c={c}:size=80x180:rate=24:duration={seconds}"]
    graph = "".join(f"[{i}:v]" for i in range(len(colors))) + f"hstack=inputs={len(colors)},format=rgb24,"
    tags = {"matrix": matrix, "range": "tv", "primaries": "bt709", "transfer": SRGB}
    _run(*cmd, "-f", "lavfi", "-i", f"sine=duration={seconds}", "-filter_complex",
         graph + media.encode_filter(tags) + "[v]", "-map", "[v]", "-map", f"{len(colors)}:a", "-c:v", "libx264",
         "-crf", "12", "-c:a", "aac", path)
    return path


def _picture(path, lift=0, cast=(0, 0), seconds=2.0, audio=True):
    """A muted-colour test pattern, its luma raised by `lift` levels and its chroma moved by `cast` (u, v)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=24:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=duration={seconds}", "-c:a", "aac"]
    _run(*cmd, "-vf", f"format=yuv420p,lutyuv=y=val*0.5+50+{lift}:u=(val-128)*0.3+128+{cast[0]}"
         f":v=(val-128)*0.3+128+{cast[1]}", "-c:v", "libx264", path)
    return path


def _film(root, shots, edits=None, scenes=None):
    """One kept take each for `shots` ({id: a clip maker taking the path}); returns nothing."""
    spec = {"shots": [{"id": s, "scene": (scenes or {}).get(s, "A"),
                       **({"edit": edits[s]} if edits and s in edits else {})} for s in shots]}
    (root / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    for sid, make in shots.items():
        (root / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 2s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | |\n",
            encoding="utf-8")
        if make:
            make(root / "06_generations" / f"{sid}_T01_360p.mp4")


def _set_edit(root, sid, edit):
    f = root / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    for s in spec["shots"]:
        if s["id"] == sid:
            s["edit"] = edit
    f.write_text(json.dumps(spec), encoding="utf-8")


def _cut(root, name="t", **kw):
    from story_shorts.cut import build_cut

    out = build_cut(root, root / "07_edit" / f"{name}.mp4", **kw)
    return out, json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))


def _decode(path, pix_fmt="rgb24"):
    w, h = media.clip_size(path)
    raw = subprocess.run(media.decode_args(path, pix_fmt=pix_fmt), capture_output=True, check=True,
                         stdin=subprocess.DEVNULL).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(int)


def _planes(path):
    """Every frame as the file stores it (yuv420p), one row per frame."""
    w, h = media.clip_size(path)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, w * h * 3 // 2).astype(int)


def _steps(path, rows):
    """{cut: step} measured on the built cut's own frames."""
    stats = look_light.frame_stats(look_light.read_small(path))
    out = {}
    for a, b in zip(rows, rows[1:]):
        n = b["start_frame"]
        out[f"{a['id']}>{b['id']}"] = look_light.step(stats[max(n - 24, a["start_frame"]):n], stats[n:n + 24])
    return out


# ---- exact colour ----

@pytest.mark.parametrize("smooth", [True, False])
def test_a_clip_through_cut_keeps_its_mean_luma(film, smooth):
    _film(film, {"S01": _panels, "S02": _panels}, scenes={"S02": "B"})
    out, _ = _cut(film, smooth=smooth)
    for first, sid in ((0, "S01"), (48, "S02")):
        take = media.mean_luma(film / "06_generations" / f"{sid}_T01_360p.mp4")
        assert media.mean_luma(out, frames=range(first, first + 48)) == pytest.approx(take, abs=0.3)
    assert media.colour_tags(out) == {"matrix": "bt709", "range": "tv", "primaries": "bt709", "transfer": SRGB}
    assert media.clip_frames(out) == 96


@pytest.mark.parametrize("smooth", [True, False])
def test_takes_of_different_matrices_in_one_cut_each_keep_their_colour(film, smooth):
    _film(film, {"S01": _panels, "S02": lambda p: _panels(p, "smpte170m")}, scenes={"S02": "B"})
    takes = [film / "06_generations" / f"{sid}_T01_360p.mp4" for sid in ("S01", "S02")]
    assert [media.colour_tags(t)["matrix"] for t in takes] == ["bt709", "smpte170m"]
    out, _ = _cut(film, smooth=smooth)
    cut = _decode(out)
    for first, take in zip((0, 48), takes):  # the middle of each flat panel, in RGB, as each file says to read it
        want, got = _decode(take)[24, 90], cut[first + 24, 90]
        assert np.abs(want[40::80] - got[40::80]).max() <= 2, (take.name, want[40::80], got[40::80])
    assert media.colour_tags(out)["matrix"] == "bt709"


def test_the_shots_are_frame_exact_after_they_are_joined(film):
    _film(film, {s: _picture for s in ("S01", "S02", "S03")})
    (film / "05_prompts" / "S02.md").write_text(
        "# S02 · 2s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | trim 0.04s |\n",
        encoding="utf-8")  # a one-frame shot between two others
    out, edl = _cut(film)
    assert media.clip_frames(out) == edl["frames"] == 97 and len(_planes(out)) == 97
    pts = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of",
                          "csv=p=0", str(out)], capture_output=True, text=True, check=True).stdout.split()
    assert sorted(round(float(t.strip(",")) * 24) for t in pts) == list(range(97))


# ---- the step at a cut ----

def _checked(root, shots, **kw):
    from story_shorts.check_cuts import check_cuts

    _film(root, shots, **kw)
    out, _ = _cut(root, smooth=False)
    return json.loads((check_cuts(root, out) / "report.json").read_text(encoding="utf-8"))


def _grey(colors):
    return lambda path: make_color_clip(path, colors, seconds=2.0)


def test_a_same_scene_cut_of_8_6_is_flagged_with_the_line_that_fixes_it(film, capsys):
    data = _checked(film, {"S01": _grey("0x606060"), "S02": _grey("0x757575")})
    (cut,) = data["cuts"]
    assert cut["dL"] == pytest.approx(8.6, abs=0.4) and cut["dp95"] == pytest.approx(cut["dL"], abs=0.2)
    (flag,) = data["flags"]
    assert (flag["category"], flag["severity"]) == ("light", "high")
    assert 'add "tone": "match_prev" to S02\'s "edit" in 05_prompts/shots.json' in flag["text"]
    printed = capsys.readouterr().out
    assert f"dL {cut['dL']:+5.1f} p95 {cut['dp95']:+5.1f}" in printed


def test_the_step_is_over_a_second_each_side_and_the_films_own_limits_apply(film):
    # the last quarter of S01 is 8.6 L* brighter: a single-frame comparison would flag it, the last second does not
    data = _checked(film, {"S01": _grey(["0x606060"] * 7 + ["0x757575"]), "S02": _grey("0x606060")})
    assert data["cuts"][0]["dL"] == pytest.approx(-2.1, abs=0.3) and data["flags"] == []
    cfg = film / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("# light_step_medium = 4", "light_step_medium = 1.5")
                   .replace("# light_step_high = 8", "light_step_high = 30"), encoding="utf-8")
    from story_shorts.check_cuts import check_cuts

    data = json.loads((check_cuts(film, film / "07_edit" / "t.mp4") / "report.json").read_text(encoding="utf-8"))
    assert [f["severity"] for f in data["flags"]] == ["medium"] and data["look_limits"]["light_step_medium"] == 1.5


def _row(sid, tone_value=None):
    return {"id": sid, **({"edit": {"tone": tone_value}} if tone_value else {})}


def _joins(rows, steps):
    return [{"a": a, "b": b, "dL": d, "same_scene": True, "planned": None} for a, b, d in zip(rows, rows[1:], steps)]


def test_the_suggested_tone_line_fits_the_shot_that_is_odd():
    plain = [_row("S01"), _row("S02"), _row("S03")]
    assert '"tone": "match_prev" to S02' in look_light.tone_fix(_joins(plain, [9, 0]), 0, 4)
    for k in (0, 1):  # S02 jumps out of both neighbours: one line matches both its cuts
        assert '"tone": "match_both" to S02' in look_light.tone_fix(_joins(plain, [9, -9]), k, 4)
    kept = [_row("S01"), _row("S02", "match_prev"), _row("S03")]  # S02 already matches S01: keep that
    assert '"tone": "match_both" to S02' in look_light.tone_fix(_joins(kept, [0, -9]), 1, 4)
    done = [_row("S01"), _row("S02", "match_both")]
    assert "does not close" in look_light.tone_fix(_joins(done, [9]), 0, 4)


# ---- the tone match ----

def _eight(film, lift=18, edits=None, **kw):
    """S01, S02, S03 of one scene, S02 about 8 L* brighter than its neighbours."""
    _film(film, {"S01": _picture, "S02": lambda p: _picture(p, lift, **kw), "S03": _picture}, edits=edits)


def test_match_prev_closes_an_8_step_and_leaves_the_other_shots_as_they_were(film):
    _eight(film)
    takes = {p: p.read_bytes() for p in (film / "06_generations").glob("*.mp4")}
    plain, before = _cut(film, "plain")
    assert _steps(plain, before["shots"])["S01>S02"]["dL"] == pytest.approx(8, abs=0.5)
    _set_edit(film, "S02", {"tone": "match_prev"})
    toned, after = _cut(film, "toned")
    assert abs(_steps(toned, after["shots"])["S01>S02"]["dL"]) < 1
    a, b = _planes(plain), _planes(toned)
    assert np.array_equal(a[:48], b[:48]) and np.array_equal(a[96:], b[96:])  # S01 and S03, to the last bit
    assert not np.array_equal(a[48:96], b[48:96])
    assert np.abs(a[95] - b[95]).mean() < 1.0  # the end of S02 eases back to its own level
    record = after["shots"][1]["tone"]
    assert record["mode"] == "match_prev" and record["step_in"]["with"] == "S01"
    assert record["step_in"]["before"] == pytest.approx(8, abs=0.5) and abs(record["step_in"]["after"]) < 1
    assert record["step_out"]["with"] == "S03" and record["step_out"]["before"] == pytest.approx(-8, abs=0.5)
    assert "tone" not in after["shots"][0] and after["shots"][1]["edit"] == {"tone": "match_prev"}
    assert {p: p.read_bytes() for p in takes} == takes  # the takes themselves are never written


@pytest.mark.parametrize("mode,closed", [("match_next", ["S02>S03"]), ("match_both", ["S01>S02", "S02>S03"])])
def test_match_next_and_match_both(film, mode, closed):
    _eight(film, edits={"S02": {"tone": mode}})
    takes = {p: p.read_bytes() for p in (film / "06_generations").glob("*.mp4")}
    out, edl = _cut(film)
    steps = _steps(out, edl["shots"])
    for cut in ("S01>S02", "S02>S03"):
        assert (abs(steps[cut]["dL"]) < 1) == (cut in closed), (cut, steps[cut])
    assert {p: p.read_bytes() for p in takes} == takes


def test_match_prev_closes_a_colour_step_too(film):
    _film(film, {"S01": lambda p: _picture(p, cast=(-8, 8)), "S02": lambda p: _picture(p, 18)},
          edits={"S02": {"tone": "match_prev"}})
    out, edl = _cut(film)
    step = _steps(out, edl["shots"])["S01>S02"]
    assert abs(step["dL"]) < 1 and step["chroma"] < 1.5, step


def test_match_next_is_measured_with_the_next_shots_own_curve(film):
    _film(film, {"S01": _picture, "S02": _picture}, edits={"S01": {"tone": "match_next"},
                                                           "S02": {"tone": {"curve": [[50, 62]]}}})
    out, edl = _cut(film)
    assert abs(_steps(out, edl["shots"])["S01>S02"]["dL"]) < 1
    assert edl["shots"][1]["tone"]["mode"] == "curve" and edl["shots"][0]["tone"]["step_out"]["before"] == 0


def test_a_tone_with_no_neighbour_warns_and_leaves_the_shot(film, capsys):
    _film(film, {"S01": _picture, "S02": _picture}, edits={"S01": {"tone": "match_prev"}, "S02": {"tone": "match_next"}})
    out, _ = _cut(film)
    printed = capsys.readouterr().out
    assert "warn  S01: tone match_prev has no shot before it" in printed
    assert "warn  S02: tone match_next has no shot after it" in printed
    assert media.clip_frames(out) == 96


def test_cut_prints_the_step_before_and_after(film, monkeypatch, capsys):
    _eight(film, edits={"S02": {"tone": "match_both"}})
    monkeypatch.chdir(film)
    assert main(["cut"]) == 0
    printed = capsys.readouterr().out
    assert "S02 tone match_both: step from S01 +" in printed and "; step to S03 -" in printed


def test_a_tone_on_a_chained_cut_replaces_the_colour_shift_of_the_ease(film):
    _film(film, {"S01": lambda p: make_clip(p, seconds=1.0, size=(720, 1280)), "S02": None})
    last = media.last_frame(film / "06_generations" / "S01_T01_360p.mp4", film / "last.png")
    # S02 opens on S01's last frame 2.5 % closer, as Omni does to a chained shot, and a little brighter
    _run("-loop", "1", "-i", last, "-t", "1", "-r", "24", "-vf", "scale=738:1312,crop=720:1280,eq=brightness=0.02,"
         "format=yuv420p", "-c:v", "libx264", film / "06_generations" / "S02_T01_360p.mp4")
    _, edl = _cut(film, "plain")
    assert any(edl["shots"][0]["eased_into_next"]["lab_shift"])
    _set_edit(film, "S02", {"tone": "match_prev"})
    _, edl = _cut(film, "toned")
    assert edl["shots"][0]["eased_into_next"]["lab_shift"] == [0, 0, 0]
    assert edl["shots"][0]["eased_into_next"]["zoom_pct"] > 1


def test_a_tone_does_not_stop_a_chained_cut_from_being_found(film):
    """A curve moves the picture far enough that the two frames would no longer look like one: the cut is told from the
    takes' own pictures, so its zoom ease stays."""
    _film(film, {"S01": lambda p: make_clip(p, seconds=1.0, size=(720, 1280)), "S02": None})
    last = media.last_frame(film / "06_generations" / "S01_T01_360p.mp4", film / "last.png")
    _run("-loop", "1", "-i", last, "-t", "1", "-r", "24", "-vf", "scale=738:1312,crop=720:1280,format=yuv420p",
         "-c:v", "libx264", film / "06_generations" / "S02_T01_360p.mp4")
    _, edl = _cut(film, "plain")
    zoom = edl["shots"][0]["eased_into_next"]["zoom_pct"]
    _set_edit(film, "S01", {"tone": {"curve": [[50, 80]]}})
    _, edl = _cut(film, "toned")
    assert edl["shots"][0]["eased_into_next"]["zoom_pct"] == zoom > 1


def test_tone_at_join():
    on = lambda t: {"edit": {"tone": t}}
    assert not tone_at_join({}, {}) and not tone_at_join(on("match_prev"), on("match_next"))
    for a, b in ((on("match_next"), {}), (on("match_both"), {}), ({}, on("match_prev")), ({}, on("match_both")),
                 (on({"curve": [[50, 60]]}), {}), ({}, on({"curve": [[50, 60]]}))):
        assert tone_at_join(a, b), (a, b)


def test_a_bad_tone_is_refused_naming_the_shot(film):
    from story_shorts.cut import edit_list

    for bad in ("match", ["match_prev"], {"curve": []}, {"curve": [[50, 60], [40, 70]]}, {"curve": [[20, 60], [50, 40]]},
                {"curve": [[0, 0], [50, 120]]}, {"curve": [[50]]}, {"curve": [[50, 50]], "x": 1}):
        _film(film, {"S01": None}, edits={"S01": {"tone": bad}})
        with pytest.raises(ProjectError, match=r'shots.json: S01: "tone"'):
            edit_list(film)
    check_tone("match_next", "x")
    assert curve_points([[50, 60]]) == ([0, 50, 100], [0, 60, 100])
    assert curve_points([[0, 5], [100, 90]]) == ([0, 100], [5, 90])


def _flat(bgr, n=30):
    return np.full((n, 36, 64, 3), bgr, np.uint8)


def test_blacks_and_warm_colours_are_protected():
    frames = _flat((150, 150, 150))
    frames[:, :12] = (8, 8, 8)  # a black band
    frames[:, 24:] = (90, 130, 190)  # a skin-like warm patch
    before = frames.copy()
    target = look_light.frame_stats(frames)[0] + [-8, -8, -3, -6]  # darker and bluer
    tone.match(frames, target, target)
    assert np.abs(frames[:, :12].astype(int) - before[:, :12]).max() <= 1
    lab = lambda f: look_light.frame_stats([f])[0]
    warm_before, warm_after = lab(before[0, 24:]), lab(frames[0, 24:])
    grey_before, grey_after = lab(before[0, 12:24]), lab(frames[0, 12:24])
    assert np.hypot(*(warm_after - warm_before)[2:]) < 1.0 < np.hypot(*(grey_after - grey_before)[2:])  # skin hue holds
    assert grey_after[0] - grey_before[0] < warm_after[0] - warm_before[0] < 0  # and takes less of the darkening
    assert look_light.frame_stats(frames)[0][0] == pytest.approx(target[0], abs=0.5)  # the frame's mean still lands


@pytest.mark.parametrize("grey", [0, 4, 60, 128, 250, 255])
def test_a_flat_or_black_picture_can_be_matched(grey):
    frames = _flat((grey,) * 3, n=3)
    target = look_light.frame_stats(frames)[0] + [6, 6, 0, 0]
    tone.match(frames, target, target)
    got = look_light.frame_stats(frames)[0][0]
    if grey <= 4:
        assert frames.max() == grey  # nothing above the black level: left alone
    elif grey < 250:
        assert got == pytest.approx(target[0], abs=0.6)
    else:
        assert got >= look_light.frame_stats(_flat((grey,) * 3))[0][0] - 0.1


def test_the_correction_runs_from_one_end_to_the_other_and_keeps_the_shots_own_changes():
    frames = _flat((100, 100, 100), n=96)
    frames[40:56] = (170, 170, 170)  # a light that comes on inside the shot
    own = look_light.frame_stats(frames)[:, 0]
    target = look_light.frame_stats(frames)[0] + [6, 6, 0, 0]
    tone.match(frames, target, None)
    moved = look_light.frame_stats(frames)[:, 0] - own
    assert moved[0] == pytest.approx(6, abs=0.5) and moved[-1] == 0
    assert np.all(np.diff(moved[:40]) <= 0.3) and np.abs(np.diff(moved[:40])).max() < 0.6  # a gentle ramp, no flicker
    assert look_light.frame_stats(frames)[48, 0] - look_light.frame_stats(frames)[20, 0] > 15  # the light still comes on


# ---- export ----

def test_export_warns_about_an_unplanned_step_above_the_high_limit(film, monkeypatch, capsys):
    _eight(film, lift=24)  # about 11 L*
    _cut(film, "roughcut_v1", smooth=False)
    monkeypatch.chdir(film)
    assert main(["export", "--no-captions"]) == 0
    printed = capsys.readouterr().out
    assert "warn  unplanned light step of +" in printed and "at S01>S02 (2.00s)" in printed
    assert '"tone": "match_both" to S02' in printed and "at S02>S03" in printed
    _set_edit(film, "S02", {"tone": "match_both"})
    _cut(film, "roughcut_v2")
    assert main(["export", "--no-captions"]) == 0
    assert "light step" not in capsys.readouterr().out


def test_export_says_nothing_about_a_medium_or_a_planned_step(film):
    from story_shorts.export import light_step_warnings

    _film(film, {"S01": _grey("0x606060"), "S02": _grey("0x6c6c6c")})  # about 5 L*
    out, _ = _cut(film, smooth=False)
    assert light_step_warnings(film, out) == []
    _film(film, {"S01": _grey("0x404040"), "S02": _grey("0x909090")})
    out, _ = _cut(film, "u", smooth=False)
    assert len(light_step_warnings(film, out)) == 1
    refs = {"LIGHT_DAY": "@02_references/locations/a/location.md#Day",
            "LIGHT_DUSK": "@02_references/locations/a/location.md#Dusk"}
    (film / "02_references" / "refs.json").write_text(json.dumps({"variables": refs}), encoding="utf-8")
    f = film / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    spec["shots"][0]["lighting"], spec["shots"][1]["lighting"] = "{LIGHT_DAY}", "{LIGHT_DUSK}"
    f.write_text(json.dumps(spec), encoding="utf-8")
    assert light_step_warnings(film, out) == []
