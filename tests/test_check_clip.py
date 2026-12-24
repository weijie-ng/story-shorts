import json

import pytest

from conftest import spend_lines
from fakes import FakeReviewer
from helpers import make_clip, make_color_clip
from story_shorts.check_clip import check_clip
from story_shorts.cli import main
from story_shorts.project import ProjectError
from test_shot import film_with_shots, keep  # noqa: F401

pytestmark = pytest.mark.ffmpeg  # nearly every test here makes or reads a clip

REPLY = {"verdict": "fix", "score": 6, "summary": "one slip",
         "issues": [{"t": 1.0, "category": "identity", "severity": "high", "what": "hat turns blue"},
                    {"t": 1.5, "category": "scale", "severity": "low", "what": "tiny"}]}


def _take(root, sid="S01", take="T01", **kw):
    clip = make_clip(root / "06_generations" / f"{sid}_{take}_360p.mp4", **kw)
    f = root / "05_prompts" / f"{sid}.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + f"\n| {take} | 360p |  | api |\n", encoding="utf-8")
    return clip


def _flags(root, item="S01_T01"):
    return json.loads((root / "qc" / "clips" / f"{item}.json").read_text(encoding="utf-8"))["flags"]


def test_frozen_tail_flag(film_with_shots):
    _take(film_with_shots, seconds=6.0, freeze_tail=1.0)
    check_clip(film_with_shots, "S01", local_only=True)
    assert "frozen" in {f["category"] for f in _flags(film_with_shots)}


def test_wrong_shape_flag(film_with_shots):
    _take(film_with_shots, size=(320, 180), seconds=6.0)
    check_clip(film_with_shots, "S01", local_only=True)
    assert [(f["category"], f["severity"]) for f in _flags(film_with_shots) if f["category"] == "shape"] == [("shape", "high")]


def test_flags_and_the_report_carry_the_suggested_fix(film_with_shots):
    _take(film_with_shots, size=(320, 180), seconds=6.0)
    check_clip(film_with_shots, "S01", local_only=True)
    report = json.loads((film_with_shots / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))
    shape = next(f for f in report["flags"] if f["category"] == "shape")
    assert shape["fix"] == "retake" and report["suggested_fix"] == "retake"


def test_gemini_review_report(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    rev = FakeReviewer(REPLY)
    paths = check_clip(film_with_shots, "S01", reviewer=rev)
    assert paths == [film_with_shots / "qc" / "clips" / "S01_T01.md"]
    assert "HIGH" in paths[0].read_text(encoding="utf-8")
    assert (film_with_shots / "qc" / "clips" / "S01_T01.json").exists()
    row = [ln for ln in (film_with_shots / "05_prompts" / "S01.md").read_text(encoding="utf-8").splitlines()
           if ln.startswith("| T01")][0]
    assert "QC: fix 6/10, 2 issues (1 high)" in row
    assert [s["usd"] for s in spend_lines(film_with_shots)] == [0.01]
    images, prompt = rev.calls[0]
    assert images and "S01" in prompt and "hat turns blue" not in prompt


def test_local_only_no_calls(film_with_shots, monkeypatch):
    _take(film_with_shots, seconds=6.0)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (film_with_shots / ".env").unlink()
    check_clip(film_with_shots, "S01", local_only=True)
    assert spend_lines(film_with_shots) == []
    assert (film_with_shots / "qc" / "clips" / "S01_T01.md").exists()


def test_review_failure_keeps_local_report(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    (md,) = check_clip(film_with_shots, "S01", reviewer=FakeReviewer(RuntimeError("quota")))
    assert "review failed: quota" in md.read_text(encoding="utf-8")
    assert spend_lines(film_with_shots) == []


def test_missing_key_stops_before_work(film_with_shots, monkeypatch):
    _take(film_with_shots, seconds=6.0)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (film_with_shots / ".env").unlink()
    with pytest.raises(ProjectError, match="GEMINI_API_KEY"):
        check_clip(film_with_shots, "S01")
    assert not list((film_with_shots / "qc" / "clips").glob("*.json"))


def test_previous_shot_comparison_follows_chain(film_with_shots):
    keep(film_with_shots, "S02", notes="trim 2.0s")
    _take(film_with_shots, "S03", seconds=6.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S03", reviewer=rev)
    data = json.loads((film_with_shots / "qc" / "clips" / "S03_T01.json").read_text(encoding="utf-8"))
    assert data["previous"] == "S02_T01_360p.mp4"
    assert "PREVIOUS SHOT" in rev.calls[0][1]


def test_all_checks_only_unreported(film_with_shots, monkeypatch, capsys):
    _take(film_with_shots, "S01", seconds=6.0)
    _take(film_with_shots, "S02", seconds=6.0)
    check_clip(film_with_shots, "S01", local_only=True)
    monkeypatch.chdir(film_with_shots)
    assert main(["check-clip", "--all", "--local-only"]) == 0
    out = capsys.readouterr().out
    assert "S02_T01" in out and out.count("S01_T01_360p.mp4  (previous") == 1  # S01 is not checked twice
    assert main(["check-clip", "--all", "--local-only"]) == 2


def test_cli_bad_args(film_with_shots, monkeypatch):
    monkeypatch.chdir(film_with_shots)
    assert main(["check-clip"]) == 2
    assert main(["check-clip", "S01", "--local-only"]) == 2  # no clips


def _row(root, take, sid="S01"):
    return [ln for ln in (root / "05_prompts" / f"{sid}.md").read_text(encoding="utf-8").splitlines()
            if ln.startswith(f"| {take} ")][0]


def test_recheck_keeps_user_trim_and_one_qc_phrase(film_with_shots):
    from story_shorts.shotfile import takes

    _take(film_with_shots, seconds=6.0)
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(REPLY))
    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").replace("QC: fix 6/10, 2 issues (1 high)",
                                                       "QC: fix 6/10, 2 issues (1 high) trim 2.0s head 1s"),
                 encoding="utf-8")
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer({**REPLY, "score": 8, "issues": []}))
    row = _row(film_with_shots, "T01")
    assert row.count("QC:") == 1 and "QC: fix 8/10, 0 issues (0 high)" in row
    (t,) = takes(film_with_shots, "S01")
    assert t.trim == 2.0 and t.head == 1.0


def test_note_only_on_the_right_row(film_with_shots):
    _take(film_with_shots, take="T01", seconds=6.0)
    _take(film_with_shots, take="T02", seconds=6.0)
    _take(film_with_shots, take="T03", seconds=6.0)
    check_clip(film_with_shots, "S01", take="T02", reviewer=FakeReviewer(REPLY))
    assert "QC:" in _row(film_with_shots, "T02")
    assert "QC:" not in _row(film_with_shots, "T01") and "QC:" not in _row(film_with_shots, "T03")


def test_all_rereviews_local_only_take(film_with_shots, monkeypatch):
    _take(film_with_shots, seconds=6.0)
    check_clip(film_with_shots, "S01", local_only=True)
    from story_shorts.check_clip import check_all_pending

    with pytest.raises(ProjectError, match="every take already has a report"):
        check_all_pending(film_with_shots, local_only=True)
    rev = FakeReviewer(REPLY)
    (md,) = check_all_pending(film_with_shots, reviewer=rev)
    assert len(rev.calls) == 1 and "HIGH" in md.read_text(encoding="utf-8")
    with pytest.raises(ProjectError, match="every take already has a report"):
        check_all_pending(film_with_shots, reviewer=rev)


def test_spend_recorded_before_note(film_with_shots, monkeypatch):
    from story_shorts import check_clip as cc

    _take(film_with_shots, seconds=6.0)
    monkeypatch.setattr(cc, "note_take", lambda *a, **k: (_ for _ in ()).throw(ProjectError("boom")))
    with pytest.raises(ProjectError, match="boom"):
        check_clip(film_with_shots, "S01", reviewer=FakeReviewer(REPLY))
    assert [s["usd"] for s in spend_lines(film_with_shots)] == [0.01]
    assert (film_with_shots / "qc" / "clips" / "S01_T01.md").exists()
    with pytest.raises(ProjectError, match="every take already has a report"):
        cc.check_all_pending(film_with_shots)


def test_note_take_missing_file(tmp_path):
    from story_shorts.check_clip import note_take

    with pytest.raises(ProjectError, match="S09"):
        note_take(tmp_path, "S09", "T01", "keep 9/10, 0 issues (0 high)")


def test_prompt_states_the_takes_own_resolution(film_with_shots):
    make_clip(film_with_shots / "06_generations" / "S01_T01_720p.mp4", seconds=2.0, size=(720, 1280))
    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + "\n| T01 | 720p |  | api |\n", encoding="utf-8")
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "720p" in prompt and "720x1280" in prompt and "360p" not in prompt


def test_local_only_in_unicode_space_path(tmp_path, monkeypatch):
    from story_shorts.init import init_project
    from test_shot import build_film

    root = tmp_path / "My Films" / "ショート Á"
    init_project(root, title="Test Film")
    build_film(root)
    keep(root, "S02", notes="trim 2.0s")
    _take(root, "S03", seconds=6.0)
    monkeypatch.chdir(root)
    assert main(["check-clip", "S03", "--local-only"]) == 0
    local = json.loads((root / "qc" / "clips" / "S03_T01.json").read_text(encoding="utf-8"))["local"]
    assert local["first_frame_match_prev"] is not None  # the previous shot's frame was read
    assert local["mean_volume_db"] is not None and local["motion_mid"] > 0


def _no_key(root, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (root / ".env").unlink()
    monkeypatch.chdir(root)


def test_dry_run_lists_takes_and_estimate(film_with_shots, monkeypatch, capsys):
    _take(film_with_shots, "S01", seconds=1.0)
    _take(film_with_shots, "S01", take="T02", seconds=1.0)
    _no_key(film_with_shots, monkeypatch)
    assert main(["check-clip", "S01", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "S01_T01" in out and "S01_T02" in out and "Estimate" in out and "Total US$0.02" in out
    assert main(["check-clip", "--all", "--dry-run"]) == 0
    assert "Total US$0.02" in capsys.readouterr().out
    assert main(["check-clip", "S01", "--take", "T02", "--local-only", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "S01_T02" in out and "S01_T01" not in out and "nothing paid" in out
    assert not list((film_with_shots / "qc" / "clips").glob("*.json")) and spend_lines(film_with_shots) == []


def test_all_retries_unbilled_failed_review_but_not_billed(film_with_shots):
    from story_shorts.check_clip import check_all_pending
    from story_shorts.review import ReviewFailed

    _take(film_with_shots, "S01", seconds=1.0)
    _take(film_with_shots, "S02", seconds=1.0)
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(RuntimeError("429 quota")))  # never billed
    check_clip(film_with_shots, "S02", reviewer=FakeReviewer(ReviewFailed("bad reply", billed=True)))
    review = {s: json.loads((film_with_shots / "qc" / "clips" / f"{s}_T01.json").read_text(encoding="utf-8"))["review"]
              for s in ("S01", "S02")}
    assert (review["S01"]["billed"], review["S02"]["billed"]) == (False, True)
    rev = FakeReviewer(REPLY)
    (md,) = check_all_pending(film_with_shots, reviewer=rev)
    assert md.name == "S01_T01.md" and len(rev.calls) == 1  # S01 is retried; S02 was paid for, so it is not
    with pytest.raises(ProjectError, match="every take already has a report"):
        check_all_pending(film_with_shots, reviewer=rev)


def _edit_spec(root, sid, **fields):
    f = root / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    next(s for s in spec["shots"] if s["id"] == sid).update(fields)
    f.write_text(json.dumps(spec), encoding="utf-8")


def _character(root, folder="pip_robot", files=("character-sheet.png", "pose-sheet.png")):
    from PIL import Image

    d = root / "02_references" / "characters" / folder
    d.mkdir(parents=True, exist_ok=True)
    for name in files:
        Image.new("RGB", (40, 40), (9, 9, 9)).save(d / name)
    return d


def test_review_gets_the_named_characters_model_sheet_and_the_stricter_rule(film_with_shots):
    _character(film_with_shots)
    _edit_spec(film_with_shots, "S01", action="The pip_robot walks.")  # characters are read from shots.json's own text
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    images, prompt = rev.calls[0]
    assert "CHARACTER MODEL SHEETS (each character's true design): pip_robot/pose-sheet.png" in prompt
    assert "identity drift even when the clip matches the start frame" in prompt
    assert "can be wrong themselves" in prompt
    assert prompt.count("\n") and len(images) == len([ln for ln in prompt.splitlines() if ln[:1].isdigit() and ". " in ln[:4]])


def test_review_without_a_named_character_has_no_model_sheet_text(film_with_shots):
    _character(film_with_shots)  # exists, but the shot never names it
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "CHARACTER MODEL SHEETS" not in prompt and "identity drift even when" not in prompt
    assert "can be wrong themselves" in prompt


@pytest.mark.ffmpeg
def test_landscape_clip_passes_shape_in_16_9_film(tmp_path):
    from story_shorts.check_clip import local_checks

    clip = make_clip(tmp_path / "w.mp4", size=(320, 180), seconds=6.0)
    wide, _ = local_checks(clip, 6.0, aspect="16:9")
    tall, _ = local_checks(clip, 6.0, aspect="9:16")
    assert [f for f in wide if f.category == "shape"] == []
    bad = [f for f in tall if f.category == "shape"]
    assert [f.severity for f in bad] == ["high"] and "not 9:16 (320x180)" in bad[0].text


@pytest.mark.ffmpeg
def test_rounded_480p_size_passes_shape_and_the_40_case_still_fails(tmp_path):
    from story_shorts.check_clip import local_checks

    hw = make_clip(tmp_path / "h.mp4", size=(854, 480), seconds=6.0)
    flags, _ = local_checks(hw, 6.0, aspect="16:9")
    assert [f for f in flags if f.category == "shape"] == []
    small = make_clip(tmp_path / "s.mp4", size=(640, 360), seconds=6.0)
    flags, _ = local_checks(small, 6.0, aspect="9:16")
    assert [f.severity for f in flags if f.category == "shape"] == ["high"]


@pytest.mark.ffmpeg
def test_short_trimmed_take_is_a_high_length_flag(tmp_path):
    """A Blender take is trimmed to the clay's real length, so being short means Omni returned too little."""
    from story_shorts.check_clip import local_checks

    short = make_clip(tmp_path / "s.mp4", seconds=4.0)
    flags, _ = local_checks(short, 4.5, trimmed=True)
    length = [f for f in flags if f.category == "length"]
    assert [f.severity for f in length] == ["high"] and "4.5" in length[0].text
    loose, _ = local_checks(short, 4.5)  # an untrimmed take is allowed 0.6 s either way
    assert [f for f in loose if f.category == "length"] == []
    whole, _ = local_checks(make_clip(tmp_path / "w.mp4", seconds=4.5), 4.5, trimmed=True)
    assert [f for f in whole if f.category == "length"] == []


@pytest.mark.ffmpeg
def test_a_medium_length_flag_gives_a_time_only_when_the_take_runs_long(tmp_path):
    """The time is the planned end: the stretch after it can be trimmed off. A short take has nothing to trim."""
    from story_shorts.check_clip import local_checks

    for seconds, at in ((6.0, 5), (3.9, None)):
        flags, _ = local_checks(make_clip(tmp_path / f"{seconds}.mp4", seconds=seconds), 5)
        assert [(f.severity, f.at) for f in flags if f.category == "length"] == [("medium", at)], seconds


@pytest.mark.ffmpeg
def test_blender_take_is_compared_with_its_clay(film):
    """Only a Blender take is measured against its clay: a restyle that kept the layout raises nothing, one that
    redrew it is a high layout flag."""
    from test_clay_compare import _encode, _scene
    from test_shot import _blender_film, _fake_clay

    root = film
    _blender_film(root, attach=[])
    p = _fake_clay(root, real_s=4.0, padded_s=4, clip=False)
    _encode(p.mp4, _scene(1))
    f = root / "05_prompts" / "S04.md"
    for take, scene in (("T01", 1), ("T02", 7)):
        f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + f"\n| {take} | 360p |  | api |\n", encoding="utf-8")
        _encode(root / "06_generations" / f"S04_{take}_360p.mp4", _scene(scene))
    check_clip(root, "S04", local_only=True)
    assert [x for x in _flags(root, "S04_T01") if x["category"] in ("layout", "timing")] == []
    layout = [x for x in _flags(root, "S04_T02") if x["category"] == "layout"]
    assert [x["severity"] for x in layout] == ["high"]


@pytest.mark.ffmpeg
def test_frames_route_take_gets_no_clay_comparison(film_with_shots):
    """The clay comparison is for Blender takes only: a frames-route take never gets a layout or timing flag."""
    _take(film_with_shots)
    check_clip(film_with_shots, "S01", local_only=True)
    assert [x for x in _flags(film_with_shots) if x["category"] in ("layout", "timing")] == []
    local = json.loads((film_with_shots / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))["local"]
    assert "clay_edge_corr_mean" not in local


def _report(root, item="S02_T01"):
    return json.loads((root / "qc" / "clips" / f"{item}.json").read_text(encoding="utf-8"))


def test_previous_shot_falls_back_to_the_newest_take_and_says_so(film_with_shots, capsys):
    """While takes are being tested nothing is ticked, so the check used to be skipped for every take."""
    _take(film_with_shots, "S01", take="T01", seconds=2.0)
    _take(film_with_shots, "S01", take="T02", seconds=2.0)
    _take(film_with_shots, "S02", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S02", reviewer=rev)
    data = _report(film_with_shots)
    assert (data["previous"], data["previous_kind"]) == ("S01_T02_360p.mp4", "newest take not yet kept")
    prompt = rev.calls[0][1]
    assert "PREVIOUS SHOT, last frame of its newest take T02 (not yet kept)" in prompt
    assert "provisional" in prompt and "There is no previous shot" not in prompt
    assert "S01_T02_360p.mp4, newest take not yet kept" in capsys.readouterr().out


def test_kept_take_beats_a_newer_unkept_one(film_with_shots):
    keep(film_with_shots, "S01", take="T01")
    _take(film_with_shots, "S01", take="T02", seconds=2.0)
    _take(film_with_shots, "S02", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S02", reviewer=rev)
    data = _report(film_with_shots)
    assert (data["previous"], data["previous_kind"]) == ("S01_T01_360p.mp4", "kept take")
    assert "provisional" not in rev.calls[0][1] and "kept take of shot S01" in rev.calls[0][1]


def test_newest_take_is_cut_at_its_own_trim(film_with_shots, monkeypatch):
    from story_shorts import check_clip as cc

    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + "\n| T01 | 360p |  | trim 1.5s |\n", encoding="utf-8")
    make_clip(film_with_shots / "06_generations" / "S01_T01_360p.mp4", seconds=3.0)
    _take(film_with_shots, "S02", seconds=2.0)
    cut_at = []
    real = cc.media.cut_frame
    monkeypatch.setattr(cc.media, "cut_frame", lambda clip, t, out: cut_at.append(t) or real(clip, t, out))
    check_clip(film_with_shots, "S02", local_only=True)
    assert cut_at == [1.5]


def test_previous_shot_falls_back_to_its_designed_end_frame(film_with_shots):
    """S03 is chained from S02, which has a designed end frame (04_frames/S02_end.png) but no take."""
    _take(film_with_shots, "S03", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S03", reviewer=rev)
    data = _report(film_with_shots, "S03_T01")
    assert (data["previous"], data["previous_kind"]) == ("S02_end.png", "designed end frame")
    assert "PREVIOUS SHOT, its designed end frame" in rev.calls[0][1]
    assert any("provisional" in n for n in data["notes"])


def test_previous_shot_check_skipped_is_printed_noted_and_told_to_the_model(film_with_shots, capsys):
    _take(film_with_shots, "S02", seconds=2.0)  # S01 has no take, and no end frame
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S02", reviewer=rev)
    msg = "previous-shot check skipped: S01 has no readable take or end frame"
    assert msg in capsys.readouterr().out and msg in _report(film_with_shots)["notes"]
    assert _report(film_with_shots)["previous"] is None
    prompt = rev.calls[0][1]
    assert "could not be compared" in prompt and "There is no previous shot" not in prompt


def test_the_first_shot_really_has_no_previous_shot(film_with_shots, capsys):
    _take(film_with_shots, "S01", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert "There is no previous shot to compare with." in rev.calls[0][1]
    assert "check skipped" not in capsys.readouterr().out


def _with_local_flag(monkeypatch, severity):
    from story_shorts import check_clip as cc
    from story_shorts.review import Flag

    real = cc.local_checks

    def checks(*a, **k):
        flags, metrics = real(*a, **k)
        return flags + [Flag("jump", severity, "sudden jump at 1.0s", 1.0)], metrics

    monkeypatch.setattr(cc, "local_checks", checks)


def test_a_local_high_flag_counts_and_turns_keep_into_fix(film_with_shots, monkeypatch):
    _take(film_with_shots, seconds=6.0)
    _with_local_flag(monkeypatch, "high")
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer({"verdict": "keep", "score": 8, "summary": "ok", "issues": []}))
    assert "QC: fix 8/10, 1 issues (1 high)" in _row(film_with_shots, "T01")
    data = _report(film_with_shots, "S01_T01")
    assert data["review"]["verdict"] == "keep"  # the model's own verdict stays
    assert data["adjusted_verdict"] == "fix" and "1 local" in data["verdict_change_reason"]
    assert data["summary"].startswith("fix 8/10")


def test_a_review_high_flag_also_turns_keep_into_fix(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    issue = {"t": 1.0, "category": "identity", "severity": "high", "what": "hat turns blue"}
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer({"verdict": "keep", "score": 7, "summary": "s", "issues": [issue]}))
    assert "QC: fix 7/10, 1 issues (1 high)" in _row(film_with_shots, "T01")


def test_keep_stands_with_only_medium_flags_and_local_flags_are_counted(film_with_shots, monkeypatch):
    _take(film_with_shots, seconds=6.0)
    _with_local_flag(monkeypatch, "medium")
    low = {"t": 1.0, "category": "scale", "severity": "low", "what": "tiny"}
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer({"verdict": "keep", "score": 9, "summary": "s", "issues": [low]}))
    assert "QC: keep 9/10, 2 issues (0 high)" in _row(film_with_shots, "T01")
    assert _report(film_with_shots, "S01_T01")["verdict_change_reason"] is None


def test_recheck_with_the_adjusted_phrase_leaves_one_phrase(film_with_shots, monkeypatch):
    _take(film_with_shots, seconds=6.0)
    _with_local_flag(monkeypatch, "high")
    keep_reply = {"verdict": "keep", "score": 8, "summary": "ok", "issues": []}
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(keep_reply))
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer({**keep_reply, "score": 9}))
    row = _row(film_with_shots, "T01")
    assert row.count("QC:") == 1 and "QC: fix 9/10, 1 issues (1 high)" in row


def test_the_prompt_has_a_verdict_rubric(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert '"keep" only when no issue is high' in prompt
    assert "trim or an edit would remove every high issue" in prompt
    assert "a high issue runs through the clip" in prompt and "cannot be rescued" in prompt


def test_references_are_not_trusted_over_the_model_sheet(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "anything that matches them is not a flaw" not in prompt
    assert "even when a reference shows it" in prompt and "Judge only the clip stills" in prompt


class _Sequence(FakeReviewer):
    def review(self, images, prompt, schema):
        self.reply = self.replies[len(self.calls)]
        return super().review(images, prompt, schema)


def test_takes_of_one_shot_are_ranked_in_a_closing_line(film_with_shots, capsys):
    for t in ("T01", "T02", "T03"):
        _take(film_with_shots, take=t, seconds=6.0)
    rev = _Sequence(None)
    rev.replies = [REPLY,
                   {"verdict": "keep", "score": 7, "summary": "s", "issues": []},
                   {"verdict": "keep", "score": 9, "summary": "s", "issues": []}]
    check_clip(film_with_shots, "S01", reviewer=rev)
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "ranking" in ln]
    assert len(lines) == 1 and lines[0].startswith("S01 ranking, best first: T03 (keep, 0 high, 9/10) > T02")
    assert lines[0].endswith("T01 (fix, 1 high, 6/10)")


def test_one_take_gets_no_ranking_line(film_with_shots, capsys):
    _take(film_with_shots, seconds=2.0)
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(REPLY))
    assert "ranking" not in capsys.readouterr().out


def test_the_style_lock_does_not_drag_in_the_cast(film_with_shots):
    """Every shot's prompt carries the style lock; only the characters the shot's own text names are shown."""
    _character(film_with_shots, "aa_cat")
    _character(film_with_shots, "zz_dog")
    _edit_spec(film_with_shots, "S01", action="The zz_dog sits.")
    f = film_with_shots / "05_prompts" / "S01.md"  # the expanded prompt names both, as a pasted lock would
    f.write_text(f.read_text(encoding="utf-8").replace("STYLE: STY", "STYLE: aa_cat and zz_dog"), encoding="utf-8")
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "zz_dog/pose-sheet.png" in prompt
    assert "CHARACTER MODEL SHEETS (each character's true design): aa_cat" not in prompt


def test_a_shots_sheets_choice_reaches_the_review(film_with_shots):
    _character(film_with_shots, "pip_robot", files=("character-sheet.png", "pose-sheet.png", "pose-sheet-no-hat.png"))
    _edit_spec(film_with_shots, "S01", characters=["pip_robot"], sheets={"pip_robot": "pose-sheet-no-hat.png"})
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert "pip_robot/pose-sheet-no-hat.png" in rev.calls[0][1]


# ---- detectors as pure functions of the per-frame difference series ----

def _series(n=72, base=1.0, seed=3):
    import numpy as np

    return np.abs(np.random.RandomState(seed).normal(base, base * 0.2, n))


def test_a_cut_in_a_busy_clip_is_a_jump():
    """The issue's case: a step of 17.7 where the steps around it are about 3 (the old rule needed 20.1)."""
    from story_shorts.check_clip import find_jumps

    d = _series(72, 3.0)
    d[40] = 17.7
    assert find_jumps(d, 24) == [round(41 / 24, 2)]


def test_fast_motion_on_alternate_frames_is_not_a_jump():
    import numpy as np

    from story_shorts.check_clip import find_jumps

    d = np.array([0.0, 14.0] * 36)
    assert find_jumps(d, 24) == []


def test_a_plain_cut_in_a_calm_clip_and_at_the_ends_are_jumps():
    from story_shorts.check_clip import find_jumps

    d = _series(72, 0.5)
    d[30] = 15.0
    d[1] = 14.0
    d[-2] = 16.0
    assert find_jumps(d, 24) == [round(2 / 24, 2), round(31 / 24, 2), round(71 / 24, 2)]


def test_a_uniformly_busy_series_has_no_jump():
    from story_shorts.check_clip import find_jumps

    assert find_jumps(_series(72, 13.0), 24) == []


def test_a_small_step_is_not_a_jump_whatever_its_neighbours():
    from story_shorts.check_clip import find_jumps

    d = _series(72, 0.1)
    d[30] = 6.0  # many times the neighbours, but under the absolute floor
    assert find_jumps(d, 24) == []


def test_jump_flags_are_capped_at_five():
    import numpy as np

    from story_shorts.check_clip import find_jumps, jump_flags

    d = np.zeros(120)
    d[10:110:10] = 20.0
    assert len(find_jumps(d, 24)) == 10 and len(jump_flags(find_jumps(d, 24))) == 5


def test_frozen_flags_follow_the_plan():
    import numpy as np

    from story_shorts.check_clip import frozen_flags

    d = np.concatenate([np.zeros(14), np.full(44, 3.0), np.zeros(14)])
    both = frozen_flags(d, 24, 3.0)
    assert [f.text for f in both] == ["frozen first half second", "frozen last half second"]
    assert [f.text for f in frozen_flags(d, 24, 3.0, hold_head=True)] == ["frozen last half second"]
    assert [f.text for f in frozen_flags(d, 24, 3.0, hold_tail=True)] == ["frozen first half second"]
    assert frozen_flags(d, 24, 3.0, hold_head=True, hold_tail=True) == []


def _smooth(seed, shape=(80, 45)):
    import numpy as np

    return np.kron(np.random.RandomState(seed).randint(0, 255, (8, 5)), np.ones((10, 9)))[:shape[0], :shape[1]]


def _blend(a, b, n, hold=10):
    return [a] * hold + [a + (b - a) * i / (n - 1) for i in range(n)] + [b] * hold


def test_a_cross_fade_between_two_pictures_is_a_dissolve():
    from story_shorts.check_clip import find_dissolves

    frames = _blend(_smooth(1), _smooth(2), 14)
    (t,) = find_dissolves(frames, 24)
    assert 10 / 24 <= t <= 24 / 24


def test_a_hard_cut_a_brightness_fade_and_a_fade_to_black_are_not_dissolves():
    import numpy as np

    from story_shorts.check_clip import find_dissolves

    a = _smooth(1)
    assert find_dissolves([a] * 20 + [_smooth(2)] * 20, 24) == []  # one big step: the jump rule's job
    assert find_dissolves([a * (1 - 0.8 * i / 29) for i in range(30)], 24) == []  # one picture dimming
    assert find_dissolves([a * (1 - i / 29) for i in range(30)], 24) == []  # to black
    assert find_dissolves([a] * 30, 24) == []
    pan = [np.roll(a, i, axis=1) for i in range(0, 30)]
    assert find_dissolves(pan, 24) == []  # a pan of one picture


def test_a_light_change_inside_one_picture_is_not_a_dissolve():
    """A lamp pool coming on, lights going out with one window staying lit, and an additive glow are the same
    picture lit differently (a planned light change), not two pictures."""
    import numpy as np

    from story_shorts.check_clip import find_dissolves

    a = _smooth(1)
    yy, xx = np.mgrid[0:80, 0:45]
    pool = np.exp(-(((yy - 40) / 15) ** 2 + ((xx - 22) / 10) ** 2))
    window = np.zeros_like(a)
    window[10:25, 30:40] = 1
    for b in (a * (1 + 2 * pool), a * (0.2 + 0.8 * window), a + 120 * pool):
        assert find_dissolves(_blend(a, b, 18), 24) == []


def test_a_short_blend_is_under_the_dissolve_length():
    from story_shorts.check_clip import find_dissolves

    assert find_dissolves(_blend(_smooth(1), _smooth(2), 4), 24) == []


# ---- planned holds ----

def test_a_frames_shot_with_an_end_frame_may_hold_its_tail(film_with_shots):
    """S02 has a designed start and end frame, so it may hold at either end: no frozen flag for the hold."""
    _take(film_with_shots, "S02", seconds=6.0, freeze_tail=1.0)
    check_clip(film_with_shots, "S02", local_only=True)
    assert [f for f in _flags(film_with_shots, "S02_T01") if f["category"] == "frozen"] == []


def test_a_shot_without_an_end_frame_still_gets_the_frozen_tail_flag(film_with_shots):
    _take(film_with_shots, "S01", seconds=6.0, freeze_tail=1.0)  # S01 has no frames at all
    check_clip(film_with_shots, "S01", local_only=True)
    assert [f["text"] for f in _flags(film_with_shots) if f["category"] == "frozen"] == ["frozen last half second"]


def test_planned_holds_by_route_start_chain_and_end_frame():
    from story_shorts.check_clip import planned_holds

    class Shot:
        route, frames, chain_from, chain_end = "frames", ["-", "x"], "S02", "e.png"

    assert planned_holds(Shot) == (True, True)
    Shot.chain_from, Shot.chain_end, Shot.frames = None, None, ["s.png"]
    assert planned_holds(Shot) == (True, False)
    Shot.route, Shot.frames = "blender", []
    assert planned_holds(Shot) == (False, False)


def test_a_planned_hold_is_a_parameter_of_local_checks(tmp_path):
    from story_shorts.check_clip import local_checks

    clip = make_clip(tmp_path / "t.mp4", seconds=6.0, freeze_tail=1.0)
    flags, _ = local_checks(clip, 7.0)
    assert any(f.category == "frozen" for f in flags)
    flags, _ = local_checks(clip, 7.0, hold_tail=True)
    assert not any(f.category == "frozen" for f in flags)


def test_a_clay_that_holds_its_ends_is_measured_like_the_take(tmp_path):
    from story_shorts.check_clip import clay_holds

    still = make_clip(tmp_path / "still.mp4", seconds=6.0, freeze_tail=1.0)
    moving = make_clip(tmp_path / "moving.mp4", seconds=6.0)
    assert clay_holds(still, 7.0) == (False, True)
    assert clay_holds(moving, 6.0) == (False, False)


def test_a_blender_take_holding_where_the_clay_holds_gets_no_frozen_flag(film, monkeypatch):
    from story_shorts import check_clip as cc
    from test_shot import _blender_film, _fake_clay

    root = film
    _blender_film(root, attach=[])
    p = _fake_clay(root, real_s=4.0, padded_s=4, clip=False)
    make_clip(p.mp4, seconds=3.0, freeze_tail=1.0, audio=False)
    f = root / "05_prompts" / "S04.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + "\n| T01 | 360p |  | api |\n", encoding="utf-8")
    make_clip(root / "06_generations" / "S04_T01_360p.mp4", seconds=3.0, freeze_tail=1.0)
    monkeypatch.setattr(cc, "clay_drift", lambda *a, **k: {"edge_corr": [1.0], "mean_edge_corr": 1.0, "offset_s": 0.0})
    cc.check_clip(root, "S04", local_only=True)
    assert [x for x in _flags(root, "S04_T01") if x["category"] == "frozen"] == []
    make_clip(p.mp4, seconds=4.0, audio=False)  # a clay that moves to the end: the take's hold is a real flag
    cc.check_clip(root, "S04", local_only=True)
    assert [x["text"] for x in _flags(root, "S04_T01") if x["category"] == "frozen"] == ["frozen last half second"]


# ---- the layout flag is a reason to look ----

def test_the_layout_flags_say_compare_with_the_clay():
    from story_shorts.check_clip import layout_timing_flags

    (high,) = layout_timing_flags({"mean_edge_corr": 0.1, "offset_s": 0.0})
    (med,) = layout_timing_flags({"mean_edge_corr": 0.25, "offset_s": 0.0})
    for f in (high, med):
        assert "compare the take with the clay" in f.text and "redrew" not in f.text


# ---- dense stills and the stills prompt ----

def test_dense_times_are_five_frames_around_each_time_capped_and_counted():
    from story_shorts.review import dense_times

    times, cut = dense_times([1.0], 3.0)
    assert times == [round(1.0 + k * 2 / 24, 2) for k in (-2, -1, 0, 1, 2)] and cut == 0
    times, cut = dense_times([0.0, 2.9], 3.0)  # clamped into the clip, no duplicates
    assert min(times) >= 0 and max(times) <= 2.95 and len(times) == len(set(times))
    many, cut = dense_times([0.5 * i + 0.1 for i in range(1, 9)], 10.0, limit=12)
    assert len(many) == 12 and cut > 0
    skipped, _ = dense_times([1.0], 3.0, exclude=[1.0])
    assert 1.0 not in skipped and len(skipped) == 4


@pytest.mark.ffmpeg
def test_stills_at_returns_one_jpeg_per_time(tmp_path):
    from story_shorts.review import stills_at

    clip = make_clip(tmp_path / "c.mp4", seconds=2.0)
    out = stills_at(clip, [0.5, 1.0])
    assert [t for t, _ in out] == [0.5, 1.0] and all(b[:2] == b"\xff\xd8" for _, b in out)


def _with_jump_flags(monkeypatch, *times):
    from story_shorts import check_clip as cc
    from story_shorts.review import Flag

    real = cc.local_checks

    def checks(*a, **k):
        flags, metrics = real(*a, **k)
        return flags + [Flag("jump", "high", f"sudden jump at {t}s", t) for t in times], metrics

    monkeypatch.setattr(cc, "local_checks", checks)


def test_a_local_jump_adds_close_up_stills_and_the_legend_stays_in_step(film_with_shots, monkeypatch):
    _take(film_with_shots, seconds=2.0)
    plain = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=plain)
    _with_jump_flags(monkeypatch, 1.25)
    _take(film_with_shots, take="T02", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", take="T02", reviewer=rev)
    images, prompt = rev.calls[0]
    assert len(images) == len(plain.calls[0][0]) + 5
    legend = [ln for ln in prompt.splitlines() if ln[:1].isdigit() and ". " in ln[:4]]
    assert len(images) == len(legend) and sum("CLIP close-up" in ln for ln in legend) == 5
    assert "close-up" in prompt and "teleport" in prompt


def test_the_close_up_stills_are_capped_and_the_report_says_so(film_with_shots, monkeypatch):
    _with_jump_flags(monkeypatch, 0.3, 0.8, 1.3, 1.8)
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    legend = [ln for ln in rev.calls[0][1].splitlines() if ln[:1].isdigit() and ". " in ln[:4]]
    assert len(rev.calls[0][0]) == len(legend) and sum("CLIP close-up" in ln for ln in legend) <= 12
    assert any("close-up stills" in n and "left out" in n for n in _report(film_with_shots, "S01_T01")["notes"])


def test_the_prompt_says_what_sparse_stills_can_and_cannot_show(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "Compare each still with the one before it" not in prompt
    assert "half a second apart" in prompt and "it did not teleport" in prompt
    assert "two or more" in prompt


# ---- a high issue is confirmed on dense stills before it stands ----

class _TwoStep(FakeReviewer):
    """First call: `reply`; later calls: the next of `confirms` (or raise it)."""

    def __init__(self, reply, confirms):
        super().__init__(reply)
        self.confirms = list(confirms)

    def review(self, images, prompt, schema):
        if not self.calls:
            return super().review(images, prompt, schema)
        self.calls.append((list(images), prompt))
        c = self.confirms.pop(0)
        if isinstance(c, Exception):
            raise c
        return c


PERM = {"verdict": "reject", "score": 4, "summary": "pop",
        "issues": [{"t": 1.0, "category": "object_permanence", "severity": "high", "what": "lamp flickers"},
                   {"t": 1.5, "category": "logic_physics", "severity": "high", "what": "cup floats"},
                   {"t": 0.5, "category": "identity", "severity": "high", "what": "hat blue"}]}


def test_a_withdrawn_high_issue_is_kept_but_lowered_and_no_longer_counts(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    rev = _TwoStep(PERM, [{"results": [{"index": 1, "confirmed": False, "reason": "it moved"},
                                       {"index": 2, "confirmed": True, "reason": "still floats"}]}])
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert len(rev.calls) == 2  # at most one extra call
    data = _report(film_with_shots, "S01_T01")
    door = next(f for f in data["flags"] if "lamp flickers" in f["text"])
    assert door["severity"] == "low" and "withdrawn" in door["text"]
    cup = next(f for f in data["flags"] if "cup floats" in f["text"])
    assert cup["severity"] == "high" and "withdrawn" not in cup["text"]
    assert "QC: reject 4/10, 3 issues (2 high)" in _row(film_with_shots, "T01")  # cup and hat
    assert data["confirmation"]["status"] == "done"
    assert [r["confirmed"] for r in data["confirmation"]["issues"]] == [False, True]
    assert [s["usd"] for s in spend_lines(film_with_shots)] == [0.01, 0.01]
    images, prompt = rev.calls[1]
    assert "lamp flickers" in prompt and "hat blue" not in prompt and images


def test_the_confirmation_call_sees_the_previous_shot(film_with_shots):
    """A difference from the previous shot cannot be seen between neighbouring frames of this clip, so the
    confirmation call gets the PREVIOUS SHOT image and is told to judge such an issue against it."""
    _take(film_with_shots, "S01", seconds=2.0)
    _take(film_with_shots, "S02", seconds=2.0)
    reply = {"verdict": "keep", "score": 8, "summary": "s", "issues": [
        {"t": 0.0, "category": "set_continuity", "severity": "high", "what": "window drawn differently"}]}
    rev = _TwoStep(reply, [{"results": [{"index": 1, "confirmed": True, "reason": "it differs from the image"}]}])
    check_clip(film_with_shots, "S02", reviewer=rev)
    images, prompt = rev.calls[1]
    assert "PREVIOUS SHOT" in prompt and "against that image" in prompt
    # the legend and the images stay in step: close-ups, the clip's first, middle and last frame, the previous shot
    assert len(images) == prompt.count("CLIP close-up frame at") + 3 + 1
    assert "(1 high)" in _row(film_with_shots, "T01", "S02")


def test_the_confirmation_call_has_no_previous_shot_when_there_is_none(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    reply = {"verdict": "keep", "score": 8, "summary": "s", "issues": [PERM["issues"][0]]}
    rev = _TwoStep(reply, [{"results": [{"index": 1, "confirmed": False, "reason": "moved"}]}])
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert "PREVIOUS SHOT" not in rev.calls[1][1]


def test_withdrawing_every_high_issue_lets_keep_stand(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    one = {"verdict": "keep", "score": 8, "summary": "s", "issues": [PERM["issues"][0]]}
    rev = _TwoStep(one, [{"results": [{"index": 1, "confirmed": False, "reason": "moved"}]}])
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert "QC: keep 8/10, 1 issues (0 high)" in _row(film_with_shots, "T01")


def test_a_failed_confirmation_leaves_the_first_review_standing(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    rev = _TwoStep(PERM, [RuntimeError("quota")])
    check_clip(film_with_shots, "S01", reviewer=rev)
    data = _report(film_with_shots, "S01_T01")
    assert data["confirmation"]["status"] == "failed" and "quota" in data["confirmation"]["reason"]
    assert any("confirmation" in n and "failed" in n for n in data["notes"])
    assert sum(1 for f in data["flags"] if f["severity"] == "high") == 3
    assert [s["usd"] for s in spend_lines(film_with_shots)] == [0.01]  # nothing billed for the failed call
    assert "QC: reject 4/10, 3 issues (3 high)" in _row(film_with_shots, "T01")


def test_a_close_up_extraction_failure_leaves_the_first_review_standing(film_with_shots, monkeypatch):
    from story_shorts import check_clip as module

    real = module.stills_at

    def boom(clip, times):
        if not times:
            return real(clip, times)
        raise RuntimeError("ffmpeg failed")

    monkeypatch.setattr(module, "stills_at", boom)
    _take(film_with_shots, seconds=6.0)
    rev = _TwoStep(PERM, [])
    check_clip(film_with_shots, "S01", reviewer=rev)
    data = _report(film_with_shots, "S01_T01")
    assert data["confirmation"]["status"] == "failed" and "ffmpeg" in data["confirmation"]["reason"]
    assert len(rev.calls) == 1 and sum(1 for f in data["flags"] if f["severity"] == "high") == 3
    assert [s["usd"] for s in spend_lines(film_with_shots)] == [0.01]  # the extra call was never made


def test_a_billed_but_unusable_confirmation_is_recorded_as_spend(film_with_shots):
    from story_shorts.review import ReviewFailed

    _take(film_with_shots, seconds=2.0)
    check_clip(film_with_shots, "S01", reviewer=_TwoStep(PERM, [ReviewFailed("bad reply", billed=True)]))
    assert [s["usd"] for s in spend_lines(film_with_shots)] == [0.01, 0.01]
    assert _report(film_with_shots, "S01_T01")["confirmation"]["status"] == "failed"


def test_issues_in_other_categories_cost_no_extra_call(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)  # a high identity issue only
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert len(rev.calls) == 1 and "confirmation" not in _report(film_with_shots, "S01_T01")


def test_a_medium_or_untimed_issue_is_not_sent_for_confirmation(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    reply = {"verdict": "fix", "score": 6, "summary": "s", "issues": [
        {"t": 1.0, "category": "object_permanence", "severity": "medium", "what": "m"},
        {"category": "set_continuity", "severity": "high", "what": "no time"}]}
    rev = FakeReviewer(reply)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert len(rev.calls) == 1


def test_the_dry_run_says_a_take_with_a_high_issue_costs_one_more(film_with_shots, monkeypatch, capsys):
    _take(film_with_shots, "S01", seconds=1.0)
    _no_key(film_with_shots, monkeypatch)
    assert main(["check-clip", "S01", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Total US$0.01" in out and "one more review call" in out
    assert main(["check-clip", "S01", "--local-only", "--dry-run"]) == 0
    assert "one more review call" not in capsys.readouterr().out


def test_an_unreadable_newest_take_of_the_previous_shot_does_not_stop_the_check(film_with_shots):
    """shot keeps a take it could not probe, so a garbage file can be the newest take of the previous shot."""
    _take(film_with_shots, "S01", take="T01", seconds=2.0)
    bad = film_with_shots / "06_generations" / "S01_T02_360p.mp4"
    bad.write_bytes(b"not a video")
    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip(chr(10)) + chr(10) + "| T02 | 360p |  | api |" + chr(10), encoding="utf-8")
    _take(film_with_shots, "S02", seconds=2.0)
    check_clip(film_with_shots, "S02", local_only=True)
    data = _report(film_with_shots)
    assert data["previous"] == "S01_T01_360p.mp4"
    assert any("S01_T02_360p.mp4" in n and "unreadable" in n for n in data["notes"])


# ======== round 2 ========

# ---- the dissolve check is advisory, one short window, on encoded clips ----

W, H, FPS = 360, 640, 24


def _world(seed, width=1600):
    """A wide smooth, high-contrast picture: blurred noise and hard-edged shapes (contrast x2.2), like a set."""
    import cv2
    import numpy as np

    rs = np.random.RandomState(seed)
    base = cv2.GaussianBlur(rs.rand(H // 16, width // 16).astype(np.float32), (0, 0), 1.5)
    base = cv2.resize(base, (width, H), interpolation=cv2.INTER_CUBIC)
    img = 60 + 100 * (base - base.min()) / (base.max() - base.min() + 1e-6)
    for _ in range(40):
        x, y, w, h, g = rs.randint(0, width), rs.randint(0, H), rs.randint(20, 160), rs.randint(20, 160), rs.randint(30, 220)
        if rs.rand() < 0.5:
            cv2.rectangle(img, (x, y), (x + w, y + h), float(g), -1)
        else:
            cv2.circle(img, (x, y), w // 2, float(g), -1)
    return np.clip((img - 110) * 2.2 + 128, 0, 255).astype(np.float32)


def _view(world, i, speed):
    x = int(round(i * speed)) % (world.shape[1] - W)
    return world[:, x:x + W]


def _encode(path, frames, audio=True, gop=None, crf=20):
    """Write grey frames through ffmpeg the way a take is written: H.264, yuv420p, with a sine track. `gop`: the
    distance between keyframes (ffmpeg's -g)."""
    import subprocess

    import numpy as np

    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={len(frames) / FPS}"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf)] + (["-g", str(gop)] if gop else []) + (["-c:a", "aac", "-shortest"] if audio else []) + [str(path)]
    data = b"".join(np.clip(f, 0, 255).astype(np.uint8).tobytes() for f in frames)
    r = subprocess.run(cmd, input=data, capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-300:]
    return path


def _dissolve_flags(clip):
    from story_shorts.check_clip import local_checks

    flags, metrics = local_checks(clip, 4.0)
    return [f for f in flags if f.category == "dissolve"], flags, metrics


@pytest.mark.ffmpeg
def test_a_half_second_cross_fade_clip_gets_a_medium_dissolve_flag_and_no_high_one(tmp_path):
    from helpers import make_dissolve_clip

    dis, flags, metrics = _dissolve_flags(make_dissolve_clip(tmp_path / "d.mp4"))
    assert [f.severity for f in dis] == ["medium"]
    assert dis[0].text == f"possible dissolve or double exposure around {dis[0].at}s: step through the frames around it"
    assert 1.0 <= dis[0].at <= 1.6 and metrics["dissolves_s"] == [dis[0].at]
    assert not any(f.severity == "high" for f in flags if f.category == "dissolve")


@pytest.mark.ffmpeg
def test_a_half_second_cross_fade_of_two_pictures_on_a_still_camera_is_flagged_medium(tmp_path):
    a, b = _world(1), _world(2)
    frames = [_view(a, 0, 0) * (1 - w) + _view(b, 0, 0) * w
              for w in (min(max((i - 36) / 12, 0.0), 1.0) for i in range(96))]
    dis, _, _ = _dissolve_flags(_encode(tmp_path / "x.mp4", frames))
    assert [f.severity for f in dis] == ["medium"] and 1.5 <= dis[0].at <= 2.0


@pytest.mark.ffmpeg
@pytest.mark.parametrize("speed", [1.0, 2.0])
@pytest.mark.parametrize("seed", range(1, 9))
def test_a_pan_of_one_smooth_high_contrast_picture_has_no_dissolve_flag(tmp_path, seed, speed):
    wld = _world(seed)
    dis, _, _ = _dissolve_flags(_encode(tmp_path / "p.mp4", [_view(wld, i, speed) for i in range(96)]))
    assert dis == []


@pytest.mark.ffmpeg
@pytest.mark.parametrize("seed", [1, 2, 4])
def test_a_uniform_fade_and_a_fade_to_black_on_a_moving_shot_have_no_dissolve_flag(tmp_path, seed):
    wld = _world(seed)

    def ramp(i):  # one second, from 1.5 s
        return min(max((i - 36) / 24, 0.0), 1.0)

    dim = [_view(wld, i, 2.0) * (1 - 0.6 * ramp(i)) for i in range(96)]
    black = [_view(wld, i, 2.0) * (1 - ramp(i)) for i in range(96)]
    assert _dissolve_flags(_encode(tmp_path / "dim.mp4", dim))[0] == []
    assert _dissolve_flags(_encode(tmp_path / "black.mp4", black))[0] == []


def test_the_dissolve_check_has_four_windows():
    from story_shorts import check_clip as cc

    assert cc.DISSOLVE_WINDOWS_S == (0.3, 0.5, 0.75, 1.0) and not hasattr(cc, "DISSOLVE_S")


def test_a_medium_dissolve_flag_never_turns_keep_into_fix(film_with_shots, monkeypatch):
    """The only local flag is a dissolve flag: adjusted_verdict counts high flags only, so keep stands."""
    from story_shorts import check_clip as cc
    from story_shorts.review import Flag

    _take(film_with_shots, seconds=6.0)
    real = cc.local_checks
    monkeypatch.setattr(cc, "local_checks", lambda *a, **k: (
        [Flag("dissolve", "medium", "possible dissolve or double exposure around 1.0s: step through the frames around it", 1.0)],
        real(*a, **k)[1]))
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer({"verdict": "keep", "score": 8, "summary": "ok", "issues": []}))
    assert "QC: keep 8/10, 1 issues (0 high)" in _row(film_with_shots, "T01")
    assert _report(film_with_shots, "S01_T01")["verdict_change_reason"] is None
    assert cc.adjusted_verdict("keep", 0, 0) == ("keep", None)


@pytest.mark.ffmpeg
def test_a_real_cross_fade_take_keeps_its_keep_verdict(film_with_shots):
    from helpers import make_dissolve_clip

    make_dissolve_clip(film_with_shots / "06_generations" / "S01_T01_360p.mp4", seconds=6.0)
    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + "\n| T01 | 360p |  | api |\n", encoding="utf-8")
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer({"verdict": "keep", "score": 8, "summary": "ok", "issues": []}))
    data = _report(film_with_shots, "S01_T01")
    assert any(f["category"] == "dissolve" and f["severity"] == "medium" for f in data["flags"])
    assert data["adjusted_verdict"] == "keep"


# ---- a planned hold of any length: how long is it ----

def _held_clip(path, head_s=0.0, tail_s=0.0, seconds=6.0):
    """An encoded 6 s pan whose first `head_s` and last `tail_s` seconds are one frame held."""
    wld = _world(3)
    n, nh, nt = int(seconds * FPS), round(head_s * FPS), round(tail_s * FPS)
    return _encode(path, [_view(wld, min(max(i, nh), n - 1 - nt), 3.0) for i in range(n)])


def _frozen(flags):
    return [f for f in flags if f.category == "frozen"]


@pytest.mark.ffmpeg
def test_the_report_has_the_still_run_at_each_end_for_every_take(tmp_path):
    from story_shorts.check_clip import local_checks

    _, m = local_checks(_held_clip(tmp_path / "a.mp4", head_s=0.5, tail_s=2.0), 6.0)
    assert 0.4 <= m["held_head_s"] <= 0.6 and 1.9 <= m["held_tail_s"] <= 2.1
    _, m = local_checks(_held_clip(tmp_path / "b.mp4"), 6.0)
    assert m["held_head_s"] == 0.0 and m["held_tail_s"] == 0.0


@pytest.mark.ffmpeg
def test_a_planned_short_hold_is_clean_and_a_planned_3_second_hold_is_flagged_with_its_length(tmp_path):
    from story_shorts.check_clip import local_checks

    flags, _ = local_checks(_held_clip(tmp_path / "s.mp4", tail_s=0.6), 6.0, hold_tail=True)
    assert _frozen(flags) == []
    flags, m = local_checks(_held_clip(tmp_path / "l.mp4", tail_s=3.0), 6.0, hold_tail=True)
    (f,) = _frozen(flags)
    assert f.severity == "medium" and 2.9 <= m["held_tail_s"] <= 3.1
    assert f.text == (f"holds still for the last {m['held_tail_s']:.1f}s (a hold is planned there; over 1.5s is long, "
                      "check it is wanted)")
    assert 2.9 <= f.at <= 3.1


@pytest.mark.ffmpeg
def test_a_planned_head_hold_is_measured_the_same_way(tmp_path):
    from story_shorts.check_clip import local_checks

    assert _frozen(local_checks(_held_clip(tmp_path / "s.mp4", head_s=0.6), 6.0, hold_head=True)[0]) == []
    flags, m = local_checks(_held_clip(tmp_path / "l.mp4", head_s=2.0), 6.0, hold_head=True)
    (f,) = _frozen(flags)
    assert f.text.startswith(f"holds still for the first {m['held_head_s']:.1f}s (a hold is planned there") and f.at == 0.0


@pytest.mark.ffmpeg
def test_a_hold_that_is_not_planned_is_flagged_as_before(tmp_path):
    from story_shorts.check_clip import local_checks

    flags, _ = local_checks(_held_clip(tmp_path / "u.mp4", head_s=0.6, tail_s=3.0), 6.0)
    assert [f.text for f in _frozen(flags)] == ["frozen first half second", "frozen last half second"]


@pytest.mark.ffmpeg
def test_the_still_run_lengths_reach_the_saved_report(film_with_shots):
    _held_clip(film_with_shots / "06_generations" / "S01_T01_360p.mp4", tail_s=2.0)
    check_clip(film_with_shots, "S01", local_only=True)
    local = _report(film_with_shots, "S01_T01")["local"]
    assert 1.9 <= local["held_tail_s"] <= 2.1 and local["held_head_s"] == 0.0


# ---- the model sheets sent are in the report ----

def test_the_report_lists_the_model_sheets_sent_with_the_review(film_with_shots):
    _character(film_with_shots)
    _edit_spec(film_with_shots, "S01", action="The pip_robot walks.")
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert _report(film_with_shots, "S01_T01")["model_sheets"] == ["02_references/characters/pip_robot/pose-sheet.png"]
    assert "CHARACTER MODEL SHEETS (each character's true design): pip_robot/pose-sheet.png" in rev.calls[0][1]


def test_a_review_with_no_character_has_an_empty_sheet_list(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(REPLY))
    assert _report(film_with_shots, "S01_T01")["model_sheets"] == []


# ---- close-ups never go past the end of the video ----

def _long_audio_clip(path, video_s=2.0, audio_s=3.0):
    import subprocess

    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=180x320:rate=24:duration={video_s}",
                        "-f", "lavfi", "-i", f"sine=frequency=440:duration={audio_s}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-300:]
    return path


def test_close_ups_of_a_clip_whose_audio_outlasts_its_video_are_all_different_frames(film_with_shots, monkeypatch):
    _long_audio_clip(film_with_shots / "06_generations" / "S01_T01_360p.mp4")
    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + "\n| T01 | 360p |  | api |\n", encoding="utf-8")
    _with_jump_flags(monkeypatch, 1.95)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    data = _report(film_with_shots, "S01_T01")
    assert data["local"]["duration_s"] == 3.0 and data["local"]["video_s"] == 2.0
    images, prompt = rev.calls[0]
    legend = [ln for ln in prompt.splitlines() if ln[:1].isdigit() and ". " in ln[:4]]
    assert len(images) == len(legend)
    close = [(float(ln.split(" at ")[1].split("s")[0]), img) for ln, img in zip(legend, images) if "close-up" in ln]
    assert close and max(t for t, _ in close) < 2.0
    assert len({img for _, img in close}) == len(close)  # no two close-ups are one frame under two times
    plain = [(float(ln.split(" at ")[1].split("s")[0]), img) for ln, img in zip(legend, images) if "CLIP frame at" in ln]
    assert max(t for t, _ in plain) < 2.0 and len({img for _, img in plain}) == len(plain)


def test_the_plain_stills_stop_at_the_end_of_the_video(tmp_path):
    from story_shorts.review import stills, video_seconds

    clip = _long_audio_clip(tmp_path / "a.mp4")
    assert 1.9 <= video_seconds(clip) <= 2.1
    assert max(t for t, _ in stills(clip)) < 2.0


# ---- an unreadable previous take ----

def _bad_take(root, sid="S01", take="T02"):
    (root / "06_generations" / f"{sid}_{take}_360p.mp4").write_bytes(b"not a video")
    f = root / "05_prompts" / f"{sid}.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + f"\n| {take} | 360p |  | api |\n", encoding="utf-8")


def test_a_note_about_an_unreadable_take_is_one_line(film_with_shots, monkeypatch):
    from story_shorts import check_clip as cc

    _bad_take(film_with_shots)
    monkeypatch.setattr(cc, "_last_frame_of", lambda *a: (_ for _ in ()).throw(
        ProjectError("moov atom not found\n[in#0 @ 0x1] Error opening input:\n   Invalid data")))
    notes = []
    cc.previous_picture(film_with_shots, "S01", film_with_shots / "qc" / "clips", notes)
    assert notes and all("\n" not in n for n in notes)
    assert "moov atom not found [in#0 @ 0x1] Error opening input: Invalid data" in notes[0]


def test_the_notes_of_an_unreadable_take_stay_on_one_line_in_the_saved_report(film_with_shots):
    _take(film_with_shots, "S01", take="T01", seconds=2.0)
    _bad_take(film_with_shots)
    _take(film_with_shots, "S02", seconds=2.0)
    check_clip(film_with_shots, "S02", local_only=True)
    md = (film_with_shots / "qc" / "clips" / "S02_T01.md").read_text(encoding="utf-8")
    bullets = [ln for ln in md.splitlines() if "unreadable" in ln]
    assert len(bullets) == 1 and bullets[0].startswith("- previous shot: S01_T02_360p.mp4 is unreadable")


def test_when_no_take_of_the_previous_shot_can_be_read_it_says_no_readable_take(film_with_shots, capsys):
    _bad_take(film_with_shots, take="T01")  # S01's only take is garbage, and it has no end frame
    _take(film_with_shots, "S02", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S02", reviewer=rev)
    notes = _report(film_with_shots)["notes"]
    assert any("S01_T01_360p.mp4 is unreadable" in n for n in notes)
    assert "previous-shot check skipped: S01 has no readable take or end frame" in notes
    assert "no readable take or end frame" in rev.calls[0][1] and "has no take or end frame" not in rev.calls[0][1]


def test_an_older_take_used_because_the_newer_one_is_unreadable_is_called_older(film_with_shots):
    _take(film_with_shots, "S01", take="T01", seconds=2.0)
    _bad_take(film_with_shots)  # T02 is the newest and unreadable
    _take(film_with_shots, "S02", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S02", reviewer=rev)
    data = _report(film_with_shots)
    assert (data["previous"], data["previous_kind"]) == ("S01_T01_360p.mp4", "older take not yet kept")
    prompt = rev.calls[0][1]
    assert "an older take of shot S01" in prompt and "a newer take could not be read" in prompt
    assert "the newest take of shot S01" not in prompt
    assert "PREVIOUS SHOT, last frame of its older take T01 (not yet kept; a newer take was unreadable)" in prompt
    assert any("older take not yet kept" in n and "provisional" in n for n in data["notes"])


def test_the_newest_take_is_still_called_the_newest_when_it_is_readable(film_with_shots):
    _take(film_with_shots, "S01", take="T01", seconds=2.0)
    _take(film_with_shots, "S01", take="T02", seconds=2.0)
    _take(film_with_shots, "S02", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S02", reviewer=rev)
    assert _report(film_with_shots)["previous_kind"] == "newest take not yet kept"
    assert "the newest take of shot S01" in rev.calls[0][1]


# ---- the ranking line prints when takes are checked one by one ----

def test_two_takes_checked_in_two_calls_give_a_ranking_on_the_second(film_with_shots, capsys):
    _take(film_with_shots, take="T01", seconds=6.0)
    _take(film_with_shots, take="T02", seconds=6.0)
    check_clip(film_with_shots, "S01", take="T01", reviewer=FakeReviewer(REPLY))
    assert "ranking" not in capsys.readouterr().out  # one report: nothing to rank
    check_clip(film_with_shots, "S01", take="T02",
               reviewer=FakeReviewer({"verdict": "keep", "score": 9, "summary": "s", "issues": []}))
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "ranking" in ln]
    assert len(lines) == 1 and lines[0].startswith("S01 ranking, best first: T02 (keep, 0 high, 9/10) > T01")
    assert lines[0].endswith("T01 (fix, 1 high, 6/10)")


def test_a_report_that_cannot_be_read_is_left_out_of_the_ranking(film_with_shots, capsys):
    _take(film_with_shots, take="T01", seconds=6.0)
    _take(film_with_shots, take="T02", seconds=6.0)
    _take(film_with_shots, take="T03", seconds=6.0)
    check_clip(film_with_shots, "S01", take="T01", reviewer=FakeReviewer(REPLY))
    (film_with_shots / "qc" / "clips" / "S01_T02.json").write_text("{broken", encoding="utf-8")
    capsys.readouterr()
    check_clip(film_with_shots, "S01", take="T03", reviewer=FakeReviewer(REPLY))
    (line,) = [ln for ln in capsys.readouterr().out.splitlines() if "ranking" in ln]
    assert "T02" not in line and "T01" in line and "T03" in line


def test_another_shots_reports_are_not_ranked_in(film_with_shots, capsys):
    _take(film_with_shots, "S01", seconds=2.0)
    _take(film_with_shots, "S02", seconds=2.0)
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(REPLY))
    check_clip(film_with_shots, "S02", reviewer=FakeReviewer(REPLY))
    assert "ranking" not in capsys.readouterr().out


# ======== round 3 ========

# ---- the dissolve windows, set from a real film's takes ----

def _fade_frames(a, b, fade_s, start=36, total=120):
    """A still camera on picture `a` that cross-fades to `b` over `fade_s` seconds from frame `start`."""
    n = max(2, round(fade_s * FPS))
    return [_view(a, 0, 0) * (1 - w) + _view(b, 0, 0) * w
            for w in (min(max((i - start) / n, 0.0), 1.0) for i in range(total))]


@pytest.mark.ffmpeg
@pytest.mark.parametrize("fade_s", [0.3, 1.0])
def test_a_cross_fade_of_a_third_of_a_second_and_one_of_a_second_each_get_one_dissolve_flag(tmp_path, fade_s):
    from story_shorts.check_clip import find_dissolves, frame_series

    clip = _encode(tmp_path / "x.mp4", _fade_frames(_world(1), _world(2), fade_s))
    dis, _, metrics = _dissolve_flags(clip)
    assert [f.severity for f in dis] == ["medium"] and metrics["dissolves_s"] == [dis[0].at]
    assert 1.5 <= dis[0].at <= 2.5
    if fade_s == 1.0:  # the 0.3 s window alone, which is all there was before, misses a one-second fade
        _, fps, _, small = frame_series(clip, pictures=True)
        assert find_dissolves(small, fps, windows=(0.3,)) == []


def test_stretches_that_overlap_or_touch_are_one_dissolve_whichever_window_found_them():
    from story_shorts.check_clip import find_dissolves

    a, b = _smooth(1), _smooth(2)
    one = _blend(a, b, 24, hold=10)
    (mid,) = find_dissolves(one, 24)  # found by several windows: one time, the middle of the merged stretch
    assert 10 / 24 <= mid <= 34 / 24
    two = _blend(a, b, 24, hold=30) + _blend(b, _smooth(3), 24, hold=30)[30:]
    times = find_dissolves(two, 24)
    assert len(times) == 2 and times[1] - times[0] > 1.5  # two fades with a hold between stay two


@pytest.mark.ffmpeg
def test_a_pan_at_3_px_a_frame_over_a_high_contrast_picture_is_a_known_false_dissolve_flag(tmp_path):
    """Pinned, not wanted: the 0.3 s window flags 5 of the 8 test pictures at 3 px a frame (3 of 8 at 4 px; none at 1
    and 2 px). The flag is medium and a reason to look, and the reviewer's text names a pan as a false trigger. If
    this stops being flagged, the check got better: update this test and the three texts."""
    wld = _world(3)
    dis, flags, _ = _dissolve_flags(_encode(tmp_path / "p.mp4", [_view(wld, i, 3.0) for i in range(96)]))
    assert dis and {f.severity for f in dis} == {"medium"} and not any(f.severity == "high" for f in flags)


def _dark_and_bright(seed_dark=1, seed_bright=2):
    """Two pictures of different content, one dark and one much brighter: a dark room and a bright street."""
    return _world(seed_dark) * 0.3, 90 + _world(seed_bright) * 0.6


@pytest.mark.ffmpeg
@pytest.mark.parametrize("pair", [(1, 2), (2, 1)])
def test_a_short_cross_fade_from_a_dark_picture_to_a_bright_one_is_flagged(tmp_path, pair):
    """The light rule belongs to the longer windows only: the 0.3 s window flagged this before round 3, and a rule
    that clears it loses a real cross-fade (a dark interior to a bright exterior)."""
    dark, bright = _dark_and_bright(*pair)
    frames = _fade_frames(dark, bright, 0.3)
    dis, _, _ = _dissolve_flags(_encode(tmp_path / "db.mp4", frames))
    assert [f.severity for f in dis] == ["medium"] and 1.4 <= dis[0].at <= 2.2


@pytest.mark.ffmpeg
@pytest.mark.parametrize("direction", ["dark to bright", "bright to dark"])
def test_a_one_second_cross_fade_between_a_darker_and_a_brighter_picture_is_a_known_miss(tmp_path, direction):
    """KNOWN MISS of the longer windows (0.5, 0.75 and 1.0 s), named in the three dissolve texts: nearly every pixel
    gets brighter (or darker), so DISSOLVE_LIGHT reads the fade as a light change of one picture and clears it. The
    0.3 s window has no such rule (see the test above). If this starts being flagged, the check got better: update
    this test and the three texts."""
    dark, bright = _dark_and_bright()
    a, b = (dark, bright) if direction == "dark to bright" else (bright, dark)
    dis, _, _ = _dissolve_flags(_encode(tmp_path / "db.mp4", _fade_frames(a, b, 1.0)))
    assert dis == []


def test_two_stretches_that_touch_without_overlapping_are_one_dissolve(monkeypatch):
    from story_shorts import check_clip as cc

    def stretches(windows_found):
        monkeypatch.setattr(cc, "_blend_stretches", lambda frames, n, **limits: windows_found.get(n, []))
        return cc.find_dissolves([None] * 100, 24, windows=(0.3, 0.5))

    assert stretches({7: [(10, 20)], 12: [(21, 40)]}) == [round(25 / 24, 2)]  # frame 21 follows frame 20: one
    assert len(stretches({7: [(10, 20)], 12: [(22, 40)]})) == 2  # one frame apart: two


# ---- what the three texts say about the dissolve flag ----

DISSOLVE_SENTENCES = [
    "The flag is `medium`: a reason to step through the frames, not a verdict, and it never turns `keep` into `fix`.",
    "It finds a cross-fade of about 0.3 to 1 s between two clearly different pictures (30 or more grey levels apart) "
    "on a still camera; at 40 grey levels it finds one up to about 1.5 s, and at 60 up to about 2.5 s.",
    "It can miss a cross-fade between similar pictures (the same palette or the same set), a cross-fade slower than "
    "about half a second between a darker and a brighter picture, a slower fade, a ghost that fades in and out "
    "again, and a fade on a moving shot.",
    "It can be raised when there is no dissolve by a pan over a high-contrast picture, a fade or a brightness change "
    "on a moving shot, and a strong light change in one picture.",
    "The thresholds were set on synthetic clips; the window lengths were checked on one film's 62 real takes (one "
    "real dissolve, found by the 0.5, 0.75 and 1.0 s windows and missed by the 0.3 s one alone; no window flagged "
    "any of the other 61).",
]


def _plain(text):
    import re

    return " ".join(re.sub(r"(?m)^\s*#\s?", "", text).split())


def _reviewer_bullet(name):
    """The sub-bullet of the reviewer skill that starts with `name` under "`check-clip` measures for free"."""
    from conftest import PLUGIN

    lines = (PLUGIN / "skills" / "reviewer" / "SKILL.md").read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(f"  - `{name}`"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith(("  - ", "- ", "#", "Then "))), len(lines))
    return "\n".join(lines[start:end])


def test_the_comment_the_docstring_and_the_reviewer_bullet_say_the_same_about_the_dissolve_flag():
    import inspect

    from story_shorts import check_clip as cc

    src = inspect.getsource(cc)
    comment = _plain(src[src.index("# Dissolve check, advisory."):src.index("DISSOLVE_WINDOWS_S =")])
    doc = _plain(cc.find_dissolves.__doc__)
    bullet = _plain(_reviewer_bullet("dissolve"))
    for sentence in DISSOLVE_SENTENCES:
        for where, text in (("comment", comment), ("docstring", doc), ("reviewer bullet", bullet)):
            assert sentence in text, f"{where} lacks: {sentence}"
    assert "have not been checked against real takes" not in comment + doc + bullet


def test_the_reviewer_bullet_names_the_false_triggers_and_the_miss_on_similar_pictures():
    bullet = _reviewer_bullet("dissolve")
    assert bullet.startswith("  - `dissolve`") and "A `frozen` flag" not in bullet
    for named in ("a pan over a high-contrast picture", "a fade or a brightness change on a moving shot",
                  "a strong light change in one picture", "a cross-fade between similar pictures"):
        assert named in bullet
    assert "never turns `keep` into `fix`" in bullet


# ---- a keyframe does not end a hold ----

def _held_clip_gop(path, head_s=0.0, tail_s=0.0, seconds=6.0, gop=24, crf=28):
    """Like `_held_clip`, with a keyframe every `gop` frames and a grain on the picture, so that each keyframe inside
    the hold re-encodes the still picture and gives one change of 0.6 to 1.0 grey levels (measured: it ended the run)."""
    import numpy as np

    wld, grain = _world(3), np.random.RandomState(5).randn(H, W).astype(np.float32) * 6
    n, nh, nt = int(seconds * FPS), round(head_s * FPS), round(tail_s * FPS)
    return _encode(path, [np.clip(_view(wld, min(max(i, nh), n - 1 - nt), 3.0) + grain, 0, 255) for i in range(n)],
                   gop=gop, crf=crf)


@pytest.mark.ffmpeg
@pytest.mark.parametrize("gop, crf", [(24, 28), (48, 23)])
def test_a_keyframe_inside_a_planned_3_second_tail_hold_does_not_cut_it_short(tmp_path, gop, crf):
    from story_shorts.check_clip import frame_series, local_checks, STILL

    clip = _held_clip_gop(tmp_path / "t.mp4", tail_s=3.0, gop=gop, crf=crf)
    d, _, _, _ = frame_series(clip)
    assert (d[72:] >= STILL).any()  # the encode really has a keyframe change inside the hold
    flags, m = local_checks(clip, 6.0, hold_tail=True)
    assert 2.9 <= m["held_tail_s"] <= 3.1 and m["held_head_s"] == 0.0
    (f,) = _frozen(flags)
    assert f.text.startswith("holds still for the last 3.0s") and 2.9 <= f.at <= 3.1


@pytest.mark.ffmpeg
def test_a_keyframe_inside_a_planned_3_second_head_hold_does_not_cut_it_short(tmp_path):
    from story_shorts.check_clip import local_checks

    from story_shorts.check_clip import STILL, frame_series

    clip = _held_clip_gop(tmp_path / "h.mp4", head_s=3.0)
    d, _, _, _ = frame_series(clip)
    assert (d[:70] >= STILL).any()
    flags, m = local_checks(clip, 6.0, hold_head=True)
    assert 2.9 <= m["held_head_s"] <= 3.1 and m["held_tail_s"] == 0.0
    (f,) = _frozen(flags)
    assert f.text.startswith("holds still for the first 3.0s") and f.at == 0.0


@pytest.mark.ffmpeg
def test_a_tail_that_really_moves_is_unchanged_with_keyframes(tmp_path):
    from story_shorts.check_clip import local_checks

    flags, m = local_checks(_held_clip_gop(tmp_path / "m.mp4"), 6.0, hold_tail=True)
    assert m["held_head_s"] == 0.0 and m["held_tail_s"] == 0.0 and _frozen(flags) == []


def test_one_change_with_still_frames_on_both_sides_does_not_end_a_run_but_two_do():
    import numpy as np

    from story_shorts.check_clip import held_seconds

    d = np.full(71, 0.1)
    d[24] = 0.8  # a keyframe
    assert held_seconds(d, 24) == (round(71 / 24, 2),) * 2  # the whole clip is still
    d[25] = 0.8  # two in a row: the picture moves
    assert held_seconds(d, 24) == (round(24 / 24, 2), round((70 - 25) / 24, 2))
    moving = np.tile([0.0, 14.0], 36)  # fast motion on alternate frames is not a hold
    assert held_seconds(moving, 24) == (round(1 / 24, 2), 0.0)
    edge = np.full(30, 0.1)
    edge[0] = 0.9  # a change at the very first frame has no still frame before it: the clip moves from the start
    assert held_seconds(edge, 24)[0] == 0.0


# ---- the long-hold flag's time lies in the video ----

def _video_shorter_than_audio(path, video_s=6.0, audio_s=8.0, tail_s=2.0):
    import subprocess

    wld = _world(3)
    n, nt = int(video_s * FPS), round(tail_s * FPS)
    silent = _encode(path.with_name("v_" + path.name), [_view(wld, min(i, n - 1 - nt), 3.0) for i in range(n)],
                     audio=False)
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-f", "lavfi", "-i",
                        f"sine=frequency=440:duration={audio_s}", "-c:v", "copy", "-c:a", "aac", str(path)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-300:]
    return path


@pytest.mark.ffmpeg
def test_the_tail_flags_count_back_from_the_end_of_the_video_not_of_the_audio(tmp_path):
    from story_shorts.check_clip import local_checks

    clip = _video_shorter_than_audio(tmp_path / "a.mp4")
    flags, m = local_checks(clip, 8.0, hold_tail=True)
    assert 5.9 <= m["video_s"] <= 6.1 and 7.9 <= m["duration_s"] <= 8.1
    (f,) = _frozen(flags)
    assert f.text.startswith("holds still for the last 2.0s") and 3.9 <= f.at <= 4.1
    flags, _ = local_checks(clip, 8.0)  # unplanned: the frozen last half second sits at the end of the video
    (g,) = [x for x in _frozen(flags) if x.text == "frozen last half second"]
    assert 5.4 <= g.at <= 5.6


# ---- the long-hold limit comes from one film's takes ----

def test_the_hold_comment_gives_the_numbers_measured_with_the_merged_hold_measure():
    import inspect

    from story_shorts import check_clip as cc

    src = inspect.getsource(cc)
    comment = _plain(src[src.index("# A planned hold longer than this"):src.index("HOLD_LONG_S = ")])
    for need in ("26 planned holds, the longest 2.6 s, 4 of them longer than 1.5 s",
                 "68, the longest 4.0 s, 16 of them longer than 1.5 s", "kept and rejected takes alike",
                 "does not tell a good take from a bad one", "a reason to look and trim, not to reject"):
        assert need in comment, need
    assert "1.4 s" not in comment and "2.7 s" not in comment and "quarter" not in comment



def test_the_long_hold_limit_is_one_and_a_half_seconds_and_the_flag_is_built_from_it():
    import numpy as np

    from story_shorts import check_clip as cc

    assert cc.HOLD_LONG_S == 1.5
    d = np.concatenate([np.full(24, 5.0), np.full(47, 0.1)])  # 47 still steps: a hold of about 2 s at the end
    (f,) = cc.frozen_flags(d, 24, 3.0, hold_tail=True)
    assert "over 1.5s is long" in f.text and f.text.startswith("holds still for the last 2.0s")
    d = np.concatenate([np.full(36, 5.0), np.full(35, 0.1)])  # about 1.46 s: not over the limit
    assert cc.frozen_flags(d, 24, 3.0, hold_tail=True) == []


def test_the_reviewer_frozen_bullet_and_the_camera_sentence_give_the_same_limit():
    from conftest import PLUGIN

    bullet = _plain(_reviewer_bullet("frozen"))
    assert "A planned hold of 1.5 s or less is not flagged" in bullet and "over 1.5s is long" in bullet
    assert "One second is a first setting" not in bullet
    assert "one film's 62 takes" in bullet and "a reason to look and trim, not to reject" in bullet
    assert "26 planned holds, the longest 2.6 s, 4 of them longer than 1.5 s" in bullet
    assert "68 planned holds" not in bullet and "the rejected ones had 68, the longest 4.0 s, 16 of them longer than 1.5 s" in bullet
    assert "found in kept and rejected takes alike" in bullet and "1.4 s" not in bullet and "2.7 s" not in bullet
    camera = (PLUGIN / "skills" / "camera" / "SKILL.md").read_text(encoding="utf-8")
    review = next(ln for ln in camera.splitlines() if ln.startswith("3. **Review:**"))
    assert "a hold of more than 1.5 s gets a flag that gives its length" in review


# ---- an unreadable kept take ----

def test_a_fallback_older_than_an_unreadable_kept_take_is_called_older(film_with_shots):
    from story_shorts.check_clip import previous_picture

    _take(film_with_shots, "S01", take="T01", seconds=2.0)
    keep(film_with_shots, "S01", take="T02")
    (film_with_shots / "06_generations" / "S01_T02_360p.mp4").write_bytes(b"not a video")  # kept, and unreadable
    notes = []
    prev = previous_picture(film_with_shots, "S01", film_with_shots / "qc" / "clips", notes)
    assert (prev.name, prev.kind, prev.take) == ("S01_T01_360p.mp4", "older take not yet kept", "T01")
    assert any("S01_T02_360p.mp4 is unreadable" in n for n in notes)


def test_a_fallback_newer_than_an_unreadable_kept_take_is_still_the_newest(film_with_shots):
    from story_shorts.check_clip import previous_picture

    keep(film_with_shots, "S01", take="T01")
    (film_with_shots / "06_generations" / "S01_T01_360p.mp4").write_bytes(b"not a video")
    _take(film_with_shots, "S01", take="T02", seconds=2.0)
    prev = previous_picture(film_with_shots, "S01", film_with_shots / "qc" / "clips")
    assert (prev.name, prev.kind) == ("S01_T02_360p.mp4", "newest take not yet kept")


def test_the_prompt_calls_the_fallback_an_older_take_when_the_kept_one_is_unreadable(film_with_shots):
    _take(film_with_shots, "S01", take="T01", seconds=2.0)
    keep(film_with_shots, "S01", take="T02")
    (film_with_shots / "06_generations" / "S01_T02_360p.mp4").write_bytes(b"not a video")
    _take(film_with_shots, "S02", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S02", reviewer=rev)
    assert _report(film_with_shots)["previous_kind"] == "older take not yet kept"
    assert "an older take of shot S01" in rev.calls[0][1] and "the newest take of shot S01" not in rev.calls[0][1]


# ======== issue 17: something appearing or vanishing in place between the plain stills ========

def _still_frames(total=96, seed=5, paint=None):
    """A still camera on one picture with a little noise on every frame; `paint(i, img)` draws on frame `i`."""
    import numpy as np

    rs = np.random.RandomState(seed)
    bg = _view(_world(1), 0, 0)
    out = []
    for i in range(total):
        img = bg + rs.normal(0, 2.0, bg.shape).astype(np.float32)
        if paint:
            paint(i, img)
        out.append(img)
    return out


def _pop_flags(clip):
    from story_shorts.check_clip import local_checks

    flags, metrics = local_checks(clip, 4.0)
    return [f for f in flags if f.category == "pop"], flags, metrics


def _appears_at(frame, x=160, y=300, size=48, gone_at=None):
    def paint(i, img):
        if i >= frame and (gone_at is None or i < gone_at):
            img[y:y + size, x:x + size] = 235.0
    return paint


def test_a_thing_appearing_in_place_in_one_frame_is_a_pop(tmp_path):
    from story_shorts.check_clip import find_jumps, frame_series

    clip = _encode(tmp_path / "x.mp4", _still_frames(paint=_appears_at(45)))
    pops, flags, metrics = _pop_flags(clip)
    assert [(f.severity, f.category) for f in pops] == [("medium", "pop")]
    assert abs(pops[0].at - 45 / FPS) <= 0.1 and metrics["pops_s"] == [pops[0].at]
    d, fps, _, _ = frame_series(clip)
    assert find_jumps(d, fps) == []  # the whole-frame jump measure cannot see it: the regression for the issue
    assert not any(f.severity == "high" for f in flags)


def test_a_small_entrance_under_five_blocks_is_not_a_pop(tmp_path):
    def paint(i, img):
        if i >= 45:
            img[300:332, 208:224] = 235.0  # about 2 blocks of the small frame: below POP_MIN_CLUSTER
    pops, _, _ = _pop_flags(_encode(tmp_path / "x.mp4", _still_frames(paint=paint)))
    assert pops == []


def test_a_thing_vanishing_in_place_is_a_pop(tmp_path):
    clip = _encode(tmp_path / "x.mp4", _still_frames(paint=_appears_at(0, gone_at=60)))
    pops, _, _ = _pop_flags(clip)
    assert len(pops) == 1 and abs(pops[0].at - 60 / FPS) <= 0.1


def test_a_thing_moving_steadily_across_the_frame_is_not_a_pop(tmp_path):
    def paint(i, img):
        x = 10 + 3 * i
        img[300:348, x:x + 48] = 235.0
    pops, _, _ = _pop_flags(_encode(tmp_path / "x.mp4", _still_frames(paint=paint, total=96)))
    assert pops == []


def test_a_block_sliding_in_from_the_edge_is_not_a_pop(tmp_path):
    def paint(i, img):
        x = min(0, -48 + 5 * max(0, i - 36))
        img[300:348, max(0, x):max(0, x) + 48 + min(0, x)] = 235.0
    pops, _, _ = _pop_flags(_encode(tmp_path / "x.mp4", _still_frames(paint=paint)))
    assert pops == []


def test_a_slow_pan_is_not_a_pop(tmp_path):
    from helpers import make_pan_clip

    pops, _, _ = _pop_flags(make_pan_clip(tmp_path / "p.mp4"))
    assert pops == []


def test_a_hard_cut_is_a_jump_and_not_a_pop(tmp_path):
    a, b = _view(_world(1), 0, 0), _view(_world(2), 0, 0)
    clip = _encode(tmp_path / "x.mp4", [a] * 48 + [b] * 48)
    pops, flags, metrics = _pop_flags(clip)
    assert pops == [] and metrics["pops_s"] == []
    assert any(f.category == "jump" for f in flags)


def test_a_whole_frame_brightness_flicker_is_not_a_pop(tmp_path):
    import numpy as np

    frames = _still_frames()
    frames[45] = np.clip(frames[45] * 0.4, 0, 255)  # one dark frame
    for i in range(60, 66):
        frames[i] = np.clip(frames[i] + 45, 0, 255)  # a bright patch of frames
    pops, _, _ = _pop_flags(_encode(tmp_path / "x.mp4", frames))
    assert pops == []


def _blocks(*patches, n=200):
    """Block arrays (n steps of 40 x 22): `patches` are (step, r0, c0, r1, c1) hot rectangles (r1, c1 exclusive)."""
    import numpy as np

    blocks = np.zeros((n, 40, 22), dtype=np.float32)
    for i, r0, c0, r1, c1 in patches:
        blocks[i, r0:r1, c0:c1] = 90.0
    return blocks


def test_one_compact_cluster_of_five_blocks_is_a_pop_with_its_box():
    from story_shorts.check_clip import find_pop_regions, find_pops

    blocks = _blocks((60, 10, 4, 12, 7))  # 2 x 3 = 6 blocks
    assert find_pop_regions(blocks, 24) == [{"t": round(61 / 24, 2), "step": 60, "box": (10, 4, 12, 7)}]
    assert find_pops(blocks, 24) == [round(61 / 24, 2)]
    assert len(find_pop_regions(_blocks((60, 10, 4, 11, 9)), 24)) == 1  # exactly five blocks in a row


def test_four_blocks_are_not_a_pop_and_a_diagonal_chain_is_one_cluster():
    from story_shorts.check_clip import find_pop_regions

    assert find_pop_regions(_blocks((60, 10, 4, 12, 6)), 24) == []  # 2 x 2
    diag = _blocks()
    for k in range(5):
        diag[60, 10 + k, 4 + k] = 90.0  # 8-connected
    assert find_pop_regions(diag, 24)[0]["box"] == (10, 4, 15, 9)


def test_two_separate_clusters_in_one_step_are_not_a_pop():
    from story_shorts.check_clip import find_pop_regions

    assert find_pop_regions(_blocks((60, 5, 2, 8, 5), (60, 25, 15, 28, 18)), 24) == []


def test_movement_on_twos_is_not_a_pop():
    from story_shorts.check_clip import find_pop_regions

    # a patch of 6 blocks that jumps to the next place every 2 frames for one second
    patches = [(20 + 2 * k, 10, 2 + k, 12, 5 + k) for k in range(12)]
    assert find_pop_regions(_blocks(*patches), 24) == []


def test_another_sharp_change_within_a_quarter_second_hides_a_pop_and_a_later_one_does_not():
    from story_shorts.check_clip import find_pop_regions

    pop = (60, 10, 4, 12, 7)

    def other(step):
        return (step, 30, 15, 31, 17)  # 2 hot blocks: a sharp change of its own, not a pop

    assert find_pop_regions(_blocks(pop, other(65)), 24) == []  # 0.2 s later: the documented miss
    assert [r["step"] for r in find_pop_regions(_blocks(pop, other(67)), 24)] == [60]  # 0.29 s later
    assert [r["step"] for r in find_pop_regions(_blocks(pop, other(53)), 24)] == [60]  # 0.29 s earlier


def test_more_than_three_pops_keep_the_three_biggest_in_time_order():
    from story_shorts.check_clip import MAX_POP_FLAGS, find_pop_regions

    assert MAX_POP_FLAGS == 3
    blocks = _blocks((20, 5, 2, 7, 5), (60, 5, 2, 8, 6), (100, 5, 2, 7, 6), (140, 5, 2, 9, 7))  # 6, 12, 10, 24 blocks
    assert [r["step"] for r in find_pop_regions(blocks, 24)] == [60, 100, 140]


def test_the_first_and_last_steps_are_not_judged_and_an_empty_clip_has_no_pop():
    from story_shorts.check_clip import find_pops

    assert find_pops(_blocks(n=0), 24) == []
    assert find_pops(_blocks((0, 10, 4, 12, 7), (29, 10, 4, 12, 7), n=30), 24) == []


def test_a_pop_flag_gets_close_up_stills_in_the_review_and_keeps_a_keep_verdict(film_with_shots, monkeypatch):
    from story_shorts import check_clip as cc
    from story_shorts.review import Flag

    clip = film_with_shots / "06_generations" / "S01_T01_360p.mp4"
    _encode(clip, _still_frames(total=72))  # a calm clip: no measured flag of its own
    f = film_with_shots / "05_prompts" / "S01.md"
    row = "| T01 | 360p |  | api |"
    f.write_text(f.read_text(encoding="utf-8").rstrip() + "\n" + row + "\n", encoding="utf-8")
    real = cc.local_checks

    def checks(*a, **k):
        flags, metrics = real(*a, **k)
        return flags + [Flag("pop", "medium", "something appears or vanishes in place around 1.88s", 1.88)], metrics

    monkeypatch.setattr(cc, "local_checks", checks)
    rev = FakeReviewer({"verdict": "keep", "score": 9, "summary": "ok", "issues": []})
    check_clip(film_with_shots, "S01", reviewer=rev)
    images, prompt = rev.calls[0]
    legend = [ln for ln in prompt.splitlines() if "CLIP close-up frame at" in ln]
    assert 4 <= len(legend) <= 5  # five close-ups; one that is a plain still's frame is left out
    times = sorted(float(ln.split(" at ")[1].split("s")[0]) for ln in legend)
    assert times[0] >= 1.88 - 0.17 and times[-1] <= 1.88 + 0.17
    data = _report(film_with_shots, "S01_T01")
    assert data["adjusted_verdict"] == "keep"


def test_the_prompt_names_a_pop_in_the_close_up_sentence_and_keeps_the_two_plain_stills_rule(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "two or more plain stills in a row" in prompt
    assert "appearing or vanishing in place" in prompt
    assert "came from the frame edge" in prompt and "from behind something" in prompt


# ---- the design of a prop a shot names reaches the review (#18) ----

COMPASS_DESIGN = "A brass pocket compass about 6 cm across with a cracked glass lid and one red needle."


def _props(root, *folders, locked=COMPASS_DESIGN):
    from PIL import Image

    for name in folders:
        d = root / "02_references" / "props" / name
        d.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 40), (9, 9, 9)).save(d / "hero.png")
        (d / "prop.md").write_text(f"# Prop: {name}\n\n## Locked description\n> {locked}\n", encoding="utf-8")


def _name_props(root, *names, **spec):
    from story_shorts.prompts import build_prompts

    _edit_spec(root, "S01", action="Hero holds the " + " and the ".join(names) + ".", **spec)
    build_prompts(root)


def _legend(prompt):
    return [ln for ln in prompt.splitlines() if ln[:1].isdigit() and ". " in ln[:4]]


def test_review_shows_a_named_props_design_once(film_with_shots):
    _props(film_with_shots, "compass", "lamp")
    _name_props(film_with_shots, "compass")
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    images, prompt = rev.calls[0]
    assert "PROP DESIGNS" in prompt and COMPASS_DESIGN in prompt and "never report something seen only in a reference" in prompt
    legend = _legend(prompt)
    assert sum("PROP DESIGN: compass/hero.png" in ln for ln in legend) == 1
    assert not any("lamp" in ln for ln in legend) and len(images) == len(legend)
    notes = json.loads((film_with_shots / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))["notes"]
    assert any("compass" in n and "prop design" in n.lower() for n in notes)


def test_a_prop_hero_already_among_the_references_is_not_added_twice(film_with_shots):
    _props(film_with_shots, "compass")
    _name_props(film_with_shots, "compass", attach=["props/compass/hero"])
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    _, prompt = rev.calls[0]
    assert "PROP DESIGN: " not in "\n".join(_legend(prompt))  # the image is there as a reference already
    assert "PROP DESIGNS" in prompt and COMPASS_DESIGN in prompt  # the words still go in


def test_at_most_three_prop_designs_are_added(film_with_shots):
    names = ["compass", "lamp", "key", "box", "cup"]
    _props(film_with_shots, *names)
    _name_props(film_with_shots, *names)
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    legend = _legend(rev.calls[0][1])
    assert sum("PROP DESIGN: " in ln for ln in legend) == 3
    notes = json.loads((film_with_shots / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))["notes"]
    assert any("left out" in n and "prop design" in n.lower() for n in notes)


def test_a_review_with_no_named_prop_is_unchanged(film_with_shots):
    _props(film_with_shots, "compass")  # exists, never named
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    images, prompt = rev.calls[0]
    assert "PROP DESIGN" not in prompt and len(images) == len(_legend(prompt))


def test_build_prompt_has_the_paragraph_only_with_props(film_with_shots):
    from story_shorts.check_clip import build_prompt
    from story_shorts.shotfile import parse_shot

    shot = parse_shot(film_with_shots, "S01")
    spec = json.loads((film_with_shots / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    plain = build_prompt(shot, spec, "", False, ["x"])
    assert build_prompt(shot, spec, "", False, ["x"], props=[]) == plain and "PROP DESIGNS" not in plain
    withp = build_prompt(shot, spec, "", False, ["x"], props=[("compass", COMPASS_DESIGN)])
    assert "PROP DESIGNS" in withp and "compass: " + COMPASS_DESIGN in withp and "prop-design flaw" in withp


def test_a_local_only_rerun_keeps_the_stored_review_verdict(film_with_shots):
    """#13: a free re-measure must not wipe the verdict that cut and export list as a known flaw."""
    from story_shorts.known_flaws import known_flaws

    _take(film_with_shots, seconds=6.0)
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer({**REPLY, "verdict": "reject", "score": 3, "summary": "walks on the spot"}))
    rows = [{"id": "S01", "clip": "06_generations/S01_T01_360p.mp4", "start": 0.0}]
    before = known_flaws(film_with_shots, rows)
    assert len(before) == 1
    check_clip(film_with_shots, "S01", local_only=True)
    data = _report(film_with_shots, "S01_T01")
    assert data["review"]["verdict"] == "reject" and data["local"]
    assert [(x["id"], x["take"], x["score"]) for x in known_flaws(film_with_shots, rows)] == [("S01", "T01", 3)]


# ---- the pop zoom, the prop_design category and the token counts ----

def _pop_clip_review(film, reviewer):
    """A calm clip with one real pop (a bright square appearing at frame 45), reviewed by `reviewer`."""
    clip = film / "06_generations" / "S01_T01_360p.mp4"
    _encode(clip, _still_frames(paint=_appears_at(45)))
    f = film / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip() + "\n| T01 | 360p |  | api |\n", encoding="utf-8")
    check_clip(film, "S01", reviewer=reviewer)
    return reviewer.calls[0]


def test_a_pop_adds_one_zoom_image_with_its_layout_line_and_note(film_with_shots):
    import io

    from PIL import Image

    rev = FakeReviewer({"verdict": "keep", "score": 9, "summary": "ok", "issues": []})
    images, prompt = _pop_clip_review(film_with_shots, rev)
    legend = _legend(prompt)
    zoom = [n for n, ln in enumerate(legend) if "CLIP zoom at" in ln]
    assert len(zoom) == 1 and len(images) == len(legend)
    assert "on a possible pop: left the frame before, right the frame after" in legend[zoom[0]]
    im = Image.open(io.BytesIO(images[zoom[0]]))
    assert 740 <= im.size[0] <= 780 and im.size[1] > 0
    assert "pop zoom images: 1" in _report(film_with_shots, "S01_T01")["notes"]
    assert "CLIP zoom" in prompt and "object_permanence issue" in prompt
    assert "labelled CLIP zoom on a possible pop, it shows" in prompt  # the snap zoom has its own sentence


def test_the_zoom_pair_shows_the_patch_after_and_not_before(tmp_path):
    import io

    import numpy as np
    from PIL import Image
    from story_shorts.check_clip import find_pop_regions, frame_series, pop_zoom

    clip = _encode(tmp_path / "x.mp4", _still_frames(paint=_appears_at(45)))
    blocks = []
    frame_series(clip, blocks=blocks)
    region = find_pop_regions(blocks, 24.0)[0]
    data = pop_zoom(clip, region, 24.0)
    im = np.asarray(Image.open(io.BytesIO(data)).convert("L"), dtype=float)
    left, right = im[:, :im.shape[1] // 2], im[:, im.shape[1] // 2:]
    assert (right > 200).mean() > 0.05 > (left > 200).mean()


def test_a_clip_without_a_pop_gets_no_zoom(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert "CLIP zoom at" not in "\n".join(_legend(rev.calls[0][1]))
    assert not any("pop zoom" in n for n in _report(film_with_shots, "S01_T01")["notes"])


def test_prop_design_is_a_category_in_the_schema_and_the_props_paragraph(film_with_shots):
    from story_shorts.check_clip import CATEGORIES, SCHEMA, build_prompt
    from story_shorts.shotfile import parse_shot

    assert CATEGORIES.index("prop_design") == CATEGORIES.index("other") - 1
    assert "prop_design" in SCHEMA["properties"]["issues"]["items"]["properties"]["category"]["enum"]
    shot = parse_shot(film_with_shots, "S01")
    spec = json.loads((film_with_shots / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    withp = build_prompt(shot, spec, "", False, ["x"], props=[("compass", COMPASS_DESIGN)])
    assert "report it with the category prop_design: medium, or high when the beat is about that prop" in withp
    assert "'prop_design'" in build_prompt(shot, spec, "", False, ["x"])  # in the answer's category list


def test_a_high_prop_design_flag_counts_as_any_high_flag(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    reply = {"verdict": "keep", "score": 8, "summary": "ok", "issues": [
        {"t": 1.0, "category": "prop_design", "severity": "high", "what": "plain disc for the compass"}]}
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(reply))
    assert _report(film_with_shots, "S01_T01")["adjusted_verdict"] != "keep"


def test_review_tokens_are_stored_when_the_reviewer_reports_them_and_absent_otherwise(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(REPLY))
    assert "review_tokens" not in _report(film_with_shots, "S01_T01")
    usage = {"prompt_tokens": 1200, "reply_tokens": 80, "total_tokens": 1280}
    counted = FakeReviewer(REPLY)
    counted.last_usage = usage
    check_clip(film_with_shots, "S01", reviewer=counted)
    data = _report(film_with_shots, "S01_T01")
    assert data["review_tokens"] == usage and "confirm_tokens" not in data


def test_a_prop_word_only_in_the_camera_line_adds_no_design(film_with_shots):
    _props(film_with_shots, "compass")
    _name_props(film_with_shots, "compass")
    _edit_spec(film_with_shots, "S01", action="Hero stands still.", camera="Push in on the compass")
    from story_shorts.prompts import build_prompts

    build_prompts(film_with_shots)
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    _, prompt = rev.calls[0]
    assert "PROP DESIGN" not in prompt and COMPASS_DESIGN not in prompt


# --- the set against itself over time: the ends image and the review prompt ---

def _ends(root, item="S01_T01"):
    return root / "qc" / "clips" / f"{item}_ends.png"


def test_every_take_gets_an_ends_image_even_local_only(film_with_shots):
    from story_shorts.review import imread

    _take(film_with_shots, seconds=3.0)
    check_clip(film_with_shots, "S01", local_only=True)
    img = imread(_ends(film_with_shots))
    assert img is not None
    h, w = img.shape[:2]
    assert w > 3 * h * 0.5 and w >= 4 * 100  # four tiles side by side
    data = json.loads((film_with_shots / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))
    assert data["ends"] == "qc/clips/S01_T01_ends.png"
    md = (film_with_shots / "qc" / "clips" / "S01_T01.md").read_text(encoding="utf-8")
    assert "qc/clips/S01_T01_ends.png" in md


def _ends_tiles(tmp_path):
    """The ends image of a 3 s clip that runs red, green, blue: (image, tile width, bar height)."""
    from story_shorts.check_clip import write_ends_image
    from story_shorts.review import imread

    clip = make_color_clip(tmp_path / "c.mp4", ["red", "green", "blue"], seconds=3.0)
    img = imread(write_ends_image(clip, tmp_path / "c_ends.png")).astype(float)
    return img, img.shape[1] // 4, round(26 * max(max(img.shape[0], img.shape[1] // 4) / 640, 0.55))


def _mean_bgr(img, tile, tw, bar):
    body = img[bar + 4:, tile * tw + 4:(tile + 1) * tw - 4]
    return body.reshape(-1, 3).mean(axis=0)


def test_ends_tiles_are_the_first_middle_and_last_frame_and_a_fifty_fifty_blend(tmp_path):
    import numpy as np

    img, tw, bar = _ends_tiles(tmp_path)
    first, middle, last, blend = (_mean_bgr(img, t, tw, bar) for t in range(4))
    assert first.argmax() == 2 and middle.argmax() == 1 and last.argmax() == 0  # red, green, blue (BGR order)
    assert np.abs(blend - (first + last) / 2).max() < 4  # an even mix, not 80/20


def test_ends_tiles_are_labelled_with_their_times(tmp_path):
    img, tw, bar = _ends_tiles(tmp_path)
    bars = [img[:bar, t * tw:(t + 1) * tw] for t in range(4)]
    assert all((b.min(axis=2) > 200).any() for b in bars)  # white text on every label bar
    assert len({b.tobytes() for b in bars[:3]}) == 3  # a different time on each of the three frames


def test_ends_image_fits_a_sane_size(tmp_path):
    from story_shorts.check_clip import write_ends_image
    from story_shorts.review import imread

    clip = make_clip(tmp_path / "c.mp4", seconds=2.0, size=(320, 180))
    img = imread(write_ends_image(clip, tmp_path / "c_ends.png"))
    assert img.shape[1] <= 1800 and img.shape[0] <= 400


def test_ends_image_failure_is_a_note_not_a_crash(film_with_shots, monkeypatch):
    import story_shorts.check_clip as cc

    _take(film_with_shots, seconds=3.0)

    def boom(*a, **k):
        raise ProjectError("no frames")

    monkeypatch.setattr(cc, "write_ends_image", boom)
    check_clip(film_with_shots, "S01", local_only=True)
    data = json.loads((film_with_shots / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))
    assert "ends" not in data
    assert any("ends image" in n for n in data["notes"])


def test_prompt_compares_first_with_last_and_keeps_set_pieces_in_place(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "FIRST still with the LAST still" in prompt
    assert "widening, shifting or bending" in prompt
    assert "keep their order and the gaps between them" in prompt
    assert "slides against its neighbours at the same depth" in prompt and "is set_continuity" in prompt
    assert "On a still camera the set does not change at all" in prompt
    assert "characters and props that move by themselves, not to the set" not in prompt
    assert "parallax and correct" in prompt


def test_a_high_set_continuity_issue_is_confirmed_on_the_first_and_last_frames(film_with_shots):
    _take(film_with_shots, seconds=5.0)
    reply = {"verdict": "keep", "score": 8, "summary": "s", "issues": [
        {"t": 4.5, "category": "set_continuity", "severity": "high", "what": "the floor is wider than at 0.0 s"}]}
    rev = _TwoStep(reply, [{"results": [{"index": 1, "confirmed": True, "reason": "wider in the last frame"}]}])
    check_clip(film_with_shots, "S01", reviewer=rev)
    images, prompt = rev.calls[1]
    assert "CLIP first frame at 0.00s" in prompt and "CLIP last frame at 4.95s" in prompt
    assert "judge it on the CLIP first and last frames" in prompt and "parallax and correct" in prompt
    assert len(images) == prompt.count("CLIP close-up frame at") + 3


def test_a_perm_issue_confirmation_does_not_get_the_ends_frames(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    reply = {"verdict": "keep", "score": 8, "summary": "s", "issues": [PERM["issues"][0]]}
    rev = _TwoStep(reply, [{"results": [{"index": 1, "confirmed": False, "reason": "moved"}]}])
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert "CLIP first frame" not in rev.calls[1][1] and "judge it on the CLIP first" not in rev.calls[1][1]


def test_ends_labels_are_readable_on_a_landscape_clip(tmp_path):
    from story_shorts.check_clip import write_ends_image
    from story_shorts.review import imread

    clip = make_clip(tmp_path / "w.mp4", seconds=2.0, size=(640, 360))
    img = imread(write_ends_image(clip, tmp_path / "w_ends.png"))
    bar = img[:16, :img.shape[1] // 4]
    assert (bar[:14].max(axis=2) < 10).sum(axis=1).min() > 0  # a black bar at least 14 px tall
    assert (bar.min(axis=2) > 200).any()  # with white text


# ---- set snap during a camera move (#47) ----

SNAP_FPS = 24
SNAP_PERM = (3, 4, 5, 0, 1, 2)  # six chunks of the row, each moved 180 px: well outside the 36 px the move is searched over


def _row_world(rs, width):
    """A 1-D smooth and edged 'world' row, like a band of a set: blurred noise plus steps."""
    import numpy as np

    k = np.exp(-0.5 * (np.arange(-12, 13) / 2.5) ** 2)
    row = np.convolve(rs.randn(width + 24), k / k.sum(), mode="same")[12:-12] * 90.0
    for _ in range(width // 70):
        x = rs.randint(0, width - 40)
        row[x:x + rs.randint(10, 40)] += rs.choice((-45.0, 45.0))
    return (row + 128.0).astype(np.float32)


def _shuffled(row, chunk=60, perm=SNAP_PERM):
    import numpy as np

    return np.concatenate([row[p * chunk:(p + 1) * chunk] for p in perm])[:len(row)]


def _truck_profiles(n=168, speed=4.0, bands=8, L=360, seed=3, positions=None, noise=1.0, flat=()):
    """(n, bands, L) column profiles of a sideways truck, one world row per band; `positions` overrides the
    x position of each frame; bands in `flat` hold one grey (a blank wall)."""
    import numpy as np

    rs = np.random.RandomState(seed)
    pos = np.round(np.arange(n) * speed).astype(int) if positions is None else np.asarray(positions, dtype=int)
    width = int(pos.max()) + L + 40
    worlds = [np.full(width, 120.0, np.float32) if b in flat else _row_world(rs, width) for b in range(bands)]
    out = np.stack([[w[p:p + L] for w in worlds] for p in pos]).astype(np.float32)
    return out + rs.normal(0, noise, out.shape).astype(np.float32), worlds, pos


def _static_rows(n=168, seed=9):
    """(n, 5, 320) row profiles of a camera that does not move vertically."""
    import numpy as np

    rs = np.random.RandomState(seed)
    base = np.stack([_row_world(rs, 320) for _ in range(5)])
    return np.repeat(base[None], n, axis=0) + rs.normal(0, 1.0, (n, 5, 320)).astype(np.float32)


def _snaps(cols, rows=None, jumps=(), pop_times=(), fps=SNAP_FPS):
    from story_shorts.check_clip import find_set_snaps

    info = {}
    rows = _static_rows(len(cols)) if rows is None else rows
    return find_set_snaps(cols, rows, fps, jumps, pop_times, info=info), info


def test_a_one_frame_rearranged_row_during_a_truck_is_a_snap():
    cols, _, _ = _truck_profiles()
    k = 68
    for b in (3, 4):
        cols[k, b] = _shuffled(cols[k, b])
    found, _ = _snaps(cols)
    assert len(found) == 1
    r = found[0]
    assert abs(r["t"] - round(k / SNAP_FPS, 2)) <= 1 / SNAP_FPS + 0.01
    assert r["axis"] == "x" and r["kind"] == "match" and r["bands"] >= 2
    assert r["match"] <= 0.9 and r["ref"] >= 0.9


def test_a_permanent_redraw_in_one_frame_is_a_snap():
    import numpy as np

    cols, worlds, pos = _truck_profiles()
    k = 68
    for b in (3, 4):
        w2 = np.concatenate([_shuffled(worlds[b][i:i + 360]) for i in range(0, len(worlds[b]) - 360, 360)])
        w2 = np.concatenate([w2, worlds[b][len(w2):]])
        for i in range(k, len(cols)):
            cols[i, b] = w2[pos[i]:pos[i] + 360] + np.random.RandomState(i).normal(0, 1, 360)
    found, _ = _snaps(cols)
    assert found and found[0]["kind"] == "match"


def test_a_smooth_move_with_ease_in_and_out_is_not_a_snap():
    import numpy as np

    speed = 8 * np.sin(np.linspace(0, np.pi, 168)) ** 2
    pos = np.round(np.cumsum(speed)).astype(int)
    cols, _, _ = _truck_profiles(positions=pos)
    assert _snaps(cols)[0] == []


def test_a_still_camera_gets_no_snap_even_with_a_rearranged_band():
    import numpy as np

    cols, _, _ = _truck_profiles(speed=0)
    for b in (3, 4):
        cols[68, b] = _shuffled(cols[68, b])
    found, info = _snaps(cols)
    assert found == [] and info["moving_steps"]["x"] == 0  # a pop covers a still camera
    rs = np.random.RandomState(4)
    jitter = np.round(rs.uniform(-1, 1, 168)).astype(int) + 2
    cols, _, _ = _truck_profiles(positions=jitter)
    for i in range(80, 168):  # a character enters across one segment
        cols[i, 2, 100:140] += 90.0
    assert _snaps(cols)[0] == []


def test_a_thing_moving_in_two_bands_of_a_still_camera_is_not_a_camera_move():
    """The bands must agree: a figure crossing the top two bands of a still frame shifts them and leaves the rest."""
    import numpy as np

    cols, _, _ = _truck_profiles(speed=0)
    base, _, _ = _truck_profiles(speed=0, seed=21)
    for b in (0, 1):  # these two bands slide 6 px a frame, the other six hold still
        for i in range(168):
            cols[i, b] = np.roll(base[0, b], 6 * i)[:360]
    cols[68, 3] = _shuffled(cols[68, 3])
    found, info = _snaps(cols)
    assert found == [] and info["moving_steps"]["x"] == 0


def test_a_cut_is_left_to_the_jump_measure():
    import numpy as np

    cols, _, _ = _truck_profiles()
    other, _, _ = _truck_profiles(seed=11)
    k = 68
    cols[k:] = other[k:]
    assert _snaps(cols, jumps=[round(k / SNAP_FPS, 2)])[0] == []
    assert len(_snaps(cols)[0]) >= 1  # with no `jumps` the cut would be flagged: the gate is the jump measure


def test_a_pop_within_a_tenth_of_a_second_hides_the_snap():
    cols, _, _ = _truck_profiles()
    for b in (3, 4):
        cols[68, b] = _shuffled(cols[68, b])
    found, _ = _snaps(cols)
    assert found
    assert _snaps(cols, pop_times=[found[0]["t"] + 0.05])[0] == []


def test_a_move_on_twos_is_not_judged():
    import numpy as np

    pos = np.cumsum(np.tile([0, 8], 84))
    cols, _, _ = _truck_profiles(positions=pos)
    assert _snaps(cols)[0] == []


def test_a_whip_pan_and_a_blur_are_not_snaps():
    import numpy as np

    def blur(p, n=15):
        return np.convolve(p, np.ones(n) / n, mode="same")

    steps = np.full(167, 4)
    steps[60:70] = 40  # (a) ten frames of 40 px a frame inside a truck
    cols, _, _ = _truck_profiles(positions=np.concatenate([[0], np.cumsum(steps)]))
    assert _snaps(cols)[0] == []
    steps = np.full(167, 4)
    steps[80:82] = 40  # (b) a two-frame whip
    pos = np.concatenate([[0], np.cumsum(steps)])
    cols, _, _ = _truck_profiles(positions=pos)
    assert _snaps(cols)[0] == []
    for i in (81, 82):  # (c) the same whip, blurred on its frames
        cols[i] = np.stack([blur(p) for p in cols[i]])
    assert _snaps(cols)[0] == []
    cols, _, _ = _truck_profiles()  # (d) a profile that blurs a little more each frame, then a little less
    for i in range(60, 100):
        cols[i] = np.stack([blur(p, 1 + 2 * (min(i - 60, 99 - i) // 2)) for p in cols[i]])
    assert _snaps(cols)[0] == []


def test_a_character_crossing_the_band_is_not_a_snap():
    cols, _, _ = _truck_profiles()
    for i in range(70, 130):  # a 70 px wide bright block, appearing at one frame, moving 3 px a frame against the set
        x = 40 + 3 * (i - 70)
        cols[i, :, x:x + 70] += 80.0
    assert _snaps(cols)[0] == []


def test_a_static_character_over_a_truck_still_finds_the_snap():
    cols, _, _ = _truck_profiles()
    cols[:, 2:5, 84:174] = 40.0 + 150.0 * (cols[:, 2:5, 84:174] > 128)  # a static high-contrast block: the character stays
    clean = cols.copy()
    found, info = _snaps(clean)
    assert found == [] and info["moving_steps"]["x"] > 100
    k = 68
    for b in (3, 4):
        cols[k, b] = _shuffled(cols[k, b])
        cols[k, b, 84:174] = clean[k, b, 84:174]
    found, _ = _snaps(cols)
    assert any(r["kind"] == "match" for r in found)


def test_a_step_in_a_smooth_move_is_a_shift_snap():
    import numpy as np

    pos = np.round(np.arange(168) * 4.0)
    pos[68:] += 12  # an isolated step the move goes on from
    cols, _, _ = _truck_profiles(positions=pos)
    found, _ = _snaps(cols)
    assert len(found) == 1 and found[0]["kind"] == "shift"
    assert abs(found[0]["t"] - round(68 / SNAP_FPS, 2)) <= 1 / SNAP_FPS + 0.01
    assert abs(found[0]["shift"] - found[0]["ref_shift"]) >= 4.0


def test_a_duplicated_or_dropped_frame_is_not_a_snap():
    import numpy as np

    steps = np.full(167, 4)
    steps[67], steps[68] = 0, 8  # frame 68 repeated, the timeline kept
    cols, _, _ = _truck_profiles(positions=np.concatenate([[0], np.cumsum(steps)]))
    found, _ = _snaps(cols)
    assert found == []
    steps = np.full(167, 4)
    steps[67], steps[68] = 8, 0  # a frame dropped, then one held to keep the count
    cols, _, _ = _truck_profiles(positions=np.concatenate([[0], np.cumsum(steps)]))
    found, _ = _snaps(cols)
    assert found == []


def test_one_band_alone_is_not_flagged_unless_the_drop_is_large():
    import numpy as np

    cols, _, _ = _truck_profiles()
    cols[68, 4] = _shuffled(cols[68, 4])  # all six segments of one band: a big drop
    # a gentle change of one band: a mix with another row of the same texture, the match 0.85 and the contrast the same
    gentle, _, _ = _truck_profiles()
    gentle[68, 4] = 0.85 * gentle[68, 4] + 0.527 * _shuffled(gentle[68, 4])
    small = _snaps(gentle)[0]
    assert small == []
    big = _snaps(cols)[0]
    assert len(big) == 1 and big[0]["bands"] == 1
    only, _, _ = _truck_profiles(flat=(0, 1, 2, 3, 5, 6, 7))  # one textured band on the axis
    only[68, 4] = 0.85 * only[68, 4] + 0.527 * _shuffled(only[68, 4])
    assert len(_snaps(only)[0]) == 1


def test_a_vertical_move_is_found_on_the_y_axis():
    import numpy as np
    from story_shorts.check_clip import find_set_snaps

    rs = np.random.RandomState(2)
    n, L = 168, 320
    worlds = [_row_world(rs, L + 4 * n + 40) for _ in range(5)]
    rows = np.stack([[w[int(i * 4):int(i * 4) + L] for w in worlds] for i in range(n)]).astype(np.float32)
    rows += rs.normal(0, 1, rows.shape).astype(np.float32)
    for b in (1, 2):
        rows[68, b] = np.concatenate([rows[68, b][p * 53:(p + 1) * 53] for p in (3, 4, 5, 0, 1, 2)] + [rows[68, b][318:]])[:L]
    cols = _truck_profiles(speed=0)[0]
    found = find_set_snaps(cols, rows, SNAP_FPS)
    assert found and found[0]["axis"] == "y" and found[0]["band"][0] >= 0 and found[0]["band"][1] <= 320


def test_a_blank_band_is_skipped_and_a_short_clip_has_no_snap():
    import numpy as np

    cols, _, _ = _truck_profiles(flat=(0, 7))
    for b in (3, 4):
        cols[68, b] = _shuffled(cols[68, b])
    found, _ = _snaps(cols)
    assert found and all(np.isfinite(v) for r in found for v in (r["match"], r["ref"], r["shift"], r["ref_shift"]))
    assert _snaps(_truck_profiles(n=8)[0])[0] == []
    cols, _, _ = _truck_profiles(speed=0)  # a dolly: the shift runs opposite ways across the frame
    rs = np.random.RandomState(1)
    base = [_row_world(rs, 1200) for _ in range(8)]
    for i in range(168):
        for b in range(8):
            d = int(round((b - 3.5) * i * 0.5))
            cols[i, b] = base[b][400 + d:760 + d]
    for b in (3, 4):
        cols[68, b] = _shuffled(cols[68, b])
    assert _snaps(cols)[0] == []  # the stated limit: a dolly is not judged


def test_snaps_are_capped_at_three_and_time_ordered():
    import json

    cols, _, _ = _truck_profiles()
    for k, bands in ((30, (1, 2)), (55, (3, 4)), (80, (2, 3)), (105, (5, 6)), (130, (3, 4))):
        for b in bands:
            cols[k, b] = _shuffled(cols[k, b])
    found, _ = _snaps(cols)
    assert len(found) == 3 and [r["t"] for r in found] == sorted(r["t"] for r in found)
    assert json.loads(json.dumps(found)) == found
    assert all(type(r[k]) in (int, float) for r in found for k in ("t", "step", "bands", "match", "ref", "shift", "ref_shift"))


def test_find_set_snaps_is_fast():
    import time

    import numpy as np

    rs = np.random.RandomState(0)
    cols, rows = rs.rand(168, 8, 360).astype(np.float32) * 255, rs.rand(168, 5, 320).astype(np.float32) * 255
    t0 = time.perf_counter()
    from story_shorts.check_clip import find_set_snaps

    find_set_snaps(cols, rows, SNAP_FPS)
    assert time.perf_counter() - t0 < 3.0
    cols, _, _ = _truck_profiles()
    t0 = time.perf_counter()
    find_set_snaps(cols, _static_rows(168), SNAP_FPS)
    assert time.perf_counter() - t0 < 3.0


def test_snap_box_maps_a_band_to_blocks():
    from story_shorts.check_clip import snap_box

    assert snap_box({"axis": "x", "band": [160, 256]}) == (10, 0, 16, 23)
    assert snap_box({"axis": "y", "band": [64, 160]}) == (0, 4, 40, 10)


# the same on encoded clips: the real path through H.264

def _snap_frames(redraw_from=None, total=168, redraw_rows=(200, 360)):
    """A sideways truck over a wide picture; from frame `redraw_from` the rows `redraw_rows` show the same picture
    with its pieces in a different order."""
    import numpy as np

    world = _world(1)
    r0, r1 = redraw_rows
    other = world.copy()
    chunks = [world[r0:r1, i:i + 80] for i in range(0, world.shape[1] - 79, 80)]
    order = np.random.RandomState(3).permutation(len(chunks))
    other[r0:r1, :len(chunks) * 80] = np.concatenate([chunks[j] for j in order], axis=1)
    frames = []
    for i in range(total):
        img = _view(world, i, 4).copy()
        if redraw_from is not None and i >= redraw_from:
            img[r0:r1] = _view(other, i, 4)[r0:r1]
        frames.append(img)
    return frames


def _snap_flags(clip):
    from story_shorts.check_clip import local_checks

    flags, metrics = local_checks(clip, 7.0)
    return [f for f in flags if f.category == "snap"], flags, metrics


@pytest.mark.ffmpeg
def test_a_sideways_truck_with_the_set_redrawn_in_one_frame_is_a_snap_flag(tmp_path, monkeypatch):
    from story_shorts import check_clip as cc

    monkeypatch.setitem(cc.MEASURES["snap"], "flags", True)  # (the measure is report-only until calibrated)
    clip = _encode(tmp_path / "x.mp4", _snap_frames(redraw_from=68))
    snaps, flags, metrics = _snap_flags(clip)
    assert [(f.severity, f.category) for f in snaps] == [("medium", "snap")]
    assert abs(snaps[0].at - 68 / FPS) <= 0.1 and metrics["snaps_s"] == [snaps[0].at]
    assert not any(f.category == "pop" for f in flags)


@pytest.mark.ffmpeg
def test_a_set_snap_the_band_path_finds_is_reported_and_not_flagged_while_the_measure_is_uncalibrated(tmp_path):
    from story_shorts import check_clip as cc

    clip = _encode(tmp_path / "x.mp4", _snap_frames(redraw_from=68))
    snaps, flags, metrics = _snap_flags(clip)
    assert not cc.MEASURES["snap"]["flags"] and snaps == []
    assert len(metrics["snap_regions"]) == 1 and abs(metrics["snap_regions"][0]["t"] - 68 / FPS) <= 0.1
    assert not cc._snap_flagged(metrics["snap_regions"][0])


def test_the_tone_and_snap_limits_can_be_swept_without_patching_the_module():
    import numpy as np
    from story_shorts import check_clip as cc

    tones = np.full((60, 3, 3, 3), 100.0, np.float32)
    tones[30:] += 4.5  # 4.5 grey levels over the whole frame, in one frame
    assert len(cc.find_tone_jumps(tones, 24.0)) == (1 if 4.5 >= cc.TONE_STEP else 0)
    assert cc.find_tone_jumps(tones, 24.0, step=4.0) == cc.find_tone_jumps(tones, 24.0, step=4.0, ratio=4.0)
    assert len(cc.find_tone_jumps(tones, 24.0, step=4.0)) == 1 and cc.find_tone_jumps(tones, 24.0, step=5.0) == []
    flat = np.zeros((20, 9, 360), np.float32), np.zeros((20, 5, 320), np.float32)
    assert cc.find_set_snaps(*flat, 24.0, drop=0.05, drop_alone=0.3, match_max=0.95, ref_min=0.85) == []
    with pytest.raises(TypeError):
        cc.find_set_snaps(*flat, 24.0, nonsense=1.0)


def _reported_snaps(metrics):
    """Every snap either path reports, flagged or not: what a false-positive check must find empty."""
    from story_shorts.check_clip import _snap_candidates

    return _snap_candidates(metrics)


@pytest.mark.ffmpeg
@pytest.mark.parametrize("gop", [None, 12])
def test_a_smooth_truck_has_no_snap_flag(tmp_path, gop):
    snaps, _, metrics = _snap_flags(_encode(tmp_path / "x.mp4", _snap_frames(), gop=gop))
    assert snaps == [] and metrics["snaps_s"] == [] and metrics["set_moving_steps"]["x"] > 100


@pytest.mark.ffmpeg
def test_a_still_clip_and_the_slow_pan_clip_have_no_snap_flag(tmp_path):
    from helpers import make_pan_clip

    for clip in (_encode(tmp_path / "x.mp4", _still_frames()), make_pan_clip(tmp_path / "p.mp4")):
        snaps, _, metrics = _snap_flags(clip)
        assert snaps == [] and _reported_snaps(metrics) == []  # nothing is flagged, and nothing is reported either


@pytest.mark.ffmpeg
def test_an_encoded_frame_repeat_is_not_a_flag(tmp_path):
    import numpy as np

    steps = np.full(167, 4)
    steps[67], steps[68] = 0, 8  # frame 68 shown twice, the timeline kept
    world = _world(1)
    frames = [_view(world, p / 4.0, 4) for p in np.concatenate([[0], np.cumsum(steps)])]
    snaps, _, metrics = _snap_flags(_encode(tmp_path / "x.mp4", frames))
    assert snaps == [] and _reported_snaps(metrics) == []


@pytest.mark.ffmpeg
def test_a_hard_cut_in_a_truck_is_a_jump_and_not_a_snap(tmp_path):
    a, b = _world(1), _world(2)
    frames = [_view(a, i, 4) for i in range(68)] + [_view(b, i, 4) for i in range(68, 168)]
    snaps, flags, metrics = _snap_flags(_encode(tmp_path / "x.mp4", frames))
    assert snaps == [] and _reported_snaps(metrics) == [] and any(f.category == "jump" for f in flags)


def _snap_take(root, redraw=True):
    clip = _encode(root / "06_generations" / "S01_T01_360p.mp4", _snap_frames(redraw_from=68 if redraw else None))
    f = root / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip() + "\n| T01 | 360p |  | api |\n", encoding="utf-8")
    return clip


@pytest.mark.ffmpeg
def test_a_snap_writes_its_crop_even_local_only_and_notes_it(film_with_shots):
    from story_shorts.review import imread

    qc = film_with_shots / "qc" / "clips"
    qc.mkdir(parents=True, exist_ok=True)
    other = qc / "S01_T10_snap_9.99.jpg"
    other.write_bytes(b"x")
    _snap_take(film_with_shots)
    check_clip(film_with_shots, "S01", local_only=True)
    check_clip(film_with_shots, "S01", local_only=True)
    crops = sorted(qc.glob("S01_T01_snap_*.jpg"))
    assert len(crops) == 1 and other.exists()
    img = imread(crops[0])
    assert img is not None and img.shape[1] > img.shape[0]
    data = _report(film_with_shots, "S01_T01")
    assert data["local"]["snap_regions"][0]["image"] == crops[0].relative_to(film_with_shots).as_posix()
    assert any(n.startswith("snap zoom: ") for n in data["notes"])
    # a clip without a snap leaves none, and another take's crop stays
    _encode(film_with_shots / "06_generations" / "S01_T01_360p.mp4", _snap_frames())
    check_clip(film_with_shots, "S01", local_only=True)
    assert list(qc.glob("S01_T01_snap_*.jpg")) == [] and other.exists()


@pytest.mark.parametrize("flagged", [True, False])
def test_a_flagged_snap_gets_close_ups_and_its_zoom_in_the_review_and_a_reported_one_neither(film_with_shots, monkeypatch,
                                                                                            flagged):
    from story_shorts import check_clip as cc
    from story_shorts.review import Flag

    monkeypatch.setitem(cc.MEASURES["snap"], "flags", flagged)
    clip = film_with_shots / "06_generations" / "S01_T01_360p.mp4"
    _encode(clip, _still_frames(total=72))
    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip() + "\n| T01 | 360p |  | api |\n", encoding="utf-8")
    real = cc.local_checks

    def checks(*a, **k):
        flags, metrics = real(*a, **k)
        metrics["snap_regions"] = [{"t": 1.88, "step": 44, "axis": "x", "band": [192, 288], "bands": 2, "kind": "match",
                                    "match": 0.8, "ref": 0.98, "shift": 4.0, "ref_shift": 4.0}]
        if flagged:  # (as local_checks raises it for a measure that flags)
            flags = flags + [Flag("snap", "medium", "the set may redraw in one frame around 1.88s", 1.88)]
        return flags, metrics

    monkeypatch.setattr(cc, "local_checks", checks)
    rev = FakeReviewer({"verdict": "keep", "score": 9, "summary": "ok", "issues": []})
    check_clip(film_with_shots, "S01", reviewer=rev)
    images, prompt = rev.calls[0]
    close = [ln for ln in prompt.splitlines() if "CLIP close-up frame at" in ln]
    zoom = [ln for ln in _legend(prompt) if "CLIP zoom at 1.88s on a possible set snap" in ln]
    if flagged:
        assert 4 <= len(close) <= 5 and len(zoom) == 1
        times = sorted(float(ln.split(" at ")[1].split("s")[0]) for ln in close)
        assert times[0] >= 1.88 - 0.17 and times[-1] <= 1.88 + 0.17
    else:
        assert close == [] and zoom == []
    assert _report(film_with_shots, "S01_T01")["adjusted_verdict"] == "keep"


def test_the_prompt_tells_the_model_how_to_read_a_set_snap_zoom(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "possible set snap" in prompt and "set_continuity" in prompt


def _bands_with_slide(slide, bands_slid=(3, 4), from_frame=68, speeds=None, n=168, seed=3):
    """A truck whose bands may run at their own speed; from `from_frame` the `bands_slid` jump `slide` px further."""
    import numpy as np

    rs = np.random.RandomState(seed)
    speeds = speeds or (4,) * 8
    cols = np.zeros((n, 8, 360), np.float32)
    for b, v in enumerate(speeds):
        world = _row_world(rs, n * v + abs(slide) + 700)
        for i in range(n):
            at = v * i + (slide if b in bands_slid and i >= from_frame else 0) + (200 if slide < 0 else 0)
            cols[i, b] = world[at:at + 360]
    return cols + rs.normal(0, 1.0, cols.shape).astype(np.float32)


@pytest.mark.parametrize("slide", [50, 70, -50])
def test_a_row_that_slides_far_in_one_frame_while_the_rest_keeps_the_move_is_a_snap(slide):
    found, _ = _snaps(_bands_with_slide(slide))
    assert len(found) == 1 and found[0]["kind"] == "match" and found[0]["bands"] >= 2
    assert abs(found[0]["t"] - round(68 / SNAP_FPS, 2)) <= 1 / SNAP_FPS + 0.01


def test_a_whip_over_a_tracked_character_is_still_not_a_snap():
    import numpy as np

    steps = np.full(167, 4)
    steps[80:82] = 40
    cols, _, _ = _truck_profiles(positions=np.concatenate([[0], np.cumsum(steps)]))
    cols[:, 1:7, 135:225] = 40.0 + 150.0 * (cols[:, 1:7, 135:225] > 128)  # a character the camera tracks
    assert _snaps(cols)[0] == []


def test_a_truck_with_parallax_across_the_bands_is_still_judged():
    """A back wall in the top bands, a floor that runs faster toward the bottom: the bands do not all move alike."""
    cols = _bands_with_slide(0, bands_slid=(), speeds=(3, 3, 3, 4, 5, 6, 7, 8), seed=3)
    import numpy as np

    rs = np.random.RandomState(5)
    for b in (3, 4):
        cols[68, b] = _shuffled(cols[68, b])
    found, info = _snaps(cols)
    assert info["moving_steps"]["x"] > 100
    assert [r["kind"] for r in found] == ["match"] and abs(found[0]["t"] - round(68 / SNAP_FPS, 2)) <= 0.05


def test_the_snap_profiles_have_9_column_bands_and_5_row_bands():
    import numpy as np

    from story_shorts import check_clip

    cols, rows = check_clip._snap_profiles(np.random.RandomState(0).randint(0, 255, (1280, 720, 3)).astype(np.uint8))
    assert cols.shape == (9, 360) and rows.shape == (5, 320)


def _crop_regions(*axes):
    return {"snap_regions": [{"t": 2.83, "axis": a, "band": [0, 96], "bands": 2, "kind": "match"} for a in axes]}


def test_a_step_that_snaps_on_both_axes_writes_one_crop_each(tmp_path, monkeypatch):
    from story_shorts import check_clip

    monkeypatch.setattr(check_clip, "fps_of", lambda clip: 24.0)
    monkeypatch.setattr(check_clip, "snap_zoom", lambda clip, region, fps: region["axis"].encode())
    metrics, notes = _crop_regions("x", "y"), []
    check_clip._write_snap_crops(tmp_path, "x.mp4", "S01", "T01", metrics, notes)
    assert sorted(p.name for p in (tmp_path / "qc" / "clips").glob("*.jpg")) == [
        "S01_T01_snap_2.83_x.jpg", "S01_T01_snap_2.83_y.jpg"]
    assert [r["image"] for r in metrics["snap_regions"]] == ["qc/clips/S01_T01_snap_2.83_x.jpg",
                                                             "qc/clips/S01_T01_snap_2.83_y.jpg"]
    one, notes = _crop_regions("x"), []
    check_clip._write_snap_crops(tmp_path, "x.mp4", "S01", "T01", one, notes)  # a single region keeps the plain name
    assert one["snap_regions"][0]["image"] == "qc/clips/S01_T01_snap_2.83.jpg"
    assert [p.name for p in (tmp_path / "qc" / "clips").glob("*.jpg")] == ["S01_T01_snap_2.83.jpg"]


def test_a_reported_aligned_snap_gets_its_crop_and_a_flagging_path_does_not_write_it_twice(tmp_path, monkeypatch):
    from story_shorts import check_clip

    monkeypatch.setattr(check_clip, "fps_of", lambda clip: 24.0)
    monkeypatch.setattr(check_clip, "snap_zoom", lambda clip, region, fps: b"crop")
    aligned = {"t": 1.5, "step": 36, "axis": "x", "band": [0, 96], "bands": 0, "kind": "aligned"}
    metrics, notes = {"snap_regions": [], "aligned_snap_regions": [aligned]}, []
    written = check_clip._write_snap_crops(tmp_path, "x.mp4", "S01", "T01", metrics, notes)
    assert aligned["image"] == "qc/clips/S01_T01_snap_1.50.jpg" and len(written) == 1
    both = {"snap_regions": [aligned], "aligned_snap_regions": [aligned]}  # a path that flags lists it twice
    assert check_clip._snap_candidates(both) == [aligned]
    one, two = {"t": 1, "step": 23, "box": [1, 2, 3, 4]}, {"t": 2, "step": 47, "box": (1, 2, 3, 4)}
    assert check_clip._pop_candidates({"pop_regions": [one], "aligned_pop_regions": [two]}) == [one, two]
    copy = {**two, "box": list(two["box"])}  # a path that flags lists a copy of each region in both lists
    assert check_clip._pop_candidates({"pop_regions": [copy], "aligned_pop_regions": [two]}) == [copy]
    assert check_clip._snap_candidates({"snap_regions": [aligned], "aligned_snap_regions": [{**aligned}]}) == [aligned]
    assert check_clip._reported_pops({"pop_regions": [copy], "aligned_pop_regions": [two, one]}) == [one]


def test_every_snap_of_either_path_gets_a_crop_and_every_reported_pop_a_zoom(tmp_path, monkeypatch):
    from story_shorts import check_clip

    monkeypatch.setattr(check_clip, "fps_of", lambda clip: 24.0)
    monkeypatch.setattr(check_clip, "snap_zoom", lambda clip, region, fps: b"crop")
    monkeypatch.setattr(check_clip, "pop_zoom", lambda clip, region, fps, matrix=None: b"zoom")
    band = [{"t": 0.5 + i, "step": 11 + 24 * i, "axis": "x", "band": [0, 96], "bands": 2, "kind": "match"} for i in range(3)]
    aligned = {"t": 3.5, "step": 83, "axis": "x", "band": [0, 96], "bands": 0, "kind": "aligned"}
    metrics, notes = {"snap_regions": band, "aligned_snap_regions": [aligned]}, []
    written = check_clip._write_snap_crops(tmp_path, "x.mp4", "S01", "T01", metrics, notes)
    assert len(written) == 4 and aligned["image"].endswith("snap_3.50.jpg")
    pops = [{"t": 1.0 + i, "step": 23 + 24 * i, "box": [1, 2, 3, 4], "aligned": True, "matrix": []} for i in range(2)]
    pmetrics = {"pop_regions": [], "aligned_pop_regions": pops}
    check_clip._write_pop_crops(tmp_path, "x.mp4", "S01", "T01", pmetrics, notes)
    assert [p["image"] for p in pops] == ["qc/clips/S01_T01_pop_1.00.jpg", "qc/clips/S01_T01_pop_2.00.jpg"]
    pmetrics = {"pop_regions": [{**pops[0], "box": [1, 2, 3, 4]}], "aligned_pop_regions": [pops[0]]}  # one now flags
    check_clip._write_pop_crops(tmp_path, "x.mp4", "S01", "T01", pmetrics, notes)
    assert sorted(p.name for p in (tmp_path / "qc" / "clips").glob("*_pop_*.jpg")) == []  # (and the old ones are gone)


def test_a_finding_of_a_measure_set_on_9x16_takes_in_a_clip_of_another_shape_says_so():
    from story_shorts import check_clip

    found = {"snap_regions": [], "aligned_snap_regions": [{"t": 1.0, "axis": "x", "band": [0, 96], "kind": "aligned"}],
             "tones_s": [], "aligned_pop_regions": []}
    assert "not 9:16" in check_clip._shape_note({**found, "size": "1280x720"})
    assert "not 9:16" in check_clip._shape_note({**found, "size": "1920x804"})  # a letterboxed film
    assert check_clip._shape_note({**found, "size": "720x1280"}) is None
    nothing = {"snap_regions": [], "aligned_snap_regions": [], "tones_s": [], "aligned_pop_regions": []}
    assert check_clip._shape_note({**nothing, "size": "1280x720"}) is None  # nothing found: nothing to qualify


def test_an_old_snap_crop_that_cannot_be_removed_is_a_note_not_a_crash(tmp_path, monkeypatch):
    from pathlib import Path

    from story_shorts import check_clip

    out = tmp_path / "qc" / "clips"
    out.mkdir(parents=True)
    (out / "S01_T01_snap_1.00.jpg").write_bytes(b"old")
    monkeypatch.setattr(check_clip, "fps_of", lambda clip: 24.0)
    monkeypatch.setattr(check_clip, "snap_zoom", lambda clip, region, fps: b"new")

    def locked(self, *a, **k):
        raise PermissionError("in use")
    monkeypatch.setattr(Path, "unlink", locked)
    notes = []
    check_clip._write_snap_crops(tmp_path, "x.mp4", "S01", "T01", _crop_regions("x"), notes)
    assert any(n.startswith("old snap zoom not removed: ") and "in use" in n for n in notes)


# ---- set snap on any camera move (#72) ----

ALIGN_N = 96
ALIGN_K = 40  # the frame that is redrawn
ALIGN_MOVES = ["shift", "zoom", "push in off centre", "crane arc"]  # a pan with parallax, a dolly, a push-in off centre, an arc


def _scene_frames(move, n=ALIGN_N, seed=1):
    from test_alignment import MOVES, _render, _scene

    layers = _scene(seed)
    return [_render(layers, MOVES[move], i) for i in range(n)]


def _redraw(frames, move, k=ALIGN_K, band=(200, 392), blip=True):
    """Frame k (and, for good, the frames after it when not `blip`) shows another arrangement of the set in a band
    across 30% of the frame: the same camera move over a different scene."""
    from test_alignment import MOVES, _render, _scene

    other = _scene(7)
    for i in range(k, k + 1 if blip else len(frames)):
        frames[i][band[0]:band[1]] = _render(other, MOVES[move], i)[band[0]:band[1]]
    return frames


def _aligned_clip(tmp_path, frames, crf=20, gop=None, name="a.mp4"):
    return _encode(tmp_path / name, frames, crf=crf, gop=gop)


def _snap_times(clip):
    """(times of the `snap` flags, times of the aligned candidates in the report, the metrics)."""
    from story_shorts.check_clip import local_checks

    flags, metrics = local_checks(clip, ALIGN_N / FPS)
    return [f.at for f in flags if f.category == "snap"], [r["t"] for r in metrics["aligned_snap_regions"]], metrics


def _found(clip):
    """Every set snap the take reports, whichever path found it and whether or not it raised a flag."""
    from story_shorts.check_clip import _snap_candidates

    flagged, candidates, metrics = _snap_times(clip)
    return sorted(set(flagged + candidates + [r["t"] for r in _snap_candidates(metrics)]))


@pytest.mark.ffmpeg
@pytest.mark.parametrize("crf", [20, 28])
@pytest.mark.parametrize("move", ALIGN_MOVES)
def test_a_one_frame_redraw_of_a_band_under_any_camera_move_is_found_once(tmp_path, move, crf):
    clip = _aligned_clip(tmp_path, _redraw(_scene_frames(move), move), crf=crf)
    found = _found(clip)
    assert len(found) == 1 and abs(found[0] - ALIGN_K / FPS) <= 0.1


@pytest.mark.ffmpeg
@pytest.mark.parametrize("move", ["zoom", "crane arc"])
def test_a_redraw_that_stays_is_found_too(tmp_path, move):
    clip = _aligned_clip(tmp_path, _redraw(_scene_frames(move), move, blip=False))
    found = _found(clip)
    assert found and abs(found[0] - ALIGN_K / FPS) <= 0.1


@pytest.mark.ffmpeg
@pytest.mark.parametrize("gop", [None, 12])
@pytest.mark.parametrize("crf", [20, 28])
@pytest.mark.parametrize("move", ALIGN_MOVES)
def test_a_camera_move_with_nothing_redrawn_is_not_a_snap(tmp_path, move, crf, gop):
    assert _found(_aligned_clip(tmp_path, _scene_frames(move), crf=crf, gop=gop)) == []


@pytest.mark.ffmpeg
def test_the_snap_flag_follows_the_declared_calibration(tmp_path, monkeypatch):
    """A candidate of the aligned path is a flag only where the table says it has been calibrated to raise one."""
    from story_shorts import check_clip

    clip = _aligned_clip(tmp_path, _redraw(_scene_frames("zoom"), "zoom"))
    for flags in (False, True):
        monkeypatch.setitem(check_clip.MEASURES["snap_aligned"], "flags", flags)
        flagged, candidates, metrics = _snap_times(clip)
        assert len(candidates) == 1 and (len(flagged) == 1) is flags
        if flags:
            assert flagged[0] == candidates[0]
    assert metrics["camera_kind"] == "dolly or zoom" and metrics["unfit_steps"] <= 3


@pytest.mark.ffmpeg
def test_a_one_frame_hitch_in_a_zoom_that_the_next_frame_makes_up_is_not_a_snap(tmp_path):
    from test_alignment import MOVES, _render, _scene

    frames = _scene_frames("zoom")
    frames[ALIGN_K] = _render(_scene(1), MOVES["zoom"], ALIGN_K + 5)  # one frame early, then back on the move
    assert _found(_aligned_clip(tmp_path, frames)) == []


@pytest.mark.ffmpeg
@pytest.mark.parametrize("what", ["dropped", "repeated"])
def test_a_dropped_or_repeated_frame_in_a_dolly_is_not_a_snap(tmp_path, what):
    frames = _scene_frames("zoom", ALIGN_N + 1)
    frames = (frames[:ALIGN_K] + frames[ALIGN_K + 1:] if what == "dropped"
              else frames[:ALIGN_K] + [frames[ALIGN_K - 1]] + frames[ALIGN_K:])[:ALIGN_N]
    assert _found(_aligned_clip(tmp_path, frames)) == []


@pytest.mark.ffmpeg
def test_a_character_crossing_a_dolly_is_not_a_snap(tmp_path):
    frames = _scene_frames("zoom")
    for i, f in enumerate(frames):
        x = 20 + 3 * i % 300
        f[300:460, x:x + 70] = 25 + (i % 2) * 10
    assert _found(_aligned_clip(tmp_path, frames)) == []


@pytest.mark.ffmpeg
def test_a_hard_cut_in_a_dolly_is_a_jump_and_not_a_snap(tmp_path):
    from story_shorts.check_clip import local_checks

    other = _scene_frames("zoom", seed=9)
    frames = _scene_frames("zoom")
    frames = frames[:ALIGN_K] + other[ALIGN_K:]
    flags, metrics = local_checks(_aligned_clip(tmp_path, frames), ALIGN_N / FPS)
    assert [f.category for f in flags if f.category == "jump"] and not [f for f in flags if f.category == "snap"]
    assert metrics["aligned_snaps_s"] == []


@pytest.mark.ffmpeg
def test_a_still_camera_gets_no_aligned_snap_the_pop_measure_owns_it(tmp_path):
    from test_alignment import MOVES, _render, _scene

    layers = _scene()
    frames = [_render(layers, MOVES["shift"], 5) for _ in range(ALIGN_N)]
    _redraw(frames, "shift", band=(100, 400))
    for i in range(ALIGN_N):  # (a little noise, as a take has)
        frames[i] = frames[i] + __import__("numpy").random.RandomState(i).normal(0, 1.0, frames[i].shape)
    flagged, candidates, metrics = _snap_times(_aligned_clip(tmp_path, frames))
    assert candidates == [] and flagged == [] and metrics["camera_kind"] == "still"


@pytest.mark.ffmpeg
def test_a_blank_wall_is_unfit_and_says_so_instead_of_being_silently_unjudged(tmp_path):
    import numpy as np

    frames = [np.full((H, W), 120.0) + np.random.RandomState(i).normal(0, 0.6, (H, W)) for i in range(ALIGN_N)]
    flagged, candidates, metrics = _snap_times(_aligned_clip(tmp_path, frames))
    assert metrics["unfit_steps"] > ALIGN_N // 2 and metrics["camera_kind"] in ("unfit", "still")
    assert flagged == [] and candidates == []
    assert metrics["aligned_fit_steps"] + metrics["unfit_steps"] == ALIGN_N - 1


# the aligned path as a pure function of the per-step fits and blocks

def _fits(moves):
    from story_shorts import alignment

    return [alignment.Fit(None if m is None else m, 80, 0.9) for m in moves]


def _shift_matrix(dx, dy=0.0, zoom=1.0):
    import numpy as np

    return np.array([[zoom, 0.0, dx], [0.0, zoom, dy]])


def _moves(steps):
    return _fits([_shift_matrix(float(d)) for d in steps])


def test_a_step_of_the_move_that_stays_is_a_move_snap_and_a_step_that_is_made_up_is_not():
    import numpy as np

    from story_shorts.check_clip import find_aligned_snaps

    n = 60
    blocks = np.ones((n, 40, 22), np.float32)
    steady = [3.0] * n
    stepped = list(steady)
    stepped[30] = 9.0
    found = find_aligned_snaps(blocks, _moves(stepped), 24)
    assert [(r["kind"], r["step"]) for r in found] == [("move", 30)] and found[0]["move_px"] >= 8.9
    made_up = list(steady)
    made_up[30], made_up[31] = 9.0, -3.0  # a repeated frame is made up by the next step
    assert find_aligned_snaps(blocks, _moves(made_up), 24) == []
    dropped = list(steady)
    dropped[30], dropped[31] = 0.0, 6.0
    assert find_aligned_snaps(blocks, _moves(dropped), 24) == []
    twos = [0.0, 6.0] * 30
    twos[30] = 18.0
    assert find_aligned_snaps(blocks, _moves(twos), 24) == []  # a move on twos is not steady: not judged
    assert find_aligned_snaps(blocks, _moves([0.0] * n), 24) == []  # a still camera
    one_hitch = list(steady)
    one_hitch[30] = 5.0
    assert find_aligned_snaps(blocks, _moves(one_hitch), 24) == []  # under ALIGN_MOVE_PX


def test_an_unfit_step_is_never_judged_and_a_clip_that_is_all_unfit_finds_nothing():
    import numpy as np

    from story_shorts.check_clip import find_aligned_snaps

    n = 60
    blocks = np.ones((n, 40, 22), np.float32)
    moves = [_shift_matrix(3.0)] * n
    moves[30] = None
    blocks[30, 5:30, :] = 90.0  # (it would look like a redraw, but there is no fit to take the move out)
    assert find_aligned_snaps(blocks, _fits(moves), 24) == []
    assert find_aligned_snaps(blocks, _fits([None] * n), 24) == []


def _band_blocks(n=60, steps=(30,), rows=(12, 22), value=80.0, seed=0):
    import numpy as np

    rs = np.random.RandomState(seed)
    blocks = rs.uniform(0.5, 3.0, (n, 40, 22)).astype(np.float32)
    for s in steps:
        blocks[s, rows[0]:rows[1], 1:21] = value
    return blocks


def test_a_band_across_the_frame_that_changes_in_one_step_is_an_aligned_snap_with_its_band():
    from story_shorts.check_clip import find_aligned_snaps

    found = find_aligned_snaps(_band_blocks(), _moves([3.0] * 60), 24)
    assert len(found) == 1
    r = found[0]
    assert r["kind"] == "aligned" and r["axis"] == "x" and r["step"] == 30 and r["t"] == round(31 / 24, 2)
    assert r["band"] == [12 * 16, 22 * 16] and r["residual"] > 60 and r["ref_residual"] < 5


def test_a_patch_a_cut_a_pop_a_second_change_and_a_still_camera_are_not_aligned_snaps():
    import numpy as np

    from story_shorts.check_clip import find_aligned_snaps

    moves = _moves([3.0] * 60)
    patch = _band_blocks()
    patch[30, :, 8:] = patch[0, :, 8:]  # only a small piece changes
    patch[30, 12:22, 1:6] = 80.0
    assert find_aligned_snaps(patch, moves, 24) == []
    cut = _band_blocks(rows=(0, 40))  # the whole frame: a cut or a flash
    assert find_aligned_snaps(cut, moves, 24) == []
    assert find_aligned_snaps(_band_blocks(), moves, 24, jumps=[round(31 / 24, 2)]) == []
    assert find_aligned_snaps(_band_blocks(), moves, 24, pop_times=[round(31 / 24, 2) + 0.05]) == []
    assert find_aligned_snaps(_band_blocks(steps=(30, 36)), moves, 24) == []  # another sharp change within 0.25 s
    assert find_aligned_snaps(_band_blocks(), _moves([0.0] * 60), 24) == []
    steady = _band_blocks(steps=range(5, 55))  # a band that changes every step is the picture, not a snap
    assert find_aligned_snaps(steady, moves, 24) == []
    nan = _band_blocks()
    nan[:, :, 0] = np.nan  # blocks the warp left empty count as no change
    assert len(find_aligned_snaps(nan, moves, 24)) == 1


def test_a_column_band_that_changes_is_an_aligned_snap_on_the_y_axis():
    import numpy as np

    from story_shorts.check_clip import find_aligned_snaps

    blocks = np.random.RandomState(0).uniform(0.5, 3.0, (60, 40, 22)).astype(np.float32)
    blocks[30, 1:39, 8:14] = 80.0
    found = find_aligned_snaps(blocks, _moves([3.0] * 60), 24)
    assert [(r["axis"], r["band"]) for r in found] == [("y", [8 * 16, 14 * 16])]


def test_a_redraw_in_and_out_in_two_steps_is_one_snap_at_the_first_changed_frame():
    from story_shorts.check_clip import find_aligned_snaps

    found = find_aligned_snaps(_band_blocks(steps=(30, 31)), _moves([3.0] * 60), 24)
    assert [r["step"] for r in found] == [30]


@pytest.mark.ffmpeg
def test_the_aligned_snap_crop_is_written_for_a_move_with_a_band(tmp_path):
    import cv2
    import numpy as np

    from story_shorts import check_clip
    from story_shorts.check_clip import local_checks

    clip = _aligned_clip(tmp_path, _redraw(_scene_frames("zoom"), "zoom"))
    _, metrics = local_checks(clip, ALIGN_N / FPS)
    region = metrics["aligned_snap_regions"][0]
    pair = check_clip.snap_zoom(clip, region, FPS)
    assert pair is not None and cv2.imdecode(np.frombuffer(pair, np.uint8), 1).shape[1] >= 500
    move = {"step": 30, "axis": "x", "band": [0, 640], "kind": "move"}
    assert check_clip.snap_box(move) == (0, 0, 40, 23)  # the whole frame


@pytest.mark.ffmpeg
def test_the_alignment_adds_little_time_to_the_local_checks_of_a_take(tmp_path):
    import subprocess
    import time

    import cv2
    import numpy as np

    from story_shorts import check_clip

    frames = _scene_frames("zoom", 168)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "720x1280", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23", str(tmp_path / "big.mp4")]
    data = b"".join(cv2.resize(f, (720, 1280)).tobytes() for f in frames)
    assert subprocess.run(cmd, input=data, capture_output=True).returncode == 0
    clip = tmp_path / "big.mp4"
    t0 = time.perf_counter()
    check_clip.frame_series(clip, pictures=True, blocks=[], profiles=[], tones=[])
    plain = time.perf_counter() - t0
    t0 = time.perf_counter()
    steps = []
    check_clip.frame_series(clip, pictures=True, blocks=[], profiles=[], tones=[], aligned=steps)
    with_fit = time.perf_counter() - t0
    assert len(steps) == 167 and with_fit - plain < 4.0
    assert np.isfinite([b[~np.isnan(b)].mean() for _, b in steps]).all()


# ---- pop on a moving camera (#73) ----

POP_BOX = (250, 120, 346, 216)  # y0, x0, y1, x1 of the patch on the 360x640 frame: 6 x 6 blocks of the small frame


def _patch(frames, move, k=ALIGN_K, box=POP_BOX, vanish=False, solid=False, seed=7):
    """The patch of the set shows another picture from frame k (until frame k when `vanish`: it is there from the start
    and gone at k): the same camera move over a different scene, or a plain bright piece when `solid`. A thing
    appears in place in the world, so it moves with the camera."""
    from test_alignment import MOVES, _render, _scene

    other = _scene(seed)
    y0, x0, y1, x1 = box
    for i in range(k) if vanish else range(k, len(frames)):
        frames[i][y0:y1, x0:x1] = 250 if solid else _render(other, MOVES[move], i)[y0:y1, x0:x1]
    return frames


def _pop_times(clip, flagged=True, monkeypatch=None):
    """(times of the `pop` flags, the aligned candidates in the report, the metrics)."""
    from story_shorts import check_clip
    from story_shorts.check_clip import local_checks

    if monkeypatch is not None:
        monkeypatch.setitem(check_clip.MEASURES["pop_aligned"], "flags", flagged)
    flags, metrics = local_checks(clip, ALIGN_N / FPS)
    return [f.at for f in flags if f.category == "pop"], [r["t"] for r in metrics["aligned_pop_regions"]], metrics


def _check_the_one_pop(clip, monkeypatch):
    from story_shorts.check_clip import local_checks

    popped, candidates, _ = _pop_times(clip, True, monkeypatch)
    assert len(popped) == 1 and abs(popped[0] - ALIGN_K / FPS) <= 0.1
    flags, metrics = local_checks(clip, ALIGN_N / FPS)
    flag = next(f for f in flags if f.category == "pop")
    region = metrics["pop_regions"][0]
    assert flag.severity == "medium" and ("while the camera moves" in flag.text) is bool(region.get("aligned"))
    r0, c0, r1, c1 = region["box"]  # the patch is 6 x 6 blocks at rows 15.6-21.6, columns 7.5-13.5
    assert r0 <= 18 <= r1 and c0 <= 10 <= c1
    return region


@pytest.mark.ffmpeg
@pytest.mark.parametrize("crf", [20, 28])
@pytest.mark.parametrize("move", ALIGN_MOVES)
def test_a_piece_that_appears_in_place_under_any_camera_move_is_one_medium_pop_with_its_box(tmp_path, monkeypatch, move, crf):
    clip = _aligned_clip(tmp_path, _patch(_scene_frames(move), move, solid=True), crf=crf)
    _check_the_one_pop(clip, monkeypatch)  # (found by the raw rule or this one, never twice)


@pytest.mark.ffmpeg
@pytest.mark.parametrize("crf", [20, 28])
@pytest.mark.parametrize("move", ["shift", "crane arc"])
def test_a_textured_patch_that_appears_under_a_move_is_found_by_the_aligned_rule(tmp_path, monkeypatch, move, crf):
    """On a textured set the move changes every block of the raw difference, and only the aligned rule sees it."""
    clip = _aligned_clip(tmp_path, _patch(_scene_frames(move), move), crf=crf)
    region = _check_the_one_pop(clip, monkeypatch)
    assert region["aligned"] is True and "matrix" in region


@pytest.mark.ffmpeg
@pytest.mark.parametrize("move", ["shift", "crane arc"])
def test_a_patch_that_vanishes_in_place_is_a_pop_too(tmp_path, monkeypatch, move):
    clip = _aligned_clip(tmp_path, _patch(_scene_frames(move), move, vanish=True))
    popped, _, _ = _pop_times(clip, True, monkeypatch)
    assert popped and abs(popped[0] - ALIGN_K / FPS) <= 0.1


@pytest.mark.ffmpeg
@pytest.mark.parametrize("crf", [20, 28])
@pytest.mark.parametrize("move", ALIGN_MOVES)
def test_a_camera_move_with_nothing_appearing_is_not_a_pop(tmp_path, monkeypatch, move, crf):
    popped, candidates, _ = _pop_times(_aligned_clip(tmp_path, _scene_frames(move), crf=crf), True, monkeypatch)
    assert popped == [] and candidates == []


@pytest.mark.ffmpeg
def test_a_block_entering_from_the_edge_and_a_character_crossing_a_dolly_are_not_pops(tmp_path, monkeypatch):
    frames = _scene_frames("zoom")
    for i, f in enumerate(frames):
        x = 20 + 3 * i % 300
        f[300:460, x:x + 70] = 25 + (i % 2) * 10  # crossing
        left = W - 4 * i
        if left < W:
            f[100:196, max(left, 0):W] = 240  # entering from the right edge
    popped, candidates, _ = _pop_times(_aligned_clip(tmp_path, frames), True, monkeypatch)
    assert popped == [] and candidates == []


@pytest.mark.ffmpeg
def test_a_pop_within_a_quarter_second_of_another_sharp_change_is_not_flagged(tmp_path, monkeypatch):
    frames = _patch(_scene_frames("zoom"), "zoom")
    frames = _patch(frames, "zoom", k=ALIGN_K + 3, box=(420, 40, 516, 136), seed=9)  # a second change, 3 frames on
    popped, candidates, _ = _pop_times(_aligned_clip(tmp_path, frames), True, monkeypatch)
    assert popped == [] and candidates == []


@pytest.mark.ffmpeg
def test_a_cut_in_a_moving_clip_is_a_jump_and_not_a_pop(tmp_path, monkeypatch):
    other = _scene_frames("zoom", seed=9)
    frames = _scene_frames("zoom")
    frames = frames[:ALIGN_K] + other[ALIGN_K:]
    popped, candidates, metrics = _pop_times(_aligned_clip(tmp_path, frames), True, monkeypatch)
    assert metrics["jumps_s"] and popped == [] and candidates == []


@pytest.mark.ffmpeg
def test_on_a_still_camera_the_pops_are_the_same_with_the_aligned_path_on_or_off(tmp_path, monkeypatch):
    clip = _encode(tmp_path / "x.mp4", _still_frames(paint=_appears_at(45)))
    on, candidates, m_on = _pop_times(clip, True, monkeypatch)
    off, _, m_off = _pop_times(clip, False, monkeypatch)
    assert on == off == m_on["pops_s"] == m_off["pops_s"] and len(on) == 1 and candidates == []
    assert m_on["pop_regions"] == m_off["pop_regions"]


@pytest.mark.ffmpeg
def test_the_pop_flag_of_the_aligned_path_follows_the_declared_calibration(tmp_path, monkeypatch):
    clip = _aligned_clip(tmp_path, _patch(_scene_frames("shift"), "shift"))
    for flags in (False, True):
        popped, candidates, metrics = _pop_times(clip, flags, monkeypatch)
        assert len(candidates) == 1 and (len(popped) == 1) is flags
        assert metrics["aligned_pops_s"] == candidates


def _pop_blocks(n=60, steps=(30,), rows=(15, 21), cols=(8, 14), value=80.0, seed=0):
    import numpy as np

    rs = np.random.RandomState(seed)
    blocks = rs.uniform(0.5, 3.0, (n, 40, 22)).astype(np.float32)
    for s in steps:
        blocks[s, rows[0]:rows[1], cols[0]:cols[1]] = value
    return blocks


def test_find_pop_regions_ignores_blocks_the_warp_left_empty():
    import numpy as np

    from story_shorts.check_clip import find_pop_regions

    blocks = _pop_blocks()
    blocks[:, :, 0] = np.nan
    blocks[30, 15:21, 0] = np.nan
    found = find_pop_regions(blocks, 24)
    assert [(r["step"], r["box"]) for r in found] == [(30, (15, 8, 21, 14))]
    assert find_pop_regions(np.full((20, 40, 22), np.nan), 24) == []


def test_the_aligned_pop_rule_is_taken_only_where_the_camera_moved_around_the_step():
    from story_shorts.check_clip import find_aligned_pops, find_pop_regions

    blocks = _pop_blocks()
    still = find_aligned_pops(blocks, _moves([0.0] * 60), 24)
    assert still == [] and len(find_pop_regions(blocks, 24)) == 1  # a still camera: the raw rule has it
    moving = find_aligned_pops(blocks, _moves([3.0] * 60), 24)
    assert [(r["step"], r["t"], r["box"], r["aligned"]) for r in moving] == [(30, round(31 / 24, 2), (15, 8, 21, 14), True)]
    assert len(moving[0]["matrix"]) == 2 and moving[0]["matrix"][0][2] == 3.0
    late = find_aligned_pops(blocks, _moves([3.0 if i < 20 or i > 40 else 0.0 for i in range(60)]), 24)
    assert late == []  # it moved, but not within POP_WINDOW steps of the pop
    unfit = [3.0] * 60
    unfit[30] = None
    assert find_aligned_pops(blocks, _fits([None if m is None else _shift_matrix(m) for m in unfit]), 24) == []
    assert find_aligned_pops(blocks, _moves([3.0] * 59), 24) == []  # blocks and fits that do not match


def test_the_aligned_pop_leaves_what_the_raw_pop_and_a_cut_have_to_those_measures():
    from story_shorts.check_clip import find_aligned_pops

    blocks, moves = _pop_blocks(), _moves([3.0] * 60)
    t = round(31 / 24, 2)
    assert find_aligned_pops(blocks, moves, 24, pop_times=[t]) == []
    assert find_aligned_pops(blocks, moves, 24, pop_times=[t + 0.05]) == []
    assert find_aligned_pops(blocks, moves, 24, jumps=[t]) == []
    assert len(find_aligned_pops(blocks, moves, 24, pop_times=[t + 1.0], jumps=[t + 2.0])) == 1
    wide = _pop_blocks(rows=(0, 40), cols=(0, 22))  # the whole frame: a cut or a flash
    assert find_aligned_pops(wide, moves, 24) == []
    assert find_aligned_pops(_pop_blocks(steps=(30, 33)), moves, 24) == []  # another sharp change within 0.25 s
    small = _pop_blocks(rows=(15, 17), cols=(8, 10))
    assert find_aligned_pops(small, moves, 24) == []  # under POP_MIN_CLUSTER blocks


@pytest.mark.ffmpeg
def test_the_pop_zoom_of_a_pop_under_a_move_is_a_picture_of_the_same_size_with_the_frame_before_moved(tmp_path):
    import cv2
    import numpy as np

    from story_shorts import check_clip
    from story_shorts.check_clip import local_checks

    clip = _aligned_clip(tmp_path, _patch(_scene_frames("shift"), "shift"))
    _, metrics = local_checks(clip, ALIGN_N / FPS)
    region = metrics["aligned_pop_regions"][0]
    plain = check_clip.pop_zoom(clip, region, FPS)
    moved = check_clip.pop_zoom(clip, region, FPS, region["matrix"])
    a, b = (cv2.imdecode(np.frombuffer(x, np.uint8), 1) for x in (plain, moved))
    assert a.shape == b.shape and not np.array_equal(a, b)
    identity = check_clip.pop_zoom(clip, region, FPS, [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    assert identity == plain  # no move: today's picture


@pytest.mark.ffmpeg
def test_a_pop_under_a_move_is_one_candidate_whether_its_path_flags_or_only_reports(tmp_path, monkeypatch):
    from story_shorts import check_clip as cc
    from story_shorts.check_clip import local_checks

    clip = _aligned_clip(tmp_path, _patch(_scene_frames("shift"), "shift"))
    for flags in (False, True):
        monkeypatch.setitem(cc.MEASURES["pop_aligned"], "flags", flags)
        _, metrics = local_checks(clip, ALIGN_N / FPS)
        assert len(cc._pop_candidates(metrics)) == 1 and bool(cc._reported_pops(metrics)) is (not flags)
        assert bool(metrics["pop_regions"]) is flags


# ---- every image measure is declared, with what its numbers rest on (#72) ----

def _spellings(value):
    words = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}
    out = {f"{value:g}", f"{value:.2f}", f"{value:.1f}"}
    if isinstance(value, (int, float)) and value in words:
        out.add(words[int(value)])
    return out


def test_every_image_measure_a_take_is_flagged_on_is_declared_in_the_table():
    from story_shorts import check_clip as cc

    declared = {m["category"] for m in cc.MEASURES.values()}
    picture = {"jump", "dissolve", "pop", "snap", "tone"}
    assert picture <= declared
    for name, m in cc.MEASURES.items():
        assert set(m) >= {"category", "constants", "quoted", "basis", "real", "flags", "bullet"}, name
        assert isinstance(m["flags"], bool) and set(m["quoted"]) <= set(m["constants"]) and isinstance(m["quoted"], dict), name
        for c in m["constants"]:
            assert hasattr(cc, c), f"{name} names {c}, which check_clip does not define"


def test_the_flag_categories_the_local_checks_raise_from_a_picture_are_all_declared(tmp_path):
    from story_shorts import check_clip as cc

    src = __import__("inspect").getsource(cc.local_checks)
    raised = set(__import__("re").findall(r'Flag\("(\w+)"', src))
    other = set(cc.FILE_FLAGS)  # read from the file or a plain statistic, not measured from the picture's change
    assert raised >= {"fps", "audio"} and not set(cc.FILE_FLAGS) & {m["category"] for m in cc.MEASURES.values()}
    for category in raised - other:
        assert any(m["category"] == category for m in cc.MEASURES.values()), f"{category} is not in MEASURES"


def test_the_reviewer_bullet_of_each_measure_gives_its_basis_and_the_values_of_the_constants_it_quotes():
    from story_shorts import check_clip as cc

    for name, m in cc.MEASURES.items():
        bullet = _plain(_reviewer_bullet(m["bullet"]))
        assert m["basis"] in bullet, f"{name}: the `{m['bullet']}` bullet does not say its basis: {m['basis']}"
        for c, phrase in m["quoted"].items():
            assert "{}" in phrase, f"{name}: the phrase for {c} has no place for its value"
            assert any(phrase.format(s) in bullet for s in _spellings(getattr(cc, c))), \
                f"{name}: the bullet does not say `{phrase}` with {c}={getattr(cc, c)}"


def test_a_figure_left_stale_in_a_bullet_is_not_found_by_its_phrase():
    from story_shorts import check_clip as cc

    bullet = _plain(_reviewer_bullet("tone"))
    phrase = cc.MEASURES["tone"]["quoted"]["TONE_STEP"]
    assert any(phrase.format(s) in bullet for s in _spellings(cc.TONE_STEP))
    for old in (3, 5, 6, 8):  # a re-tuned limit with the old figure left in the skill
        assert not any(phrase.format(s) in bullet for s in _spellings(old)), old


def test_a_measure_that_is_only_reported_says_so_and_names_where_its_findings_are():
    from story_shorts import check_clip as cc

    for name, m in cc.MEASURES.items():
        if not m["flags"]:
            bullet = _plain(_reviewer_bullet(m["bullet"]))
            assert "only reports" in bullet and f"local.{m['reported_in']}" in bullet, name
        else:
            assert "reported_in" not in m, name


# ---- the tone check: a whole-frame exposure or colour jump in one frame, on a still or a moving camera ----

def _tone_frames(step_at=None, gain=(1.0, 1.0, 1.0), add=(0, 0, 0), back_at=None, total=120, speed=4, camera=True):
    """BGR frames of a truck (or a still camera); from frame `step_at` (to `back_at`) each channel is scaled by `gain`
    and `add` is added: an exposure or a colour jump over the whole frame."""
    import numpy as np

    world = _world(1)
    out = []
    for i in range(total):
        g = _view(world, i if camera else 0, speed) * 0.8 + 20
        img = np.stack([g, g, g], axis=2)
        if step_at is not None and i >= step_at and (back_at is None or i < back_at):
            img = img * np.array(gain, np.float32) + np.array(add, np.float32)
        out.append(np.clip(img, 0, 255))
    return out


def _encode_colour(path, frames, crf=20):
    import subprocess

    import numpy as np

    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf), str(path)]
    r = subprocess.run(cmd, input=b"".join(f.astype(np.uint8).tobytes() for f in frames), capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-300:]
    return path


def _tone_flags(clip):
    from story_shorts.check_clip import local_checks

    flags, metrics = local_checks(clip, 5.0)
    return [f for f in flags if f.category == "tone"], flags, metrics


@pytest.mark.ffmpeg
@pytest.mark.parametrize("camera", [True, False])
@pytest.mark.parametrize("kind, kw", [("exposure", {"add": (9, 9, 9)}), ("colour", {"add": (-8, 0, 8)}),
                                      ("gain", {"gain": (1.07, 1.07, 1.07)})])
def test_a_whole_frame_exposure_or_colour_jump_is_a_tone_flag(tmp_path, camera, kind, kw):
    clip = _encode_colour(tmp_path / "x.mp4", _tone_frames(step_at=60, camera=camera, **kw))
    tones, flags, metrics = _tone_flags(clip)
    assert [(f.severity, f.category) for f in tones] == [("medium", "tone")]
    assert abs(tones[0].at - 60 / FPS) <= 0.1 and metrics["tones_s"] == [tones[0].at]
    assert "exposure or colour" in tones[0].text


@pytest.mark.ffmpeg
def test_a_one_frame_exposure_blip_is_one_tone_flag(tmp_path):
    clip = _encode_colour(tmp_path / "x.mp4", _tone_frames(step_at=60, back_at=61, add=(10, 10, 10)))
    tones, _, _ = _tone_flags(clip)
    assert len(tones) == 1 and abs(tones[0].at - 60 / FPS) <= 0.1


@pytest.mark.ffmpeg
@pytest.mark.parametrize("crf", [20, 30, 38])
@pytest.mark.parametrize("camera", [True, False])
def test_a_steady_clip_has_no_tone_flag_even_heavily_compressed(tmp_path, crf, camera):
    clip = _encode_colour(tmp_path / "x.mp4", _tone_frames(camera=camera), crf=crf)
    assert _tone_flags(clip)[0] == []


@pytest.mark.ffmpeg
def test_a_slow_fade_or_exposure_ramp_is_not_a_tone_flag(tmp_path):
    import numpy as np

    frames = [f + min(max(i - 30, 0), 60) * 0.5 for i, f in enumerate(_tone_frames())]  # +30 over 2.5 s
    assert _tone_flags(_encode_colour(tmp_path / "x.mp4", [np.clip(f, 0, 255) for f in frames]))[0] == []


@pytest.mark.ffmpeg
def test_a_patch_changing_is_a_pop_and_not_a_tone_flag(tmp_path):
    frames = _tone_frames(camera=False)
    for f in frames[60:]:
        f[300:400, 100:260] = 235.0
    tones, _, _ = _tone_flags(_encode_colour(tmp_path / "x.mp4", frames))
    assert tones == []


@pytest.mark.ffmpeg
def test_a_hard_cut_is_a_jump_and_not_a_tone_flag(tmp_path):
    import numpy as np

    a, b = _world(1), _world(2)
    frames = [_view(a, i, 4) for i in range(60)] + [_view(b, i, 4) for i in range(60, 120)]
    tones, flags, _ = _tone_flags(_encode_colour(tmp_path / "x.mp4", [np.stack([f] * 3, axis=2) for f in frames]))
    assert tones == [] and any(f.category == "jump" for f in flags)


# ---- look and light: the review reads the base look, the mood key and the light state ----

def _look(root, **kw):
    from story_shorts import look_light

    base = dict(sid="S01", mood=None, planned=None, mood_text="", mood_image=None, style_image=None, location=None,
                states=[], state_order=[], colour_key=None)
    base.update(kw)
    return look_light.ShotLook(**base)


def _png(path, color=(40, 40, 40)):
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 60), color).save(path)
    return path


def _shot_prompt():
    from types import SimpleNamespace

    return SimpleNamespace(id="S01", prompt="a prompt")


def test_look_and_light_are_categories_and_in_the_schema_and_answer_line():
    from story_shorts import check_clip as cc

    assert cc.CATEGORIES.index("look") == cc.CATEGORIES.index("set_continuity") + 1
    assert cc.CATEGORIES.index("light") == cc.CATEGORIES.index("look") + 1
    enum = cc.SCHEMA["properties"]["issues"]["items"]["properties"]["category"]["enum"]
    assert "look" in enum and "light" in enum
    prompt = cc.build_prompt(_shot_prompt(), {"shots": []}, None, False, [])
    assert "'set_continuity', 'look', 'light', 'logic_physics'" in prompt  # in the answer's category list


def test_look_and_light_are_not_sparse_wrong():
    from story_shorts import check_clip as cc

    assert "look" not in cc.SPARSE_WRONG and "light" not in cc.SPARSE_WRONG


def test_the_paragraph_without_a_look_has_no_mood_key_and_no_colour_keys_sentences():
    from story_shorts.check_clip import look_light_text

    text = look_light_text(None)
    assert text.startswith("LOOK AND LIGHT.") and "base look" in text and "STYLE line" in text
    assert "The shot's MOOD KEY" not in text and "COLOUR KEYS image" not in text and "This shot's state is" not in text
    assert "High: a viewer sees another place, time, weather or mood" in text
    assert look_light_text(_look(None)) == text and look_light_text(_look(None, mood="x")) == text


def test_the_paragraph_counts_and_names_only_the_texts_and_images_the_review_has(tmp_path):
    from story_shorts.check_clip import look_light_text

    none = look_light_text(_look(None))
    assert none.startswith("LOOK AND LIGHT. Two texts") and "Three" not in none
    assert "mood key" not in none and "MOOD KEY" not in none and "STYLE FRAME" not in none
    assert "departs from the STYLE line, or drifts during the clip." in none
    style = _png(tmp_path / "style-frame.png")
    only_style = look_light_text(_look(None, style_image=style))
    assert "differs from the images labelled STYLE FRAME." in only_style and "MOOD KEY" not in only_style
    mood = look_light_text(_look(None, mood="k", mood_text="blue", style_image=style,
                                 mood_image=_png(tmp_path / "k.png")))
    assert mood.startswith("LOOK AND LIGHT. Three texts") and "the STYLE line or the mood key" in mood
    assert "images labelled STYLE FRAME or MOOD KEY." in mood
    assert "STYLE FRAME" not in look_light_text(_look(None, style_image=tmp_path / "missing.png"))


def test_the_paragraph_with_a_mood_and_a_colour_key_holds_them():
    from story_shorts.check_clip import look_light_text

    look = _look(None, mood="cold-night", mood_text="blue shadows, lifted blacks", states=["Dusk"],
                 state_order=["Noon", "Dusk", "Night"], colour_key="x/color-keys.png")
    text = look_light_text(look)
    assert 'MOOD KEY is its grade on top of the base look: "blue shadows, lifted blacks"' in text
    assert 'the key "cold-night" of the film\'s colour script' in text
    assert "panels left to right in this order: Noon, Dusk, Night" in text
    assert 'This shot\'s state is "Dusk"' in text


def test_a_shot_that_changes_light_state_names_every_state_in_order():
    from story_shorts.check_clip import look_light_text

    look = _look(None, states=["Dusk", "Night"], state_order=["Dusk", "Night", "Dawn"], colour_key="x/color-keys.png")
    text = look_light_text(look)
    assert 'changes light state, in this order: "Dusk", then "Night"' in text
    assert "This shot's state is" not in text


def test_the_colour_keys_sentences_need_an_image_and_a_state():
    from story_shorts.check_clip import look_light_text

    assert "COLOUR KEYS image" not in look_light_text(_look(None, states=["Dusk"], state_order=["Dusk"]))
    assert "COLOUR KEYS image" not in look_light_text(_look(None, colour_key="k.png", state_order=["Dusk"]))


def test_build_prompt_holds_the_paragraph_and_the_new_sentence_in_every_call():
    from story_shorts.check_clip import build_prompt, look_light_text

    shot = _shot_prompt()
    for look in (None, _look(None, mood="m", mood_text="warm")):
        prompt = build_prompt(shot, {"shots": []}, None, False, [], look=look)
        assert look_light_text(look) in prompt
        assert "Do not report the intended art style itself as a flaw" not in prompt
        assert ("The STYLE line of the prompt and the shot's mood key are the intended look: report a departure from "
                "them, not the style itself.") in prompt
        assert prompt.index("REFERENCES are what") < prompt.index("LOOK AND LIGHT.") < prompt.index("This is a take")


def _look_project(root, mood="cold-night"):
    ref = root / "02_references"
    return dict(mood=mood, planned=mood, mood_text="blue shadows", mood_image=_png(ref / "style" / "colour-script" / "cold-night.png", (0, 255, 0)),
                style_image=_png(ref / "style" / "style-frame.png", (255, 0, 0)), states=["Dusk"], state_order=["Noon", "Dusk"],
                location=ref / "locations" / "attic", colour_key=_png(ref / "locations" / "attic" / "color-keys.png", (0, 0, 255)))


def test_the_review_gets_the_look_images_in_order_with_their_labels(film_with_shots, monkeypatch):
    from story_shorts import look_light

    _take(film_with_shots, seconds=2.0)
    look = _look(film_with_shots, **_look_project(film_with_shots))
    monkeypatch.setattr(look_light, "shot_look", lambda root, spec, sid: look)
    base = FakeReviewer(REPLY)
    monkeypatch.setattr(look_light, "shot_look", lambda root, spec, sid: _look(film_with_shots))
    check_clip(film_with_shots, "S01", reviewer=base)
    monkeypatch.setattr(look_light, "shot_look", lambda root, spec, sid: look)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    (images, prompt), (plain_images, _) = rev.calls[0], base.calls[0]
    assert len(images) == len(plain_images) + 3
    legend = [ln.split(". ", 1)[1] for ln in prompt.splitlines() if ln[:1].isdigit() and ". " in ln[:4]]
    tail = legend[len(plain_images):]
    assert tail == ["STYLE FRAME (the film's base look, no characters): style-frame.png",
                    "MOOD KEY image (cold-night): cold-night.png",
                    "LOCATION COLOUR KEYS (the same view in each light state, left to right: Noon, Dusk): "
                    "attic/color-keys.png"]
    from io import BytesIO

    from PIL import Image

    def main_channel(data):  # 0 red, 1 green, 2 blue: which colour the image is
        return max(range(3), key=Image.open(BytesIO(data)).convert("RGB").resize((1, 1)).getpixel((0, 0)).__getitem__)

    assert [main_channel(d) for d in images[len(plain_images):]] == [0, 1, 2]  # each image sits under its label
    data = _report(film_with_shots, "S01_T01")
    assert data["look"] == {"mood": "cold-night", "planned": "cold-night", "states": ["Dusk"],
                            "images": ["02_references/style/style-frame.png",
                                       "02_references/style/colour-script/cold-night.png",
                                       "02_references/locations/attic/color-keys.png"]}
    assert "look and light: mood cold-night; light state Dusk; images shown: 3" in data["notes"]


def test_the_colour_keys_image_is_left_out_when_the_text_that_explains_it_is(film_with_shots, monkeypatch):
    from story_shorts import look_light

    _take(film_with_shots, seconds=2.0)
    for override in ({"state_order": []}, {"states": []}):
        look = _look(film_with_shots, **{**_look_project(film_with_shots), **override})
        monkeypatch.setattr(look_light, "shot_look", lambda root, spec, sid, look=look: look)
        rev = FakeReviewer(REPLY)
        check_clip(film_with_shots, "S01", reviewer=rev)
        assert "LOCATION COLOUR KEYS" not in rev.calls[0][1] and "COLOUR KEYS image" not in rev.calls[0][1]
        assert "02_references/locations/attic/color-keys.png" not in _report(film_with_shots, "S01_T01")["look"]["images"]


def test_a_project_with_no_look_files_sends_no_look_images(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    assert "STYLE FRAME (" not in prompt and "MOOD KEY image" not in prompt and "LOCATION COLOUR KEYS" not in prompt
    data = _report(film_with_shots, "S01_T01")
    assert data["look"]["images"] == [] and data["look"]["mood"] is None
    assert "look and light: mood none; light state none; images shown: 0" in data["notes"]


def test_a_mood_the_colour_script_lacks_is_noted(film_with_shots, monkeypatch):
    from story_shorts import look_light

    _take(film_with_shots, seconds=2.0)
    monkeypatch.setattr(look_light, "shot_look", lambda root, spec, sid: _look(film_with_shots, mood="ghost"))
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert 'mood "ghost" is not in the colour script: only the STYLE and LIGHTING lines were compared' in \
        _report(film_with_shots, "S01_T01")["notes"]
    assert "The shot's MOOD KEY" not in rev.calls[0][1]


def test_a_look_that_cannot_be_read_leaves_the_review_running(film_with_shots, monkeypatch):
    from story_shorts import look_light

    _take(film_with_shots, seconds=2.0)

    def boom(root, spec, sid):
        raise ProjectError("colour-script.md is broken")

    monkeypatch.setattr(look_light, "shot_look", boom)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert len(rev.calls) >= 1
    data = _report(film_with_shots, "S01_T01")
    assert "look and light context not read: colour-script.md is broken" in data["notes"]
    assert "look" not in data


def test_look_and_light_answers_stay_flags_and_are_not_confirmed(film_with_shots):
    _take(film_with_shots, seconds=2.0)
    reply = {"verdict": "fix", "score": 5, "summary": "s", "issues": [
        {"t": 1.0, "category": "look", "severity": "high", "what": "the grade turns warm"},
        {"t": 1.5, "category": "light", "severity": "medium", "what": "rain stops"}]}
    rev = FakeReviewer(reply)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert len(rev.calls) == 1  # a high look issue needs no second call
    flags = _flags(film_with_shots)
    assert [(f["category"], f["severity"]) for f in flags if f["category"] in ("look", "light", "other")] == \
        [("look", "high"), ("light", "medium")]


def test_an_old_style_project_gets_the_same_flags_as_before(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    check_clip(film_with_shots, "S01", reviewer=FakeReviewer(REPLY))
    assert [(f["category"], f["severity"]) for f in _flags(film_with_shots)] == [("identity", "high"), ("scale", "low")]


# ---- a piece of a grouped take is checked as a take of its shot ----

def _piece(root, sid="S01", take="T01", index=3, of=3, seconds=2.0):
    clip = make_clip(root / "06_generations" / f"{sid}_{take}_360p.mp4", seconds=seconds)
    f = root / "05_prompts" / f"{sid}.md"
    note = f"group G01 R01 piece {index} of {of}, from 4s to 6s of the group take (planned 4s to 6s), api"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + f"\n| {take} | 360p |  | {note} |\n", encoding="utf-8")
    return clip


GROUP_PARAGRAPH = "This clip is shot 3 of 3 cut from one take of 3 shots (group G01)."


def test_a_pieces_review_prompt_holds_the_group_paragraph_and_an_ordinary_takes_does_not(film_with_shots):
    _piece(film_with_shots)
    _take(film_with_shots, "S02", seconds=2.0)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    check_clip(film_with_shots, "S02", reviewer=rev)
    piece_prompt, plain_prompt = rev.calls[0][1], rev.calls[1][1]
    assert GROUP_PARAGRAPH in piece_prompt and "drifts most late in a long take and after a cut" in piece_prompt
    assert "even when the previous shot shows the same change" in piece_prompt
    assert piece_prompt.index("There is no previous shot") < piece_prompt.index(GROUP_PARAGRAPH)
    assert "group G01" not in plain_prompt and "cut from one take" not in plain_prompt


def test_a_late_piece_is_told_its_prompt_and_frames_are_its_plan_and_the_first_piece_is_not(film_with_shots):
    from story_shorts.check_clip import group_note_text, intended_label
    from story_shorts.shotfile import GroupPiece
    late, first = GroupPiece("G01", "R01", 3, 3), GroupPiece("G01", "R01", 1, 3)
    assert "not what the call was given" in group_note_text(late, "G01")
    assert "not sent" in intended_label(late) and "not sent" not in intended_label(first)
    assert intended_label(first) == intended_label(None) == "REFERENCES this shot was generated from"
    _piece(film_with_shots)
    rev = FakeReviewer(REPLY)
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert "not what the call was given" in rev.calls[0][1]


def test_a_pieces_report_says_which_group_run_and_place_it_came_from(film_with_shots):
    _piece(film_with_shots, index=2)
    check_clip(film_with_shots, "S01", local_only=True)
    data = json.loads((film_with_shots / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))
    assert data["group"] == {"group": "G01", "run": "R01", "piece": 2, "of": 3}
    assert "piece 2 of 3 of group G01 R01" in data["notes"]
    _take(film_with_shots, "S02", seconds=2.0)
    check_clip(film_with_shots, "S02", local_only=True)
    assert "group" not in json.loads((film_with_shots / "qc" / "clips" / "S02_T01.json").read_text(encoding="utf-8"))


def test_a_piece_that_runs_off_its_plan_still_gets_the_length_flag(film_with_shots):
    _piece(film_with_shots, seconds=2.0)  # shot S01 plans 6 s
    check_clip(film_with_shots, "S01", local_only=True)
    assert "length" in {f["category"] for f in _flags(film_with_shots)}


def test_all_lists_a_group_run_with_no_report(film_with_shots, monkeypatch, capsys):
    from test_check_group import _group

    _group(film_with_shots)
    monkeypatch.chdir(film_with_shots)
    assert main(["check-clip", "--all", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "check  G01_R01  (group take)" in out and "4 review call(s)" in out
    assert main(["check-clip", "--all", "--local-only"]) == 0
    assert (film_with_shots / "qc" / "groups" / "G01_R01.json").exists()
    assert main(["check-clip", "--all", "--local-only"]) == 2  # every take and the group run have a report


def test_check_clip_accepts_a_group_id_and_a_run_and_refuses_a_take(film_with_shots, monkeypatch, capsys):
    from story_shorts import check_group

    calls = []
    monkeypatch.setattr(check_group, "check_group", lambda root, gid, run=None, **kw: calls.append((gid, run, kw)) or [])
    monkeypatch.chdir(film_with_shots)
    assert main(["check-clip", "G01", "--take", "R01", "--local-only"]) == 0
    assert main(["check-clip", "G01", "--dry-run"]) == 0
    assert main(["check-clip", "G01", "--take", "R1", "--local-only"]) == 0  # R1 is run 1, written R01
    assert [(g, r) for g, r, _ in calls] == [("G01", "R01"), ("G01", None), ("G01", "R01")]
    assert calls[0][2]["local_only"] is True and calls[1][2]["dry_run"] is True
    assert main(["check-clip", "G01", "--take", "T01"]) == 2
    assert "not a run id for a group" in capsys.readouterr().err and len(calls) == 3
    assert main(["check-clip", "S01", "--take", "R01"]) == 2

ON_PLAN = [(7, "white"), (5, "gray"), (5, "black")]


def _image_labels(prompt):
    return [ln for ln in prompt.splitlines() if ln[:1].isdigit() and ("REFERENCES this shot" in ln or "DESIGNED" in ln)]


def _review_pieces(film, ids):
    rev = FakeReviewer(REPLY)
    for sid in ids:
        check_clip(film, sid, reviewer=rev)
    return {sid: prompt for sid, (_imgs, prompt) in zip(ids, rev.calls)}


def test_every_piece_of_a_reference_group_is_labelled_with_the_references_the_call_sent(film):
    from helpers_group import CutVideo, build_group_film
    from story_shorts import group_take
    build_group_film(film)
    group_take.run_group(film, "G01", video=CutVideo(ON_PLAN), check=False)
    prompts = _review_pieces(film, ("S01", "S02", "S03"))
    for sid, prompt in prompts.items():
        labels = _image_labels(prompt)
        assert any(ln.endswith("REFERENCES this shot was generated from: hero.png") for ln in labels), (sid, labels)
        assert not any("DESIGNED" in ln for ln in labels), (sid, labels)
        assert "sent the group prompt and the group's references" in prompt


def test_a_frame_groups_pieces_are_labelled_with_the_frames_the_call_sent(film):
    from helpers_group import CutVideo, build_group_film
    from story_shorts import group_take
    from story_shorts.prompts import build_prompts
    from test_shot import _png
    build_group_film(film, mode="F2V")
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    spec["shots"][0]["frames"] = ["S01_start", "S01_end"]
    spec["shots"][2]["frames"] = ["S03_x", "S03_end"]
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    for n in ("S01_end", "S03_x", "S03_end"):
        _png(film / "04_frames" / f"{n}.png")
    build_prompts(film)
    group_take.run_group(film, "G01", video=CutVideo(ON_PLAN), check=False, allow_unapproved=True)
    prompts = _review_pieces(film, ("S01", "S03"))
    first, last = _image_labels(prompts["S01"]), _image_labels(prompts["S03"])
    assert any(ln.endswith("REFERENCES this shot was generated from: S01_start.png") for ln in first), first
    assert all("DESIGNED" in ln for ln in first if ln.endswith("S01_end.png") or ln.endswith("hero.png")), first
    assert any(ln.endswith("REFERENCES this shot was generated from: S03_end.png") for ln in last), last
    assert any(ln.endswith("hero.png") and "DESIGNED" in ln for ln in last), last
    assert "sent the group prompt and the first shot's start frame." in prompts["S01"]
    assert "sent the group prompt and the last shot's end frame." in prompts["S03"]


def test_a_piece_plans_a_hold_only_where_the_group_call_started_from_a_frame_or_ended_on_one(film):
    from helpers_group import build_group_film
    from story_shorts.check_clip import group_inputs
    from story_shorts.shotfile import GroupPiece
    build_group_film(film, mode="F2V")
    first, middle, last = (group_inputs(film, GroupPiece("G01", "R01", i, 3)) for i in (1, 2, 3))
    assert (first.head, first.tail) == (True, False)
    assert (middle.head, middle.tail) == (False, False)
    assert (last.head, last.tail) == (False, False)  # this group has no end frame
    build_group_film(film)
    assert not any(group_inputs(film, GroupPiece("G01", "R01", i, 3)).head for i in (1, 2, 3))


@pytest.mark.ffmpeg
def test_a_clip_off_the_films_frame_rate_raises_an_fps_flag_and_one_at_it_does_not(tmp_path):
    from story_shorts.check_clip import local_checks

    slow, _ = local_checks(make_clip(tmp_path / "s.mp4", seconds=4.0, fps=12), 4.0)
    (flag,) = [f for f in slow if f.category == "fps"]
    assert flag.severity == "medium" and "12.00 fps" in flag.text and "24 fps" in flag.text
    ok, _ = local_checks(make_clip(tmp_path / "o.mp4", seconds=4.0), 4.0)
    assert [f for f in ok if f.category == "fps"] == []


@pytest.mark.ffmpeg
def test_a_muted_shot_is_not_flagged_for_missing_sound_and_an_unmuted_one_is(tmp_path):
    from story_shorts.check_clip import local_checks

    silent = make_clip(tmp_path / "s.mp4", seconds=4.0, audio=False)
    assert [f for f in local_checks(silent, 4.0)[0] if f.category == "audio"][0].text == "no audio track"
    assert [f for f in local_checks(silent, 4.0, audio_wanted=False)[0] if f.category == "audio"] == []


@pytest.mark.ffmpeg
def test_check_clip_reads_the_shots_mute_flag(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    clip = film_with_shots / "06_generations" / "S01_T01_360p.mp4"
    make_clip(clip, seconds=6.0, audio=False)
    cats = lambda: [f["category"] if isinstance(f, dict) else f.category
                    for f in json.loads(next((film_with_shots / "qc" / "clips").glob("S01_T01.json")).read_text(encoding="utf-8"))["flags"]]
    check_clip(film_with_shots, "S01", local_only=True)
    assert "audio" in cats()
    f = film_with_shots / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    spec["shots"][0]["audio"] = {"mute": True}
    f.write_text(json.dumps(spec), encoding="utf-8")
    check_clip(film_with_shots, "S01", local_only=True)
    assert "audio" not in cats()


@pytest.mark.ffmpeg
def test_motion_is_judged_by_the_busiest_stretch(tmp_path):
    """An action among long holds is motion; a still picture, with or without one blink, is not."""
    import numpy as np

    from story_shorts import media
    from story_shorts.check_clip import local_checks

    def clip(name, x_of):
        def frames():
            for k in range(72):
                f = np.full((320, 180, 3), 90, np.uint8)
                if (x := x_of(k)) is not None:
                    f[120:180, x:x + 40] = 220
                yield f

        out = tmp_path / name
        media.write_frames(frames(), out, (180, 320), "24", media.BT709)
        return local_checks(out, 3.0, audio_wanted=False)

    flags, metrics = clip("acts.mp4", lambda k: 8 * min(max(k - 25, 0), 16))  # 16 of 71 steps move
    assert metrics["motion_mid"] < 0.6 < metrics["motion_busiest"]
    assert "motion" not in [f.category for f in flags]
    for name, x_of in (("still.mp4", lambda k: 20), ("blink.mp4", lambda k: 20 if k < 71 else None)):
        flags, _ = clip(name, x_of)
        assert "almost no motion in the whole clip" in [f.text for f in flags], name


@pytest.mark.parametrize("notes, trimmed", [("added: a shot film of my own, US$0", False), ("api, clay restyle", True),
                                            ("api, 6s, clay restyle, trim to 5.5s", True)])
def test_only_a_clay_restyle_was_cut_to_the_clays_length(film, notes, trimmed):
    from story_shorts.check_clip import planned_length
    from story_shorts.shotfile import parse_shot, takes
    from test_shot import _blender_film, _fake_clay

    _blender_film(film, attach=[])
    _fake_clay(film, real_s=5.5, padded_s=6, clip=False)
    keep(film, "S04", "T01", notes=notes)
    (row,) = takes(film, "S04")
    assert planned_length(film, parse_shot(film, "S04"), row) == (5.5, trimmed)


def test_the_ends_image_makes_its_folder(tmp_path):
    from story_shorts.check_clip import write_ends_image

    clip = make_clip(tmp_path / "c.mp4", seconds=1.0)
    assert write_ends_image(clip, tmp_path / "qc" / "clips" / "c_ends.png").is_file()


def test_a_hold_the_rows_cut_points_leave_out_is_not_flagged(film_with_shots):
    _take(film_with_shots, seconds=4.0, freeze_tail=2.0)
    check_clip(film_with_shots, "S01", local_only=True)
    assert "frozen last half second" in [f["text"] for f in _flags(film_with_shots)]
    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").replace("| api |", "| api, trim 4s |"), encoding="utf-8")
    check_clip(film_with_shots, "S01", local_only=True)
    assert [x for x in _flags(film_with_shots) if x["category"] == "frozen"] == []


def test_holds_are_measured_between_head_and_trim():
    """Times stay the take's own, and a hold that is still shown is still a trim."""
    import numpy as np

    from story_shorts.check_clip import shown_frozen_flags

    d = np.array([0.0] * 46 + [5.0] * 100 + [0.0] * 25)  # still for the first 1.9 s and the last 1 s of 7.2 s
    flags, held = shown_frozen_flags(d, 24, 7.17, 1.58, None, video_s=7.17)
    assert [f.text for f in flags] == ["frozen last half second"] and held[0] == pytest.approx(8 / 24, abs=0.01)
    flags, held = shown_frozen_flags(d, 24, 7.17, 0.5, 6.0, video_s=7.17)
    assert [(f.text, f.at, f.fix) for f in flags] == [("frozen first half second", 0.5, "trim")]
    assert held == (pytest.approx(34 / 24, abs=0.01), 0.0)
