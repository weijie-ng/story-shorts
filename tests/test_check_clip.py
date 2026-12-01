import json

import pytest

from conftest import spend_lines
from fakes import FakeReviewer
from helpers import make_clip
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
    msg = "previous-shot check skipped: S01 has no take or end frame yet"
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


@pytest.mark.parametrize("n", [22, 24, 36])
def test_a_slow_cross_fade_of_up_to_one_and_a_half_seconds_is_a_dissolve(n):
    from story_shorts.check_clip import find_dissolves

    assert len(find_dissolves(_blend(_smooth(1), _smooth(2), n, hold=12), 24)) == 1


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


@pytest.mark.ffmpeg
def test_a_cross_fade_clip_gets_a_high_dissolve_flag_and_a_pan_or_fade_does_not(tmp_path):
    from helpers import make_dissolve_clip, make_pan_clip
    from story_shorts.check_clip import local_checks

    flags, metrics = local_checks(make_dissolve_clip(tmp_path / "d.mp4"), 3.0)
    dis = [f for f in flags if f.category == "dissolve"]
    assert [f.severity for f in dis] == ["high"] and "possible dissolve or double exposure" in dis[0].text
    assert 1.0 <= dis[0].at <= 1.6 and metrics["dissolves_s"] == [dis[0].at]
    for name, kw in (("pan", {}), ("fade", {"fade": True})):
        flags, _ = local_checks(make_pan_clip(tmp_path / f"{name}.mp4", **kw), 3.0)
        assert [f for f in flags if f.category == "dissolve"] == []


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
        "issues": [{"t": 1.0, "category": "object_permanence", "severity": "high", "what": "door pops open"},
                   {"t": 1.5, "category": "logic_physics", "severity": "high", "what": "cup floats"},
                   {"t": 0.5, "category": "identity", "severity": "high", "what": "hat blue"}]}


def test_a_withdrawn_high_issue_is_kept_but_lowered_and_no_longer_counts(film_with_shots):
    _take(film_with_shots, seconds=6.0)
    rev = _TwoStep(PERM, [{"results": [{"index": 1, "confirmed": False, "reason": "it moved"},
                                       {"index": 2, "confirmed": True, "reason": "still floats"}]}])
    check_clip(film_with_shots, "S01", reviewer=rev)
    assert len(rev.calls) == 2  # at most one extra call
    data = _report(film_with_shots, "S01_T01")
    door = next(f for f in data["flags"] if "door pops open" in f["text"])
    assert door["severity"] == "low" and "withdrawn" in door["text"]
    cup = next(f for f in data["flags"] if "cup floats" in f["text"])
    assert cup["severity"] == "high" and "withdrawn" not in cup["text"]
    assert "QC: reject 4/10, 3 issues (2 high)" in _row(film_with_shots, "T01")  # cup and hat
    assert data["confirmation"]["status"] == "done"
    assert [r["confirmed"] for r in data["confirmation"]["issues"]] == [False, True]
    assert [s["usd"] for s in spend_lines(film_with_shots)] == [0.01, 0.01]
    images, prompt = rev.calls[1]
    assert "door pops open" in prompt and "hat blue" not in prompt and images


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
    assert len(images) == prompt.count("CLIP close-up frame at") + 1  # the legend and the images stay in step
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
