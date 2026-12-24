import json
import subprocess
from pathlib import Path

import pytest
from fakes import FakeReviewer
from helpers import make_clip, make_color_clip

from conftest import spend_lines
from story_shorts.project import ProjectError

pytestmark = pytest.mark.ffmpeg

BRIEF = "Mira finds an old brass compass in the attic.\nIt is raining.\n\n## Beats\n\n1. Not part of the summary.\n"


def _build(root, shots=(("S01", "A"), ("S02", "B")), colors=None, fields=None):
    from story_shorts.cut import build_cut

    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(  # `fields` adds keys to a shot ({"S02": {"lighting": "..."}})
        json.dumps({"shots": [{"id": s, "scene": sc, **(fields or {}).get(s, {})} for s, sc in shots]}),
        encoding="utf-8")
    for sid, _ in shots:
        (root / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 1s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | |\n",
            encoding="utf-8")
        clip = root / "06_generations" / f"{sid}_T01_360p.mp4"
        if colors:  # a different run of colours per shot, so a sheet shows which shot and frame sits where
            make_color_clip(clip, colors[sid], seconds=1.0)
        else:
            make_clip(clip, seconds=1.0)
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
    assert len(lines) == 1 and lines[0]["command"] == "check-cuts" and lines[0]["usd"] == pytest.approx(0.01)  # BLIND_CALLS_PER_MINUTE per started minute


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


def test_every_laid_sound_has_its_stills_whatever_the_onset_list_has(film, monkeypatch):
    """A hit over the shot's own sound can be missed by the onset rule; the edit list says where it was laid."""
    from story_shorts import check_cuts as mod
    from story_shorts.cut import build_cut

    _burst_cut(film)  # S02's own sound has its burst 1.0 to 1.15 s into the take
    wav = film / "07_edit" / "sfx" / "knock.wav"
    wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc=0.5*sin(2*PI*300*t)*between(t\\,0.3\\,0.4):s=48000:d=0.6", str(wav)], check=True)
    sfx = [{"file": "07_edit/sfx/knock.wav", "at_s": 0.2, "under_narration": True},
           {"shot": "S02", "in_s": 0.5, "out_s": 1.5, "at_s": 1.0},  # the burst is 0.5 s into this range
           {"file": "07_edit/sfx/knock.wav", "at_s": 30}]  # past the end: the cut leaves it out
    (film / "05_prompts" / "shots.json").write_text(json.dumps(
        {"shots": [{"id": "S01", "scene": "A", "edit": {"sfx": sfx}}, {"id": "S02", "scene": "B"}]}), encoding="utf-8")
    monkeypatch.setattr(mod, "sound_onsets", lambda audio, spans: ([], 0, 0))
    folder = mod.check_cuts(film, build_cut(film, film / "07_edit" / "t.mp4", smooth=False))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    laid = data["laid_sounds"]
    assert [(x["shot"], x["sound"]) for x in laid] == [("S01", "knock.wav"), ("S01", "S02 T01")]
    assert [x["time_s"] for x in laid] == pytest.approx([0.5, 1.5], abs=0.02)
    assert all((film / x["still"]).is_file() for x in laid)
    assert "laid sound knock.wav" in (folder / "report.md").read_text(encoding="utf-8")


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


# ---- the blind watch at 4 frames a second, token counts, the estimate ----

def test_blind_asks_for_four_frames_a_second_and_stores_tokens(film, capsys):
    from story_shorts.check_cuts import BLIND_FPS, check_cuts

    usage = {"prompt_tokens": 7295, "reply_tokens": 90, "total_tokens": 7385}
    rev = FakeReviewer(BLIND_REPLY, usage=usage)
    folder = check_cuts(film, _export(film), blind=True, reviewer=rev)
    assert BLIND_FPS == 4 and rev.video_fps == [4]
    assert json.loads((folder / "report.json").read_text(encoding="utf-8"))["tokens"] == usage
    assert "tokens sent: 7295" in capsys.readouterr().out
    folder = check_cuts(film, _export(film), blind=True, reviewer=FakeReviewer(BLIND_REPLY))
    assert json.loads((folder / "report.json").read_text(encoding="utf-8"))["tokens"] is None


def test_blind_estimate_uses_one_constant(film, monkeypatch, capsys):
    from story_shorts import check_cuts as cc

    monkeypatch.setattr(cc, "BLIND_CALLS_PER_MINUTE", 5)
    out = _export(film)
    cc.check_cuts(film, out, blind=True, dry_run=True)
    text = capsys.readouterr().out
    assert "5 review calls per started minute (4 s = 5)" in text and "Total US$0.05" in text
    cc.check_cuts(film, out, blind=True, reviewer=FakeReviewer(BLIND_REPLY))
    assert spend_lines(film)[-1]["usd"] == pytest.approx(0.05)


class _Usage:
    prompt_token_count = 7295
    candidates_token_count = 90
    total_token_count = None


class _Resp:
    text = '{"a": 1}'

    def __init__(self, usage):
        self.usage_metadata = usage


def _gemini(monkeypatch, usage):
    seen = []

    class Models:
        def generate_content(self, **kw):
            seen.append(kw)
            return _Resp(usage)

    class Client:
        def __init__(self, **kw):
            self.models = Models()

    monkeypatch.setattr("google.genai.Client", Client)
    return seen


def test_gemini_reviewer_sets_video_metadata_on_the_mp4_part_only(monkeypatch):
    from story_shorts.review import GeminiReviewer

    seen = _gemini(monkeypatch, _Usage())
    mp4, jpg = b"\x00\x00\x00\x18ftypmp42rest", b"\xff\xd8\xff\xe0abcdefgh"
    rev = GeminiReviewer("k", "m")
    assert rev.last_usage is None
    assert rev.review([mp4, jpg], "p", {}, video_fps=4) == {"a": 1}
    parts = seen[-1]["contents"][0].parts
    assert parts[0].video_metadata.fps == 4 and parts[0].inline_data.mime_type == "video/mp4"
    assert parts[1].video_metadata is None and parts[2].video_metadata is None
    assert rev.last_usage == {"prompt_tokens": 7295, "reply_tokens": 90, "total_tokens": None}
    rev.review([mp4], "p", {})
    assert seen[-1]["contents"][0].parts[0].video_metadata is None


def test_gemini_reviewer_last_usage_is_none_without_usage_metadata(monkeypatch):
    from story_shorts.review import GeminiReviewer

    _gemini(monkeypatch, _Usage())
    rev = GeminiReviewer("k", "m")
    rev.review([], "p", {})
    assert rev.last_usage is not None
    _gemini(monkeypatch, None)
    rev.review([], "p", {})
    assert rev.last_usage is None


# ---- check-cuts --added-to ----

def _pair(film, mix_expr, base_expr="0.1*sin(2*PI*200*t)", seconds=4.0):
    base = make_clip(film / "08_exports" / "base.mp4", seconds=seconds, audio_expr=base_expr)
    mix = make_clip(film / "08_exports" / "mix.mp4", seconds=seconds, audio_expr=mix_expr)
    return mix, base


def test_added_to_lists_a_laid_sound_with_a_strip(film):
    from story_shorts.check_cuts import check_cuts

    mix, base = _pair(film, "0.1*sin(2*PI*200*t)+0.3*sin(2*PI*300*t)*between(t,1.0,1.15)")
    folder = check_cuts(film, mix, added_to=base)
    assert folder == film / "qc" / "cuts" / "mix_added"
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert len(data["added_sounds"]) == 1 and data["lowered_sounds"] == []
    a = data["added_sounds"][0]
    assert abs(a["start_s"] - 1.0) < 0.1 and a["gain_db"] >= 6 and a["level_db"] > -40
    assert (film / a["still"]).is_file() and a["still"].endswith(".png")
    assert data["flags"] == [] and data["notes"] and data["summary"]
    assert "added sound" in (folder / "report.md").read_text(encoding="utf-8")
    assert spend_lines(film) == []


def test_added_to_lists_a_quieter_stretch_but_adds_nothing(film):
    from story_shorts.check_cuts import check_cuts

    mix, base = _pair(film, "0.1*sin(2*PI*200*t)*(1-0.7*between(t,2.0,3.0))")
    data = json.loads((check_cuts(film, mix, added_to=base) / "report.json").read_text(encoding="utf-8"))
    assert data["added_sounds"] == []
    (lo,) = data["lowered_sounds"]
    assert abs(lo["start_s"] - 2.0) < 0.1 and abs(lo["end_s"] - 3.0) < 0.1 and lo["drop_db"] >= 6


def test_added_to_joins_windows_of_one_sound_and_keeps_two_apart():
    import numpy as np
    from story_shorts.check_cuts import added_sounds

    base = _thumps(5.0, [], base_db=-50.0)
    mix = _thumps(5.0, [1.0, 1.05, 3.0], base_db=-50.0, length=0.04)  # 1.0 and 1.05 are one sound
    added, lowered = added_sounds(mix, base)
    assert [round(a["start_s"]) for a in added] == [1, 3] and lowered == []
    assert added_sounds(np.zeros(10, np.float32), base) == ([], [])


def test_added_to_needs_the_same_number_of_frames(film):
    from story_shorts.check_cuts import check_cuts

    base = make_clip(film / "08_exports" / "base.mp4", seconds=2.0)
    mix = make_clip(film / "08_exports" / "mix.mp4", seconds=3.0)
    with pytest.raises(ProjectError, match=r"72 video frames.*48.*before any dissolve or fade that changes the length"):
        check_cuts(film, mix, added_to=base)
    with pytest.raises(ProjectError, match="no such file"):
        check_cuts(film, mix, added_to=film / "08_exports" / "gone.mp4")


def test_added_to_cli_modes_and_dry_run(film, monkeypatch, capsys):
    from story_shorts.cli import main

    mix, base = _pair(film, "0.1*sin(2*PI*200*t)+0.3*sin(2*PI*300*t)*between(t,1.0,1.15)")
    monkeypatch.chdir(film)
    for other in ("--blind", "--listen"):
        with pytest.raises(SystemExit):
            main(["check-cuts", "08_exports/mix.mp4", "--added-to", "08_exports/base.mp4", other])
    assert main(["check-cuts", "08_exports/mix.mp4", "--added-to", "08_exports/base.mp4", "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "mix.mp4 against base.mp4" in text and "US$0" in text and "dry run: nothing sent" in text
    assert not (film / "qc" / "cuts" / "mix_added").exists() and spend_lines(film) == []
    assert main(["check-cuts", "08_exports/mix.mp4", "--added-to", "08_exports/base.mp4"]) == 0
    assert "added sound" in capsys.readouterr().out
    assert (film / "qc" / "cuts" / "mix_added" / "report.json").is_file()


def _loud_base(seconds=5.0):
    import numpy as np

    sr = 48000
    t = np.arange(int(seconds * sr)) / sr
    return (0.12 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)  # about -19 dBFS everywhere, like narration


def test_added_to_finds_a_sound_laid_under_loud_narration():
    import numpy as np
    from story_shorts.check_cuts import added_sounds

    base = _loud_base()
    sr = 48000
    t = np.arange(len(base)) / sr
    mix = base.copy()
    m = (t >= 2.0) & (t < 2.08)
    mix[m] += (0.08 * np.sin(2 * np.pi * 900 * t[m])).astype(np.float32)  # about -22 dBFS: under the base, not 6 dB over it
    added, lowered = added_sounds(mix, base)
    assert len(added) == 1 and abs(added[0]["start_s"] - 2.0) < 0.05 and lowered == []
    assert added[0]["gain_db"] < 0 and added[0]["level_db"] > -40  # quieter than the base, and still found


def test_added_to_does_not_list_a_sound_under_the_floor_or_a_duck_as_added():
    from story_shorts.check_cuts import added_sounds

    base = _thumps(4.0, [], base_db=-50.0)
    quiet = _thumps(4.0, [1.0], base_db=-50.0, level_db=-46.0)  # under -40 dBFS
    assert added_sounds(quiet, base) == ([], [])
    loud = _loud_base(4.0)
    ducked = loud.copy()
    ducked[48000:96000] *= 0.2
    added, lowered = added_sounds(ducked, loud)
    assert added == [] and len(lowered) == 1


def test_added_to_joins_sounds_0_06_apart_and_keeps_0_14_apart():
    from story_shorts.check_cuts import added_sounds

    base = _thumps(5.0, [], base_db=-50.0)
    close = _thumps(5.0, [1.0, 1.10], base_db=-50.0, length=0.04)  # gap of 0.06 s between them
    far = _thumps(5.0, [1.0, 1.18], base_db=-50.0, length=0.04)    # gap of 0.14 s
    assert len(added_sounds(close, base)[0]) == 1
    assert len(added_sounds(far, base)[0]) == 2


def test_added_to_refuses_listen_and_blind_through_the_api(film):
    from story_shorts.check_cuts import check_cuts

    mix, base = _pair(film, "0.1*sin(2*PI*200*t)")
    for kw in ({"blind": True}, {"listen": True}):
        with pytest.raises(ProjectError, match="on its own"):
            check_cuts(film, mix, added_to=base, **kw)


def test_added_to_cli_resolves_the_base_from_the_current_folder_and_clears_old_strips(film, monkeypatch, capsys):
    from story_shorts.cli import main

    _pair(film, "0.1*sin(2*PI*200*t)+0.3*sin(2*PI*300*t)*between(t,1.0,1.15)")
    folder = film / "qc" / "cuts" / "mix_added"
    folder.mkdir(parents=True)
    (folder / "added_09.99.png").write_bytes(b"old")
    monkeypatch.chdir(film / "08_exports")
    assert main(["check-cuts", "mix.mp4", "--added-to", "base.mp4"]) == 0
    assert "added sound" in capsys.readouterr().out
    assert not (folder / "added_09.99.png").exists() and list(folder.glob("added_*.png"))


def test_added_to_ignores_a_difference_above_4_khz_like_re_encode_noise():
    import numpy as np
    from story_shorts.check_cuts import ADDED_LOWPASS_HZ, added_sounds

    base = _loud_base(4.0)
    sr = 48000
    t = np.arange(len(base)) / sr
    hiss = base.copy()
    m = (t >= 1.0) & (t < 1.06)
    hiss[m] += (0.06 * np.sin(2 * np.pi * (ADDED_LOWPASS_HZ + 2000) * t[m])).astype(np.float32)  # about -27 dBFS, all high
    assert added_sounds(hiss, base)[0] == []
    thump = base.copy()
    thump[m] += (0.06 * np.sin(2 * np.pi * 300 * t[m])).astype(np.float32)  # the same level, low: found
    added = added_sounds(thump, base)[0]
    assert len(added) == 1 and abs(added[0]["start_s"] - 1.0) < 0.05


def _laid_at(mix_gain, at=2.0, hz=300.0, length=0.1, seconds=4.0):
    """(base, mix): a 200 Hz bed and the same bed with a low burst whose own level is `mix_gain` dBFS RMS."""
    import numpy as np

    base = _loud_base(seconds)
    t = np.arange(len(base)) / 48000
    mix = base.copy()
    m = (t >= at) & (t < at + length)
    mix[m] += (10 ** (mix_gain / 20) * np.sqrt(2) * np.sin(2 * np.pi * hz * t[m])).astype(np.float32)
    return base, mix


def test_added_to_floor_a_low_burst_at_minus_38_is_not_listed_and_at_minus_34_is():
    from story_shorts.check_cuts import added_sounds

    assert added_sounds(*_laid_at(-38.0)[::-1])[0] == []
    added = added_sounds(*_laid_at(-34.0)[::-1])[0]
    assert len(added) == 1 and abs(added[0]["start_s"] - 2.0) < 0.05


def test_added_to_lists_16_of_20_and_says_4_more_were_left_out(film, capsys):
    from story_shorts.check_cuts import ADDED_LIMIT, check_cuts

    knocks = "+".join(f"between(t,{0.5 + 0.5 * k},{0.6 + 0.5 * k})" for k in range(20))
    mix, base = _pair(film, f"0.1*sin(2*PI*200*t)+0.3*sin(2*PI*300*t)*({knocks})", seconds=12.0)
    data = json.loads((check_cuts(film, mix, added_to=base) / "report.json").read_text(encoding="utf-8"))
    assert ADDED_LIMIT == 16 and len(data["added_sounds"]) == 16
    assert "4 more added sound(s) left out: at most 16 are listed" in data["notes"]
    assert "4 more added sound(s) left out" in capsys.readouterr().out


def test_added_to_says_a_base_that_differs_over_most_of_the_length(film):
    from story_shorts.check_cuts import check_cuts

    mix, base = _pair(film, "0.1*sin(2*PI*500*t)")  # base is a 200 Hz bed: different audio throughout
    notes = json.loads((check_cuts(film, mix, added_to=base) / "report.json").read_text(encoding="utf-8"))["notes"]
    assert any("differ over most of their length" in n and "the base is probably not the file" in n for n in notes)


def _burst_base_wav(path, seconds=12.0, seed=3):
    """A stereo base of sharp 4 to 10 kHz noise bursts at about -20 dBFS with short voiced tones between them."""
    import wave

    import numpy as np

    sr = 48000
    rs = np.random.RandomState(seed)
    n = int(sr * seconds)
    x = np.zeros(n)
    t = np.arange(n) / sr
    pos = 0.5
    while pos < seconds - 1:
        a = int(pos * sr)
        b = a + int(rs.uniform(0.04, 0.12) * sr)
        burst = rs.normal(0, 1, b - a)
        spec = np.fft.rfft(burst)
        spec[(np.fft.rfftfreq(b - a, 1 / sr) < 4000) | (np.fft.rfftfreq(b - a, 1 / sr) > 10000)] = 0
        burst = np.fft.irfft(spec, b - a)
        burst *= 10 ** (-20 / 20) / np.sqrt((burst ** 2).mean())
        x[a:b] += burst * np.exp(-np.arange(b - a) / (0.05 * sr))
        v1 = b + int(rs.uniform(0.15, 0.3) * sr)
        tt = t[b:v1]
        x[b:v1] += 0.15 * (np.sin(2 * np.pi * 180 * tt) + 0.5 * np.sin(2 * np.pi * 360 * tt)
                           + 0.3 * np.sin(2 * np.pi * 540 * tt)) / 1.8
        pos = v1 / sr + rs.choice([0.08, 0.2, 0.45])
    st = np.stack([x + rs.normal(0, 1e-3, n), x + rs.normal(0, 1e-3, n)], axis=1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(st, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def _ff(*cmd):
    import subprocess

    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, cmd)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-500:]


def test_added_to_a_plain_aac_re_encode_adds_nothing_and_one_laid_knock_is_the_only_sound(tmp_path):
    from story_shorts.check_cuts import added_sounds, decode_audio

    wav = _burst_base_wav(tmp_path / "base.wav")
    base = tmp_path / "base.mp4"  # as the plugin's exports are: H.264 and AAC 192k stereo 48 kHz
    _ff("-f", "lavfi", "-i", "testsrc2=size=180x320:rate=24:duration=12", "-i", wav, "-c:v", "libx264", "-pix_fmt",
        "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", base)
    again = tmp_path / "again.mp4"  # audio re-encoded, video copied, nothing added
    _ff("-i", base, "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", again)
    assert added_sounds(decode_audio(again), decode_audio(base))[0] == []
    laid = tmp_path / "laid.mp4"  # one 300 Hz knock at 6.0 s, laid with the ffmpeg.md recipe
    _ff("-i", base, "-f", "lavfi", "-i", "sine=frequency=300:duration=0.12:sample_rate=48000",
        "-filter_complex", "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=6000|6000,volume=-2dB[s];"
        "[0:a][s]amix=inputs=2:duration=first:normalize=0[a]",
        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", laid)
    added = added_sounds(decode_audio(laid), decode_audio(base))[0]
    assert len(added) == 1 and abs(added[0]["start_s"] - 6.0) < 0.1


# --- one sheet per location: every shot of a scene, in cut order ---

def _sheet(folder, scene):
    from story_shorts.review import imread

    return imread(folder / f"scene_{scene}.png")


def test_scene_with_two_shots_gets_a_sheet_listed_in_the_report(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film, (("S01", "A"), ("S02", "B"), ("S03", "A")))
    folder = check_cuts(film, out)
    assert _sheet(folder, "A") is not None
    assert not (folder / "scene_B.png").exists()  # a scene with one shot has no sheet
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    (entry,) = data["scene_sheets"]
    assert entry["scene"] == "A" and entry["shots"] == ["S01", "S03"]
    assert entry["images"] == [entry["image"]] == ["qc/cuts/t/scene_A.png"] and entry["establishing"] is False
    md = (folder / "report.md").read_text(encoding="utf-8")
    assert "scene_A.png" in md and "S01, S03" in md


def test_no_scene_sheets_key_is_an_empty_list(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    folder = check_cuts(film, out)
    assert json.loads((folder / "report.json").read_text(encoding="utf-8"))["scene_sheets"] == []


def test_sheet_has_a_row_per_shot_and_the_establishing_image_first(film):
    import numpy as np

    from story_shorts.check_cuts import check_cuts
    from story_shorts.review import imwrite

    loc = film / "02_references" / "locations" / "A"
    loc.mkdir(parents=True)
    imwrite(loc / "establishing.png", np.full((200, 300, 3), (0, 0, 255), np.uint8))
    out = _build(film, (("S01", "A"), ("S02", "A"), ("S03", "A")))
    folder = check_cuts(film, out)
    img = _sheet(folder, "A")
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert data["scene_sheets"][0]["establishing"] is True
    rows = 3
    assert img.shape[0] > rows * 100
    top_left = img[img.shape[0] // (rows * 2), img.shape[1] // 8]  # inside the first tile, below its label
    assert top_left[2] > 200 and top_left[0] < 60  # the red establishing image


def _dominant(tile):
    """'r', 'g', 'b' or 'k' (dark) for the middle of a tile, below its label."""
    h, w = tile.shape[:2]
    b, g, r = (float(v) for v in tile[h // 2 - 5:h // 2 + 5, w // 2 - 5:w // 2 + 5].reshape(-1, 3).mean(axis=0))
    if max(r, g, b) < 60:
        return "k"
    return "rgb"[[r, g, b].index(max(r, g, b))]


def test_sheet_rows_are_in_cut_order_and_tiles_are_the_first_middle_and_last_frame(film):
    import numpy as np

    from story_shorts.check_cuts import check_cuts
    from story_shorts.review import imwrite

    loc = film / "02_references" / "locations" / "A"
    loc.mkdir(parents=True)
    imwrite(loc / "establishing.png", np.full((200, 300, 3), (0, 0, 255), np.uint8))  # red
    colors = {"S01": ["red", "green", "blue"], "S02": ["green", "blue", "red"], "S03": ["blue", "red", "green"]}
    out = _build(film, (("S01", "A"), ("S02", "A"), ("S03", "A")), colors)
    folder = check_cuts(film, out)
    img = _sheet(folder, "A")
    rows = 3
    th, tw = img.shape[0] // rows, img.shape[1] // 4
    seen = [[_dominant(img[r * th:(r + 1) * th, c * tw:(c + 1) * tw]) for c in range(4)] for r in range(rows)]
    # head tile: the establishing image in row 1, blank below; then first, middle, last frame of each shot in order
    assert seen == [["r", "r", "g", "b"], ["k", "g", "b", "r"], ["k", "b", "r", "g"]]


def test_one_location_spelled_two_ways_is_one_sheet(film):
    from story_shorts.check_cuts import check_cuts

    # shots.json spells one place "attic" and "Attic": every shot of it must be compared on one sheet
    out = _build(film, (("S01", "attic"), ("S02", "Attic"), ("S03", "attic"), ("S04", "the attic")))
    folder = check_cuts(film, out)
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    (entry,) = [e for e in data["scene_sheets"] if e["scene"] == "attic"]
    assert entry["shots"] == ["S01", "S02", "S03"]
    assert len({p.name.lower() for p in folder.glob("scene_*.png")}) == len(data["scene_sheets"])


def test_sheet_finds_a_location_folder_by_its_normalised_name(film):
    import numpy as np

    from story_shorts.check_cuts import check_cuts, establishing_image
    from story_shorts.review import imwrite

    loc = film / "02_references" / "locations" / "old_attic"
    loc.mkdir(parents=True)
    imwrite(loc / "establishing.png", np.zeros((20, 20, 3), np.uint8))
    assert establishing_image(film, "old_attic") == loc / "establishing.png"
    assert establishing_image(film, "Old Attic") == loc / "establishing.png"
    assert establishing_image(film, "attic") == loc / "establishing.png"  # one folder holds the name
    assert establishing_image(film, "cellar") is None
    assert establishing_image(film, None) is None
    assert check_cuts is not None


def test_a_long_scene_shows_every_shot_across_its_sheets(film):
    from story_shorts.check_cuts import MAX_SHEET_SHOTS, check_cuts

    ids = [f"S{i:02d}" for i in range(1, MAX_SHEET_SHOTS + 4)]
    out = _build(film, tuple((i, "A") for i in ids))
    stale = film / "qc" / "cuts" / "t" / "scene_A_p3.png"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"from a longer cut")
    folder = check_cuts(film, out)
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    (entry,) = data["scene_sheets"]
    assert entry["shots"] == ids
    assert entry["images"] == ["qc/cuts/t/scene_A.png", "qc/cuts/t/scene_A_p2.png"]
    one, two = _sheet(folder, "A"), _sheet(folder, "A_p2")
    assert one.shape[1] == two.shape[1] and one.shape[0] // MAX_SHEET_SHOTS == two.shape[0] // 3  # 8 rows, then 3
    md = (folder / "report.md").read_text(encoding="utf-8")
    assert "scene_A_p2.png" in md and ids[-1] in md
    assert not stale.exists()


def test_sheet_works_for_a_landscape_cut_and_odd_scene_names(film):
    from story_shorts.check_cuts import check_cuts
    from story_shorts.cut import build_cut

    (film / "05_prompts").mkdir(exist_ok=True)
    shots = [("S01", "the/attic"), ("S02", "the/attic")]
    (film / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [{"id": s, "scene": sc} for s, sc in shots]}), encoding="utf-8")
    for sid, _ in shots:
        (film / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 1s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | |\n",
            encoding="utf-8")
        make_clip(film / "06_generations" / f"{sid}_T01_360p.mp4", seconds=1.0, size=(320, 180))
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=False)
    folder = check_cuts(film, out)
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    path = film / data["scene_sheets"][0]["image"]
    assert path.is_file() and path.parent == folder
    assert _sheet(folder, "the_attic") is not None


# ---- look and light at a cut inside one scene ----

def _cut_report(film, shots, colors, **kw):
    from story_shorts.check_cuts import check_cuts

    out = _build(film, shots, colors, **kw)
    folder = check_cuts(film, out)
    return json.loads((folder / "report.json").read_text(encoding="utf-8"))


def _look_flags(data):
    return [f for f in data["flags"] if f["category"] in ("look", "light")]


SAME = (("S01", "A"), ("S02", "A"))


def test_a_brightness_jump_inside_a_scene_is_a_light_flag_at_the_cut(film):
    data = _cut_report(film, SAME, {"S01": "0x202020", "S02": "0xe0e0e0"})
    flags = _look_flags(data)
    assert [(f["category"], f["severity"]) for f in flags if f["category"] == "light"] == [("light", "high")]
    light = next(f for f in flags if f["category"] == "light")
    assert light["at"] == data["cuts"][0]["time"] and "at the cut S01>S02" in light["text"]
    assert "limit 4 L*, high from 8" in light["text"]


def test_a_colour_jump_at_equal_brightness_is_a_look_flag(film):
    data = _cut_report(film, SAME, {"S01": "0x808080", "S02": "0x907070"})
    cut = data["cuts"][0]
    assert abs(cut["dL"]) < 12 and (cut["da"] ** 2 + cut["db"] ** 2) ** 0.5 >= 10
    assert [f["category"] for f in _look_flags(data)] == ["look"]
    assert _look_flags(data)[0]["severity"] == "medium"


def test_a_cut_between_two_scenes_is_never_flagged(film):
    data = _cut_report(film, (("S01", "A"), ("S02", "B")), {"S01": "0x202020", "S02": "0xe0e0e0"})
    assert _look_flags(data) == [] and "planned_change" not in data["cuts"][0]


def test_a_jump_under_both_limits_is_not_flagged(film):
    data = _cut_report(film, SAME, {"S01": "0x808080", "S02": "0x858585"})
    assert _look_flags(data) == [] and data["cuts"][0]["planned_change"] is None


def _colour_script(film, reason="turn"):
    path = film / "02_references" / "style" / "colour-script.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Colour script: t\n\n## Plan\n\n| From | Key | Move | Reason |\n|---|---|---|---|\n"
                    f"| S01 | warm | start | |\n| S02 | cold | change | {reason} |\n\n## Keys\n\n"
                    "### warm\n> warm light\n\n### cold\n> cold light\n", encoding="utf-8")


def test_a_planned_colour_script_change_gives_no_flag_and_a_note(film):
    _colour_script(film)
    data = _cut_report(film, SAME, {"S01": "0x202020", "S02": "0xe0e0e0"})
    assert _look_flags(data) == []
    planned = data["cuts"][0]["planned_change"]
    assert planned == "colour script: turn change at S02"
    assert any("S01>S02" in n and "is planned: " + planned in n for n in data["notes"])


def test_a_planned_light_change_gives_no_flag(film):
    ref = film / "02_references"
    (ref / "refs.json").write_text(json.dumps({"variables": {"LIGHT_DAY": "@02_references/locations/a/location.md#Day",
                                                "LIGHT_DUSK": "@02_references/locations/a/location.md#Dusk"}}),
                                   encoding="utf-8")
    data = _cut_report(film, SAME, {"S01": "0x202020", "S02": "0xe0e0e0"},
                       fields={"S01": {"lighting": "{LIGHT_DAY}"}, "S02": {"lighting": "{LIGHT_DUSK}"}})
    assert _look_flags(data) == []
    assert data["cuts"][0]["planned_change"] == "light: Day to Dusk"


def test_the_report_gives_the_provisional_limits(film):
    from story_shorts import look_light

    data = _cut_report(film, SAME, {"S01": "0x808080", "S02": "0x808080"})
    assert data["look_limits"] == {"light_step_medium": 4, "light_step_high": 8, "window_s": 1.0,
                                   "look_chroma": look_light.PROVISIONAL_LOOK_CHROMA, "provisional": True}


def test_a_film_with_no_shots_json_still_gets_its_cut_checked_and_flagged(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film, SAME, {"S01": "0x202020", "S02": "0xe0e0e0"})
    (film / "05_prompts" / "shots.json").unlink()
    folder = check_cuts(film, out)
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert [f["category"] for f in _look_flags(data)] == ["light"] and data["cuts"][0]["planned_change"] is None


def test_look_flags_are_kept_with_the_listen_flags(film):
    from story_shorts.check_cuts import check_cuts

    reply = {"shots": [{"id": "S01", "heard": "wind", "music": True, "voices": "none", "matches_intent": "yes",
                        "cut_in": "smooth", "problems": []}], "overall": "ok"}
    out = _build(film, SAME, {"S01": "0x202020", "S02": "0xe0e0e0"})
    folder = check_cuts(film, out, listen=True, reviewer=FakeReviewer(reply))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    cats = {f["category"] for f in data["flags"]}
    assert "light" in cats and "sound" in cats


def test_establishing_image_still_finds_a_folder_by_a_looser_name(film):
    from story_shorts.check_cuts import establishing_image

    d = film / "02_references" / "locations" / "Old Attic"
    d.mkdir(parents=True)
    (d / "establishing.png").write_bytes(b"x")
    (film / "02_references" / "locations" / "_template").mkdir(exist_ok=True)
    assert establishing_image(film, "old-attic") == d / "establishing.png"
    assert establishing_image(film, "kitchen") is None and establishing_image(film, "") is None


def test_a_shot_that_comes_back_to_a_scene_is_compared_with_its_earlier_shot(film):
    shots = (("S01", "A"), ("S02", "B"), ("S03", "A"))
    data = _cut_report(film, shots, {"S01": "0x808080", "S02": "0x808080", "S03": "0xe0e0e0"})
    (back,) = data["returns"]
    assert (back["from"], back["to"]) == ("S01", "S03") and abs(back["dL"]) >= 12
    assert [f["category"] for f in _look_flags(data)] == ["light"] and "S01 and the start of S03" in _look_flags(data)[0]["text"]
    quiet = _cut_report(film, shots, {"S01": "0x808080", "S02": "0xe0e0e0", "S03": "0x808080"})
    assert _look_flags(quiet) == [] and len(quiet["returns"]) == 1


def test_neighbours_in_one_scene_are_not_listed_as_returns(film):
    data = _cut_report(film, SAME, {"S01": "0x808080", "S02": "0x808080"})
    assert data["returns"] == []


def test_each_cut_has_a_join_sheet_of_both_sides_and_the_declared_states(film):
    from story_shorts.check_cuts import check_cuts
    from story_shorts.join_sheets import STILLS, TILE
    from story_shorts.review import imread

    colors = {"S01": ["red"], "S02": ["blue"], "S03": ["green"]}
    fields = {"S01": {"state_out": {"light": "day", "entities": {"ball": {"at": "floor"}}}},
              "S02": {"state_in": {"light": "night", "entities": {"ball": {"at": "shelf"}}}},
              "S03": {"state_reason": "another place"}}
    out = _build(film, (("S01", "A"), ("S02", "B"), ("S03", "C")), colors=colors, fields=fields)
    stale = film / "qc" / "cuts" / "t" / "join_S08_S09.png"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"from another cut")
    folder = check_cuts(film, out)
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    first, second = data["join_sheets"]
    assert (first["cut"], second["cut"]) == ("S01>S02", "S02>S03") and not stale.exists()
    assert first["image"] == "qc/cuts/t/join_S01_S02.png"
    assert first["state_out"]["light"] == "day" and first["state_in"]["light"] == "night"
    assert first["unexplained"] == ["light day -> night", "ball moved from floor to shelf"]
    assert second["unexplained"] == [] and second["state_in"] == {}
    md = (folder / "report.md").read_text(encoding="utf-8")
    assert "join_S01_S02.png: not explained: light day -> night" in md and "join_S02_S03.png" in md

    img = imread(folder / "join_S01_S02.png")
    width, spare = divmod(img.shape[1] - 6, 2 * STILLS)  # 9:16 stills either side of a 6 px bar
    assert spare == 0 and abs(width - TILE * 9 / 16) < 2 and img.shape[0] > TILE  # the states are written under them
    left = img[TILE // 2, width * STILLS // 2]
    right = img[TILE // 2, width * STILLS + 6 + width * STILLS // 2]
    assert left[2] > 150 and left[0] < 90 and right[0] > 150 and right[2] < 90  # red before the cut, blue after


def test_a_one_shot_cut_has_no_join_sheet(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film, (("S01", "A"),))
    data = json.loads((check_cuts(film, out) / "report.json").read_text(encoding="utf-8"))
    assert data["join_sheets"] == []


@pytest.mark.parametrize("count", [1, 101, 400])
def test_join_stills_of_a_long_film_are_all_read(film, tmp_path, monkeypatch, count):
    """ffmpeg refuses a filter expression of more than 100 summed terms, and the join stills are up to 8 a cut."""
    from story_shorts import check_cuts
    from story_shorts.join_sheets import _frames

    clip = make_clip(film / "long.mp4", seconds=34.0, size=(90, 160), audio=False)
    numbers = [2 * i for i in range(count)]
    ran, run = [], check_cuts._run
    monkeypatch.setattr(check_cuts, "_run", lambda cmd: ran.append(cmd) or run(cmd))
    found = _frames(clip, numbers, tmp_path)
    assert sorted(found) == numbers and all(img is not None for img in found.values())
    assert len(list(tmp_path.glob("join_*.png"))) == count  # no copies written for the frames left out
    assert not {"-fps_mode", "-vsync"} & set(ran[0])  # older ffmpeg lacks the first, newer the second


def test_a_dissolve_is_named_and_its_stills_show_one_shot_each(film):
    from story_shorts.check_cuts import check_cuts
    from story_shorts.review import imread

    out = _build(film, (("S01", "A"), ("S02", "A")), colors={"S01": "red", "S02": "blue"},
                 fields={"S02": {"edit": {"dissolve_s": 0.5}}})
    folder = check_cuts(film, out)
    (entry,) = json.loads((folder / "report.json").read_text(encoding="utf-8"))["cuts"]
    assert entry["dissolve_frames"] == 12 and entry["move"] is None
    assert "same  jump" in (folder / "report.md").read_text(encoding="utf-8")
    assert "(dissolve 0.50s)" in (folder / "report.md").read_text(encoding="utf-8")

    def bgr(image, column, columns, row=0, rows=1):
        h, w = image.shape[0] // rows, image.shape[1] // columns
        return image[row * h + h // 2, column * w + w // 2].astype(int)

    pair = imread(folder / "cut_S01_S02.png")
    sheet = _sheet(folder, "A")  # a row per shot: the establishing place, then first, middle, last
    for pixel, colour in ((bgr(pair, 0, 3), 2), (bgr(pair, 1, 3), 0),
                          (bgr(sheet, 3, 4, 0, 2), 2), (bgr(sheet, 1, 4, 1, 2), 0)):
        assert pixel[colour] > 150 and sorted(pixel)[1] < 80, pixel  # one shot's colour, not a blend of both
