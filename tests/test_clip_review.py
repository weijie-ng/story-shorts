"""The take review's lens looks, declared states, edit comparison and the fixes they suggest (clip_review,
edit_compare, flaw_fixes). Fakes only: nothing is sent."""
import json
import subprocess

import pytest

from conftest import spend_lines
from fakes import FakeReviewer, FakeVideo
from helpers import make_clip
from story_shorts import clip_review, edit_compare
from story_shorts.check_clip import check_clip
from story_shorts.cli import main
from story_shorts.edit import run_edit
from story_shorts.flaw_fixes import cost_of_fix, suggest_fix, suggest_for_flags
from story_shorts.known_flaws import cut_flaw_lines, next_step, suggested_for_entry
from story_shorts.review import Flag, imread, kept_issue_flags, write_report
from test_shot import _shot, build_film, keep

LOOKS = {"verdict": "keep", "score": 7, "summary": "two looks", "issues": [
    {"t": 0.0, "t_end": 1.5, "who": "fox", "category": "lens_look", "severity": "high", "what": "eyes on the viewer"},
    {"t": 3.0, "t_end": 3.0, "who": "the girl", "category": "lens_look", "severity": "medium", "what": "a glance"}]}
STATES = {"state_in": {"room": "kitchen", "doors": {"back": "closed"},
                       "entities": {"fox": {"at": "in", "screen": "left"}, "cup": {"at": "table", "motion": "rest"}}},
          "state_out": {"room": "kitchen", "doors": {"back": "open"},
                        "entities": {"fox": {"at": "out"}, "cup": {"at": "held:girl"}, "girl": {"at": "in"}}},
          "state_reason": {"cup": "filled off screen"}}


def _spec(root, **first):
    build_film(root, [_shot("S01", attach=["hero"], **first), _shot("S02", mode="F2V", frames=["S02_start", "S02_end"])])
    return root


def _take(root, sid="S01", take="T01", seconds=4.0):
    clip = make_clip(root / "06_generations" / f"{sid}_{take}_360p.mp4", seconds=seconds)
    f = root / "05_prompts" / f"{sid}.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + f"\n| {take} | 360p |  | api |\n", encoding="utf-8")
    return clip


def _report(root, item="S01_T01"):
    return json.loads((root / "qc" / "clips" / f"{item}.json").read_text(encoding="utf-8"))


def _on_route(root, sid, mode):
    f = root / "05_prompts" / f"{sid}.md"
    lines = f.read_text(encoding="utf-8").split("\n")
    lines[0] = f"# {sid} · 4s · {mode}"
    f.write_text("\n".join(lines), encoding="utf-8")


# --- lens looks ---

@pytest.mark.ffmpeg
def test_check_clip_reports_a_lens_look_time_range_per_character_animals_included(film):
    _spec(film)
    _take(film)
    rev = FakeReviewer(LOOKS)
    (md,) = check_clip(film, "S01", reviewer=rev)
    report = _report(film)
    assert report["lens_looks"] == [{"who": "fox", "from_s": 0.0, "to_s": 1.5, "severity": "high"},
                                    {"who": "the girl", "from_s": 3.0, "to_s": 3.0, "severity": "medium"}]
    looks = [f for f in report["flags"] if f["category"] == "lens_look"]
    assert [(f["at"], f["until"]) for f in looks] == [(0.0, 1.5), (3.0, 3.0)]
    assert all("until" not in f for f in report["flags"] if f["category"] != "lens_look")
    text = md.read_text(encoding="utf-8")
    assert "from 0s to 1.5s: fox looks into the lens from 0s to 1.5s" in text and "the girl looks into the lens at 3s" in text
    assert report["adjusted_verdict"] == "fix"  # a high look is not a keep
    prompt = rev.calls[0][1]
    assert "lens_look" in prompt and "people and animals alike" in prompt and "first and the last seconds" in prompt
    # a frames shot that declares nothing is asked about nothing else new
    assert "MOTION." not in prompt and not [c for c in ("motion", "eyeline", "collateral") if f"'{c}'" in prompt]
    check_clip(film, "S01", local_only=True)  # a free re-measure keeps the paid review's ranges
    assert _report(film)["lens_looks"][0]["to_s"] == 1.5


@pytest.mark.ffmpeg
def test_to_camera_shot_is_not_judged_for_lens_looks(film):
    _spec(film, to_camera=True)
    _take(film)
    rev = FakeReviewer(LOOKS)
    check_clip(film, "S01", reviewer=rev)
    report = _report(film)
    assert "report no lens_look" in rev.calls[0][1]
    assert not [f for f in report["flags"] if f["category"] == "lens_look"] and report["lens_looks"] == []
    assert any("to_camera" in n for n in report["notes"]) and report["adjusted_verdict"] == "keep"


def test_to_camera_by_id_leaves_the_others_judged():
    spec = {"shots": [{"id": "S01", "to_camera": ["girl"]}]}
    notes = []
    kept = clip_review.drop_wanted_looks(spec, "S01", LOOKS["issues"], notes)
    assert [i["who"] for i in kept] == ["fox"] and notes
    assert "girl: meant to look at the camera" in clip_review.watch_text(spec, "S01")


def test_an_untimed_or_backwards_range_is_still_a_flag():
    flag = clip_review.issue_flag({"category": "lens_look", "severity": "high", "what": "x", "t": 2.0, "t_end": 1.0})
    assert (flag.at, flag.until) == (2.0, 2.0) and flag.text == "a character looks into the lens at 2s: x"
    assert clip_review.issue_flag({"category": "lens_look", "what": "x"}).at is None


# --- declared states in the review prompt ---

@pytest.mark.ffmpeg
def test_a_planned_exit_is_told_to_the_review_and_an_unplanned_vanishing_still_flags(film):
    _spec(film, **STATES)
    _take(film)
    reply = {"verdict": "keep", "score": 5, "summary": "a jar goes", "issues": [
        {"t": 2.0, "category": "object_permanence", "severity": "high", "what": "the jar vanishes in place"}]}
    rev = FakeReviewer(reply)
    check_clip(film, "S01", reviewer=rev)
    prompt = rev.calls[0][1]
    for needle in ("DECLARED STATES", "planned exit: fox leaves the frame during the shot", "door back goes from closed to open",
                   "cup: held by girl", "cup: at table, at rest", "fox: in the picture, screen left",
                   "Planned difference from the previous shot: cup: filled off screen", "out of sight",
                   "Report as object_permanence every other thing that appears or vanishes"):
        assert needle in prompt, needle
    assert any(f["category"] == "object_permanence" and f["severity"] == "high" for f in _report(film)["flags"])
    assert "planned exit: fox" in rev.calls[1][1]  # the confirmation call knows the plan too


def test_entries_and_shots_without_states():
    spec = {"shots": [{"id": "S01", "state_in": {"entities": {"dog": {"at": "out"}}},
                       "state_out": {"entities": {"dog": {"screen": "right"}}}}, {"id": "S02"}]}
    assert "planned entry: dog comes into the frame" in clip_review.plan_text(spec, "S01")
    assert clip_review.plan_text(spec, "S02") == ""
    assert clip_review.plan_text({"shots": [{"id": "S01", "state_in": {"doors": {"a": "wide"}}}]}, "S01") == ""


def test_the_eyeline_is_judged_only_when_declared():
    spec = {"shots": [{"id": "S01", "eyeline": "the girl watches the cup"}, {"id": "S02"}]}
    assert "the girl watches the cup" in clip_review.watch_text(spec, "S01")
    assert "EYELINES." not in clip_review.watch_text(spec, "S02")


def test_motion_is_asked_only_where_it_changes_the_fix():
    spec = {"shots": [{"id": "S01"}, {"id": "S02", "eyeline": "the girl watches the cup"}]}
    known = ["look", "motion", "eyeline", "lens_look", "collateral", "other"]
    assert clip_review.categories(known, spec, "S01", "frames", False) == ["look", "lens_look", "other"]
    assert "MOTION." not in clip_review.watch_text(spec, "S01")
    for route in ("blender", "driver"):
        assert clip_review.categories(known, spec, "S01", route, False) == ["look", "motion", "lens_look", "other"]
        assert "MOTION." in clip_review.watch_text(spec, "S01", route=route)
    assert clip_review.categories(known, spec, "S02", "frames", True) == ["look", "eyeline", "lens_look",
                                                                          "collateral", "other"]


def test_a_to_camera_list_that_holds_no_ids_does_not_stop_the_check():
    spec = {"shots": [{"id": "S01", "to_camera": [{"id": "girl"}, 1, "", "girl"]}]}
    assert "girl: meant to look at the camera" in clip_review.watch_text(spec, "S01")
    assert [i["who"] for i in clip_review.drop_wanted_looks(spec, "S01", LOOKS["issues"], [])] == ["fox"]


@pytest.mark.ffmpeg
def test_a_malformed_state_is_said_in_the_report_and_the_check_goes_on(film):
    _spec(film)
    _take(film)
    f = film / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    spec["shots"][0]["state_in"] = "kitchen"
    f.write_text(json.dumps(spec), encoding="utf-8")
    rev = FakeReviewer({"verdict": "keep", "score": 9, "summary": "ok", "issues": []})
    check_clip(film, "S01", reviewer=rev)
    assert "DECLARED STATES" not in rev.calls[0][1]
    assert [n for n in _report(film)["notes"] if "not told the shot's states" in n]


# --- route-aware suggestions ---

@pytest.mark.parametrize("kind", ["motion", "eyeline", "layout", "lens_look"])
def test_a_blocked_route_suggests_blocking_and_frames_a_retake(kind):
    flag = Flag(kind, "high", "x", 2.0)
    for route in ("blender", "driver"):
        assert suggest_fix(flag, 5.0, route) == "blocking"
    assert suggest_fix(flag, 5.0, "frames") == suggest_fix(flag, 5.0) == "retake"
    assert suggest_fix(Flag("identity", "high", "x"), 5.0, "blender") == "edit"


def test_a_lens_look_at_one_end_is_a_trim():
    def fix(at, until, video_s=8.0, route="blender"):
        return suggest_fix({"category": "lens_look", "severity": "high", "at": at, "until": until}, video_s, route)

    assert fix(0.0, 3.0) == "trim"  # the head
    assert fix(6.5, 7.95) == "trim"  # the tail
    assert fix(3.0, 4.0) == "blocking" and fix(3.0, 4.0, route="frames") == "retake"
    assert fix(0.0, 7.95) == "blocking"  # from end to end: nothing is left
    assert fix(0.0, 5.0) == "blocking"  # more than half the take
    assert suggest_fix(Flag("lens_look", "medium", "x", 4.8), 5.0, "frames") == "trim"  # no range: the time decides


def test_the_most_demanding_fix_is_the_blocking_change():
    flags = [Flag("object_permanence", "high", "x", 2.0), Flag("motion", "high", "y", 2.0)]
    assert suggest_for_flags(flags, 5.0, "blender") == "blocking"
    assert suggest_for_flags(flags, 5.0, "frames") == "retake"
    assert suggest_for_flags([Flag("collateral", "high", "new: a cup", 1.0)], 5.0, "blender") is None


@pytest.mark.parametrize("mode,fix", [("Clay→Video", "blocking"), ("Driver→Video", "blocking"), ("Frames→Video", "retake")])
def test_a_report_and_the_known_flaws_line_follow_the_shots_route(film, mode, fix):
    _spec(film)
    _on_route(film, "S01", mode)
    keep(film, "S01", "T01")
    flags = [Flag("motion", "high", "hops instead of walking", 1.5)]
    write_report(film, "clips", "S01_T01", flags, {"review": {"verdict": "reject", "score": 3}, "metrics": {"video_s": 3.0}})
    assert _report(film)["suggested_fix"] == fix and _report(film)["flags"][0]["fix"] == fix
    cut = film / "07_edit" / "roughcut_v1.mp4"
    cut.parent.mkdir(exist_ok=True)
    rows = [{"id": "S01", "clip": "06_generations/S01_T01_360p.mp4", "start": 0.0}]
    cut.with_suffix(".edl.json").write_text(json.dumps({"shots": rows}), encoding="utf-8")
    (line,) = [ln for ln in cut_flaw_lines(film, cut) if ln.startswith("  S01")]
    assert f"(fix: {fix}, suggested, " in line
    if fix == "blocking":
        assert "free in Blender; the take made from it is a paid retake" in line


def test_a_logged_time_inside_a_lasting_look_finds_its_flag(film):
    _spec(film)
    _on_route(film, "S01", "Clay→Video")
    keep(film, "S01", "T01")
    write_report(film, "clips", "S01_T01", [Flag("lens_look", "high", "x", 0.0, until=3.0)],
                 {"metrics": {"video_s": 8.0}})

    def fix(at):
        return suggested_for_entry(film, {"shot": "S01", "take": "T01", "kind": "must-fix", "text": f"glance at {at} s"})

    assert fix(0.5) == fix(2.5) == fix(3.5) == "trim"
    assert fix(6) is None


def test_a_re_measure_keeps_the_severity_of_each_look_that_starts_at_one_time():
    issues = [{"t": 0, "t_end": 1, "who": "girl", "category": "lens_look", "severity": "high", "what": "a"},
              {"t": 0, "t_end": 5, "who": "fox", "category": "lens_look", "severity": "medium", "what": "b"},
              {"t": 2, "category": "object_permanence", "severity": "high", "what": "the jar goes"}]
    stored = [{"category": "lens_look", "severity": i["severity"], "at": 0, "text": clip_review.issue_flag(i).text}
              for i in issues[:2]]
    stored.append({"category": "object_permanence", "severity": "low", "at": 2,
                   "text": "withdrawn after a check on close-up stills (there all along): the jar goes"})
    flags = kept_issue_flags({"review": {"issues": issues}, "flags": stored})
    assert [f.severity for f in flags] == ["high", "medium", "low"]


def test_the_next_step_of_blocking_promises_nothing_free_for_a_frames_shot():
    line = next_step("blocking", "S01", "T01")
    assert "story-shorts shot S01" in line and "a frames shot has no blocking: a new start frame is a paid image" in line


@pytest.mark.ffmpeg
def test_flaw_takes_blocking_and_says_what_follows(film, monkeypatch, capsys):
    _spec(film)
    keep(film, "S01", "T01")
    monkeypatch.chdir(film)
    capsys.readouterr()
    assert main(["flaw", "S01", "T01", "looks into the lens at 2 s", "--fix", "blocking"]) == 0
    out = capsys.readouterr().out
    assert "cost of a blocking: free in Blender" in out and "cost of a retake US$" in out
    assert "next: change where each character and prop stands" in out
    assert cost_of_fix(film, None, "blocking", "S01", "T01").startswith("free in Blender")
    assert spend_lines(film) == []


# --- an edit compared with its source ---

@pytest.mark.ffmpeg
def test_the_check_of_an_edit_compares_it_with_its_source(film, capsys):
    _spec(film)
    keep(film, "S01", "T01")
    run_edit(film, "S01", "T01", instruction="Make the hat red.", video=FakeVideo())
    assert "check-clip S01 --take T02" in capsys.readouterr().out
    reply = {"verdict": "keep", "score": 6, "summary": "a second cup", "issues": [
        {"t": 1.0, "category": "collateral", "severity": "high", "what": "new: a second cup on the table"}]}
    rev = FakeReviewer(reply)
    check_clip(film, "S01", take="T02", reviewer=rev)
    images, prompt = rev.calls[0]
    assert "EDIT CHECK" in prompt and "Make the hat red." in prompt and "new, missing or changed" in prompt
    assert "'collateral'" in prompt
    pairs = prompt.count("EDIT PAIR at ")
    assert pairs >= 2 and len(images) > pairs
    report = _report(film, "S01_T02")
    assert report["edit"]["source"] == "S01_T01_360p.mp4" and report["adjusted_verdict"] == "fix"
    assert (film / report["edit"]["sheet"]).is_file()
    assert [f["category"] for f in report["flags"] if f["severity"] == "high"] == ["collateral"]


@pytest.mark.ffmpeg
def test_a_local_only_check_of_an_edit_writes_the_sheet_and_a_plain_take_has_no_edit_check(film):
    _spec(film)
    keep(film, "S01", "T01")
    run_edit(film, "S01", "T01", instruction="Make the hat red.", video=FakeVideo())
    check_clip(film, "S01", take="T02", local_only=True)
    assert (film / "qc" / "clips" / "S01_T02_edit.png").is_file()
    rev = FakeReviewer({"verdict": "keep", "score": 9, "summary": "ok", "issues": []})
    check_clip(film, "S01", take="T01", reviewer=rev)
    assert "EDIT CHECK" not in rev.calls[0][1] and "edit" not in _report(film)


@pytest.mark.ffmpeg
def test_an_edit_record_of_another_file_or_a_missing_source_does_not_stop_the_check(film):
    _spec(film)
    keep(film, "S01", "T01")
    run_edit(film, "S01", "T01", instruction="x", video=FakeVideo())
    (film / "06_generations" / "S01_T01_360p.mp4").unlink()
    check_clip(film, "S01", take="T02", local_only=True)
    assert any("not compared" in n for n in _report(film, "S01_T02")["notes"])
    make_clip(film / "06_generations" / "S01_T02_360p.mp4", seconds=3.0)  # another file under the same take number
    check_clip(film, "S01", take="T02", local_only=True)
    assert not any("edit of" in n for n in _report(film, "S01_T02")["notes"])


def _solid(path, colour, seconds):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s=180x320:r=24:d={seconds}",
                    "-pix_fmt", "yuv420p", str(path)], stdin=subprocess.DEVNULL, check=True)
    return path


@pytest.mark.ffmpeg
def test_the_edit_sheet_has_the_source_left_and_the_edit_right_at_every_moment(tmp_path):
    folder = tmp_path / "a folder été"  # spaces and non-ASCII
    source = _solid(folder / "source.mp4", "red", 1.0)  # shorter than the edit: its last frame stands for the rest
    clip = _solid(folder / "edit.mp4", "blue", 3.0)
    sheet = folder / "sheet.png"
    found = edit_compare.pairs(clip, edit_compare.Edit("T01", source, "make it blue"), sheet)
    assert [t for t, _ in found] == sorted({t for t, _ in found}) and found[0][0] == 0.0 and found[-1][0] >= 2.9
    img = imread(sheet)
    assert img.shape[:2] == (320 * len(found), 180 * 2 + 6)
    for row in range(len(found)):
        (lb, _, lr), (rb, _, rr) = img[row * 320 + 200, 90], img[row * 320 + 200, 276]
        assert lr > 180 > lb and rb > 180 > rr


@pytest.mark.ffmpeg
def test_a_take_added_from_another_take_is_compared_with_it(film, monkeypatch, capsys):
    _spec(film)
    keep(film, "S01", "T01")
    monkeypatch.chdir(film)
    fixed = make_clip(film / "fixed.mp4", seconds=3.0)
    add = ["take", "add", "S01", str(fixed), "--note", "the hand repainted", "--cost", "0"]
    assert main(add + ["--from", "T07"]) == 2 and "S01 has no take T07" in capsys.readouterr().err
    assert not (film / "06_generations" / "S01_T02_360p.mp4").exists()
    assert main(add + ["--from", "T01", "--res", "360p"]) == 0
    rev = FakeReviewer({"verdict": "keep", "score": 8, "summary": "ok", "issues": []})
    check_clip(film, "S01", take="T02", reviewer=rev)
    assert "EDIT CHECK" in rev.calls[0][1] and "the hand repainted" in rev.calls[0][1]
    assert _report(film, "S01_T02")["edit"]["source"] == "S01_T01_360p.mp4"


def test_two_looks_are_one_only_for_one_character_at_one_time():
    def look(who, at, until, severity="high"):
        return Flag("lens_look", severity, f"{who} {at}", at, until=until, who=who)

    local = [look("ann", 0.0, 0.5, "medium"), look("ann", 4.0, 4.5), look("ben", 0.0, 0.5), look(None, 2.0, 2.0)]
    reviewed = [look("ann", 0.0, 1.0, "medium"), look("the girl", 2.5, 3.0)]
    left = clip_review.one_flag_per_look(local, reviewed)
    assert left == [local[1], local[2]]  # another time, another character
    assert [(f.at, f.until, f.severity) for f in reviewed] == [(0.0, 1.0, "medium"), (2.0, 3.0, "high")]
