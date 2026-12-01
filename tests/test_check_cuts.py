import json

import pytest
from fakes import FakeReviewer
from helpers import make_clip

from conftest import spend_lines
from story_shorts.project import ProjectError

pytestmark = pytest.mark.ffmpeg

BRIEF = "Mira finds an old brass compass in the attic.\nIt is raining.\n\n## Beats\n\n1. Not part of the summary.\n"


def _build(root, shots=(("S01", "A"), ("S02", "B"))):
    from story_shorts.cut import build_cut

    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [{"id": s, "scene": sc} for s, sc in shots]}), encoding="utf-8")
    for sid, _ in shots:
        (root / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 1s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | |\n",
            encoding="utf-8")
        make_clip(root / "06_generations" / f"{sid}_T01_360p.mp4", seconds=1.0)
    return build_cut(root, root / "07_edit" / "t.mp4", smooth=False)


def test_story_summary_from_brief(film):
    from story_shorts.check_cuts import story_summary

    (film / "01_story").mkdir(exist_ok=True)
    (film / "01_story" / "brief.md").write_text(BRIEF, encoding="utf-8")
    assert story_summary(film) == "Mira finds an old brass compass in the attic. It is raining."
    (film / "01_story" / "brief.md").write_text("word " * 400 + "\n## X\nno", encoding="utf-8")
    assert len(story_summary(film)) <= 600
    (film / "01_story" / "brief.md").unlink()
    assert story_summary(film) == ""


def test_requires_edl(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    out.with_suffix(".edl.json").unlink()
    with pytest.raises(ProjectError, match="was not built with story-shorts cut"):
        check_cuts(film, out)


def test_local_report_per_cut(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    folder = check_cuts(film, out)
    assert folder == film / "qc" / "cuts" / "t"
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert len(data["cuts"]) == 1 and len(data["shots"]) == 2
    cut = data["cuts"][0]
    assert cut["cut"] == "S01>S02" and cut["frame"] == 24 and cut["same_scene"] is False and cut["move"] is None
    assert "level_jump_db" in cut and "click" in cut
    assert (folder / "report.md").is_file() and (folder / "cut_S01_S02.png").is_file()
    assert (folder / "sheet_1.jpg").is_file()
    assert spend_lines(film) == []


def test_edl_mismatch(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    edl = out.with_suffix(".edl.json")
    d = json.loads(edl.read_text(encoding="utf-8"))
    d["shots"][1]["frames"] += 5
    edl.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ProjectError, match="does not match its edit list"):
        check_cuts(film, out)


def test_camera_move_uses_frame_size():
    import numpy as np

    from story_shorts.check_cuts import camera_move

    rng = np.random.default_rng(1)
    a = (rng.random((200, 120, 3)) * 255).astype(np.uint8)
    mv = camera_move(a, a.copy())
    assert mv and abs(mv["dx_px"]) < 0.5 and abs(mv["scale_pct"]) < 0.5


def test_listen_uses_brief_and_records_spend(film):
    from story_shorts.check_cuts import check_cuts

    (film / "01_story").mkdir(exist_ok=True)
    (film / "01_story" / "brief.md").write_text(BRIEF, encoding="utf-8")
    out = _build(film)
    rev = FakeReviewer({"shots": [{"id": "S01", "heard": "wind", "music": True, "voices": "none",
                                   "matches_intent": "no", "cut_in": "smooth", "problems": ["music"]}],
                        "overall": "ok"})
    folder = check_cuts(film, out, listen=True, reviewer=rev)
    assert len(rev.calls) == 1
    images, prompt = rev.calls[0]
    assert "Mira finds an old brass compass in the attic." in prompt and "S01" in prompt
    assert "Not part of the summary" not in prompt and "2.00 seconds" in prompt
    assert len(images) == 1
    lines = spend_lines(film)
    assert len(lines) == 1 and lines[0]["command"] == "check-cuts" and lines[0]["usd"] == 0.01
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert data["listen"]["overall"] == "ok" and data["flags"]


def test_failed_listen_still_writes_local_report(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    folder = check_cuts(film, out, listen=True, reviewer=FakeReviewer(RuntimeError("boom")))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert "boom" in data["listen_error"] and len(data["cuts"]) == 1
    assert spend_lines(film) == []


def test_listen_failure_billed_is_recorded(film):
    from story_shorts.check_cuts import check_cuts
    from story_shorts.review import ReviewFailed

    out = _build(film)
    check_cuts(film, out, listen=True, reviewer=FakeReviewer(ReviewFailed("bad json", billed=True)))
    assert len(spend_lines(film)) == 1


def test_cli_registered(film, monkeypatch, capsys):
    from story_shorts.cli import main

    out = _build(film)
    monkeypatch.chdir(film)
    assert main(["check-cuts", str(out)]) == 0
    assert "S01>S02" in capsys.readouterr().out


def test_label_bar_scales_with_frame_height():
    import numpy as np

    from story_shorts.check_cuts import label

    small = label(np.full((640, 360, 3), 255, np.uint8), "S01 last")
    assert (small[26, -3] == 0).all() and (small[28, -3] == 255).all()
    big = label(np.full((1280, 720, 3), 255, np.uint8), "S01 last")
    assert (big[50, -3] == 0).all() and (big[56, -3] == 255).all()


def test_unicode_space_path(tmp_path, monkeypatch):
    from story_shorts.cli import main
    from story_shorts.init import init_project

    root = tmp_path / "My Films" / "ショート Á"
    init_project(root, title="Test Film")
    _build(root)
    monkeypatch.chdir(root)
    assert main(["check-cuts", "07_edit/t.mp4"]) == 0
    folder = root / "qc" / "cuts" / "t"
    assert (folder / "S01_last.png").is_file() and (folder / "cut_S01_S02.png").is_file()
    assert (folder / "sheet_1.jpg").is_file()


def test_dry_run(film, monkeypatch, capsys):
    from story_shorts.cli import main

    out = _build(film)
    (film / ".env").unlink()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.chdir(film)
    assert main(["check-cuts", str(out), "--listen", "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "t.mp4" in text and "Estimate" in text and "Total US$0.01" in text
    assert main(["check-cuts", str(out), "--dry-run"]) == 0
    assert "nothing paid" in capsys.readouterr().out
    assert not (film / "qc" / "cuts" / "t").exists() and spend_lines(film) == []


# --- check-cuts --blind -----------------------------------------------------------------------------

MARKER = "Mira finds an old brass compass in the attic."
BLIND_REPLY = {"retelling": "A girl opens a trunk and a cat jumps out.",
               "confusing": [{"time_s": 1.5, "kind": "who", "what": "who is the cat"},
                             {"time_s": 3.0, "kind": "sound", "what": "a click with no visible cause"}],
               "ending_understood": "partly"}


def _export(film, seconds=4.0, name="film_v1.mp4"):
    return make_clip(film / "08_exports" / name, seconds=seconds)


def test_mime_types():
    from story_shorts.review import _mime

    assert _mime(b"\x00\x00\x00\x18ftypmp42rest") == "video/mp4"
    assert _mime(b"\xff\xd8\xff\xe0abcdefgh") == "image/jpeg"
    assert _mime(b"ID3\x04\x00\x00\x00\x00\x00\x00") == "audio/mp3"
    assert _mime(b"\xff\xfb\x90\x00abcdefgh") == "audio/mp3"


def test_blind_sends_video_with_no_script(film, tmp_path):
    import subprocess

    from story_shorts.check_cuts import check_cuts

    (film / "01_story").mkdir(exist_ok=True)
    (film / "01_story" / "brief.md").write_text(BRIEF, encoding="utf-8")
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": [{"id": "S77", "scene": "A"}]}), encoding="utf-8")
    (film / "production.md").write_text("Intended sound: PRODUCTION-MARKER\n", encoding="utf-8")
    out = _export(film)
    assert not out.with_suffix(".edl.json").exists()
    rev = FakeReviewer(BLIND_REPLY)
    folder = check_cuts(film, out, blind=True, reviewer=rev)
    assert folder == film / "qc" / "cuts" / "film_v1_blind"
    assert len(rev.calls) == 1
    images, prompt = rev.calls[0]
    assert len(images) == 1 and images[0][4:8] == b"ftyp"
    for banned in ("Mira", "compass", "S77", "S01", "Intended sound", "PRODUCTION-MARKER", "Not part of the summary", "brief"):
        assert banned not in prompt
    assert "4 seconds" in prompt
    sent = tmp_path / "sent.mp4"
    sent.write_bytes(images[0])
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,height", "-of", "csv=p=0", str(sent)],
                           capture_output=True, text=True).stdout
    assert "audio" in probe
    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height", "-of",
                           "csv=p=0", str(sent)], capture_output=True, text=True).stdout.strip().split(",")
    assert min(int(size[0]), int(size[1])) == 360  # the short side, whatever the shape
    lines = spend_lines(film)
    assert len(lines) == 1 and lines[0]["command"] == "check-cuts" and lines[0]["usd"] == 0.01


def test_blind_flags_and_report(film):
    from story_shorts.check_cuts import check_cuts

    folder = check_cuts(film, _export(film), blind=True, reviewer=FakeReviewer(BLIND_REPLY))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert data["blind"]["retelling"].startswith("A girl opens a trunk")
    assert [(f["category"], f["severity"], f["at"]) for f in data["flags"]] == [("story", "medium", 1.5), ("story", "medium", 3.0)]
    assert all("unconfirmed" in f["text"] for f in data["flags"])
    md = (folder / "report.md").read_text(encoding="utf-8")
    assert "A girl opens a trunk" in md and "Unconfirmed" in md


def test_blind_failure_and_limits(film, capsys):
    from story_shorts import check_cuts as cc
    from story_shorts.review import ReviewFailed

    out = _export(film)
    folder = cc.check_cuts(film, out, blind=True, reviewer=FakeReviewer(RuntimeError("boom")))
    assert "boom" in json.loads((folder / "report.json").read_text(encoding="utf-8"))["blind_error"]
    assert capsys.readouterr().out.count("blind watch failed") == 1
    assert spend_lines(film) == []
    cc.check_cuts(film, out, blind=True, reviewer=FakeReviewer(ReviewFailed("bad json", billed=True)))
    assert len(spend_lines(film)) == 1
    rev = FakeReviewer(BLIND_REPLY)
    long = _export(film, seconds=3.0, name="long.mp4")
    cc.BLIND_MAX_SECONDS = 2
    try:
        with pytest.raises(ProjectError, match="at most 2 s"):
            cc.check_cuts(film, long, blind=True, reviewer=rev)
    finally:
        cc.BLIND_MAX_SECONDS = 180
    cc.BLIND_MAX_BYTES = 100
    try:
        with pytest.raises(ProjectError, match="Nothing was paid"):
            cc.check_cuts(film, long, blind=True, reviewer=rev)
    finally:
        cc.BLIND_MAX_BYTES = 15 * 1024 * 1024
    assert rev.calls == [] and len(spend_lines(film)) == 1


def test_blind_cli(film, monkeypatch, capsys):
    from story_shorts.cli import main

    monkeypatch.chdir(film)
    out = _export(film)
    with pytest.raises(SystemExit):
        main(["check-cuts", str(out), "--blind", "--listen"])
    assert main(["check-cuts", "08_exports/missing.mp4", "--blind"]) != 0
    assert "no such cut" in capsys.readouterr().err
    assert main(["check-cuts", str(out), "--blind", "--dry-run"]) == 0
    assert "Estimate (not a quote)" in capsys.readouterr().out
    assert main(["check-cuts", str(out)]) != 0
    assert "no edit list" in capsys.readouterr().err


# ---- sound onsets (#16) ----

def _thumps(seconds, times, base_db=-50.0, level_db=-20.0, length=0.1):
    import numpy as np

    sr = 48000
    t = np.arange(int(seconds * sr)) / sr
    x = 10 ** (base_db / 20) * np.sin(2 * np.pi * 200 * t)
    for at in times:
        m = (t >= at) & (t < at + length)
        x[m] += 10 ** (level_db / 20) * np.sin(2 * np.pi * 300 * t[m])
    return x.astype(np.float32)


def test_sound_onsets_finds_thumps_at_their_times():
    from story_shorts.check_cuts import sound_onsets

    found, left_out, left_under = sound_onsets(_thumps(6.0, [2.0, 4.0]), [])
    assert left_out == 0 and left_under == 0 and len(found) == 2
    assert [round(o["time_s"], 1) for o in found] == [2.0, 4.0]
    assert all(o["rise_db"] >= 12 and not o["under_narration"] for o in found)
    assert {"time_s", "level_db", "rise_db", "under_narration"} <= set(found[0])


def test_sound_onsets_ignores_steady_sound_slow_swells_and_start():
    import numpy as np
    from story_shorts.check_cuts import sound_onsets

    t = np.arange(48000 * 4) / 48000
    steady = (0.125 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)  # about -18 dBFS from t=0
    swell = (np.minimum(t / 2.0, 1.0) * 0.125 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    assert sound_onsets(steady, []) == ([], 0, 0)
    assert sound_onsets(swell, []) == ([], 0, 0)


def test_sound_onsets_under_narration_marked():
    from story_shorts.check_cuts import sound_onsets

    found, _, _ = sound_onsets(_thumps(6.0, [2.0, 4.5]), [(4.0, 5.0)])
    assert [(round(o["time_s"], 1), o["under_narration"]) for o in found] == [(2.0, False), (4.5, True)]


def test_sound_onsets_cap_and_spacing():
    from story_shorts.check_cuts import ONSET_LIMIT, sound_onsets

    crowded, _, _ = sound_onsets(_thumps(6.0, [1.0 + 0.1 * i for i in range(40)], length=0.03), [])
    assert all(b["time_s"] - a["time_s"] >= 0.25 for a, b in zip(crowded, crowded[1:]))
    many = [1.0 + 0.4 * i for i in range(20)]
    found, left_out, left_under = sound_onsets(_thumps(10.0, many), [])
    assert ONSET_LIMIT == 16 and len(found) == 16 and left_out == 4 and left_under == 0
    assert [o["time_s"] for o in found] == sorted(o["time_s"] for o in found)


def test_narration_onsets_do_not_crowd_out_a_thump_outside_it():
    from story_shorts.check_cuts import sound_onsets

    lines = [1.0 + 2.0 * i for i in range(20)]  # 20 loud phrase starts, each inside its own span
    spans = [(t - 0.1, t + 1.0) for t in lines]
    thumps = [lines[3] + 1.4, lines[9] + 1.4]  # two weaker hits between the lines
    audio = _thumps(45.0, lines, level_db=-10.0)
    audio += (_thumps(45.0, thumps, level_db=-25.0) - _thumps(45.0, [])).astype(audio.dtype)
    found, left_out, left_under = sound_onsets(audio, spans)
    outside = [o["time_s"] for o in found if not o["under_narration"]]
    assert [round(t, 1) for t in outside] == [round(t, 1) for t in thumps]
    assert len(found) == 16 and left_out == 0 and left_under == 20 - 14


def test_an_onset_at_the_start_of_a_narration_line_is_under_it():
    from story_shorts.check_cuts import sound_onsets

    found, _, _ = sound_onsets(_thumps(6.0, [2.0], level_db=-10.0), [(2.004, 4.0)])  # the line starts inside the 20 ms window
    assert [o["under_narration"] for o in found] == [True]


def test_the_report_says_how_many_onsets_were_left_out(film, monkeypatch, capsys):
    from story_shorts import check_cuts as mod

    monkeypatch.setattr(mod, "ONSET_LIMIT", 0)
    folder = mod.check_cuts(film, _burst_cut(film))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert data["sound_onsets"] == []
    assert any("1 more onset(s) left out (1 not under narration, 0 under narration)" in n for n in data["notes"])


def test_the_report_names_onsets_left_out_that_were_under_narration(film, monkeypatch):
    from story_shorts import check_cuts as mod

    monkeypatch.setattr(mod, "sound_onsets", lambda audio, spans: ([], 0, 3))
    folder = mod.check_cuts(film, _burst_cut(film))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert any("3 more onset(s) left out (0 not under narration, 3 under narration)" in n for n in data["notes"])
    assert "3 more onset(s) left out" in (folder / "report.md").read_text(encoding="utf-8")


def _burst_cut(film):
    from story_shorts.cut import build_cut

    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [{"id": "S01", "scene": "A"}, {"id": "S02", "scene": "B"}]}), encoding="utf-8")
    quiet = "0.001*sin(2*PI*200*t)"
    burst = "0.001*sin(2*PI*200*t)+0.3*sin(2*PI*300*t)*between(t,1.0,1.15)"
    for sid, expr in (("S01", quiet), ("S02", burst)):
        (film / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 1s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | |\n",
            encoding="utf-8")
        make_clip(film / "06_generations" / f"{sid}_T01_360p.mp4", seconds=2.0, audio_expr=expr)
    return build_cut(film, film / "07_edit" / "t.mp4", smooth=False)


def test_report_lists_onsets_with_stills(film):
    from story_shorts.check_cuts import check_cuts

    folder = check_cuts(film, _burst_cut(film))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    on = data["sound_onsets"]
    assert len(on) == 1 and on[0]["shot"] == "S02" and abs(on[0]["time_s"] - 3.0) < 0.05
    assert on[0]["under_narration"] is False and on[0]["still"].endswith(".png")
    assert (film / on[0]["still"]).is_file() and (folder / "report.md").read_text(encoding="utf-8").count("onset") >= 1
    assert data.get("flags", []) == [] or all(f["category"] != "sound" for f in data["flags"])
    assert spend_lines(film) == []


def test_no_onsets_on_quiet_cut(film):
    from story_shorts.check_cuts import check_cuts

    folder = check_cuts(film, _build(film))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert data["sound_onsets"] == [] and not list(folder.glob("onset_*.png"))
