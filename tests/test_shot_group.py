"""`story-shorts shot G01`: one call for a group of shots, split back into ordinary takes of those shots."""
import json
import re

import pytest
from conftest import spend_lines
from fakes import FakeVideo
from helpers import make_clip
from helpers_group import CutVideo, build_group_film, make_cut_clip
from test_shot import keep

from story_shorts import check_group as cg
from story_shorts import group_take, media
from story_shorts import shot as shot_mod
from story_shorts.project import ProjectError
from story_shorts.shotfile import group_clip, group_runs, group_sidecar, kept_take, takes
from story_shorts.shot import run_shot

pytestmark = pytest.mark.ffmpeg

ON_PLAN = [(7, "white"), (5, "gray"), (5, "black")]


@pytest.fixture(autouse=True)
def _no_checks(monkeypatch):
    """The checks call the review model; tests that look at them patch these again."""
    from story_shorts import check_clip as cc

    monkeypatch.setattr(cc, "check_clip", lambda *a, **k: [])
    monkeypatch.setattr(cg, "check_group", lambda *a, **k: None)


@pytest.fixture
def gfilm(film):
    return build_group_film(film)


def run_group(root, **kw):
    kw.setdefault("video", CutVideo(ON_PLAN))
    kw.setdefault("check", False)
    return group_take.run_group(root, "G01", **kw), kw["video"]


def piece_clips(root):
    return sorted(p.name for p in (root / "06_generations").glob("S*_T*_*.mp4"))


# ---------------------------------------------------------------- the call

def test_dry_run_prints_the_estimate_and_makes_no_call(gfilm, capsys):
    fake = FakeVideo()
    assert group_take.run_group(gfilm, "G01", dry_run=True, video=fake) == []
    out = capsys.readouterr().out
    assert fake.calls == [] and "dry run: nothing sent" in out
    assert "G01 480p 17s x1, 3 shots in one call" in out and "check-clip review x3" in out
    assert "group check review x1" in out and "If a shot needs a retake: S01 alone" in out
    assert not (gfilm / "06_generations").exists() or piece_clips(gfilm) == []
    assert spend_lines(gfilm) == []


def test_reference_group_sends_one_call(gfilm, capsys):
    made, fake = run_group(gfilm)
    assert made == ["R01"] and len(fake.calls) == 1
    call = fake.calls[0]
    assert call["duration"] == 17 and call["res"] == "480p"
    from story_shorts.backends import ROLES_R2V
    from story_shorts.shotfile import parse_group

    assert call["prompt"] == parse_group(gfilm, "G01").prompt and call["roles"] is ROLES_R2V
    assert call["images"] == [gfilm / "02_references" / "hero.png"]
    assert call["out"] == group_clip(gfilm, "G01", "R01", "480p")
    assert "reference order" in capsys.readouterr().out


def test_frame_group_sends_the_first_start_frame_only(film, capsys):
    build_group_film(film, mode="F2V")
    made, fake = run_group(film)
    assert made == ["R01"]
    assert fake.calls[0]["images"] == [film / "04_frames" / "S01_start.png"]
    assert "G01 sends its frames only" in capsys.readouterr().out


def test_480p_first(gfilm, capsys):
    fake = CutVideo(ON_PLAN)
    with pytest.raises(ProjectError) as e:
        group_take.run_group(gfilm, "G01", res="720p", video=fake, check=False)
    assert str(e.value) == ("G01 has no 480p test run yet, and a group is the take that costs most to get wrong. "
                            "Run it at 480p first (story-shorts shot G01), or pass --skip-test to go straight to 720p")
    assert fake.calls == []
    group_take.run_group(gfilm, "G01", res="720p", dry_run=True, video=fake)  # a dry run notes it and goes on
    assert "note: G01 has no 480p test run yet" in capsys.readouterr().out
    assert group_take.run_group(gfilm, "G01", res="720p", skip_test=True, video=fake, check=False) == ["R01"]


def test_a_logged_480p_run_lifts_the_480p_first_rule(gfilm):
    run_group(gfilm)
    made, fake = run_group(gfilm, res="720p")
    assert made == ["R02"] and fake.calls[0]["res"] == "720p"


def test_a_model_that_cannot_cut_stops_before_any_key(film, monkeypatch):
    build_group_film(film)
    (film / "story-shorts.toml").write_text('title = "Test Film"\n', encoding="utf-8")  # Omni
    (film / ".env").unlink()
    with pytest.raises(ProjectError, match=r"G01: Omni cannot cut within a take"):
        group_take.run_group(film, "G01")


def test_gflow_with_happywan_raises_as_before(gfilm):
    with pytest.raises(ProjectError, match="gflow"):
        group_take.run_group(gfilm, "G01", backend="gflow", video=FakeVideo())


# ---------------------------------------------------------------- the split

def test_split_makes_one_take_per_shot(gfilm):
    made, _ = run_group(gfilm)
    assert piece_clips(gfilm) == ["S01_T01_480p.mp4", "S02_T01_480p.mp4", "S03_T01_480p.mp4"]
    for sid, dur in (("S01", 7), ("S02", 5), ("S03", 5)):
        clip = gfilm / "06_generations" / f"{sid}_T01_480p.mp4"
        assert abs(media.clip_frames(clip) - dur * 24) <= 1 and media.has_audio(clip)
        (t,) = takes(gfilm, sid)
        assert t.group is not None and (t.group.group, t.group.run) == ("G01", "R01") and not t.kept
        assert re.search(r"US\$\d\.\d{3} of US\$1\.700", t.notes) and "alibaba/happywan" in t.notes
        assert t.trim is None and t.head is None
    assert [t.group.index for t in (takes(gfilm, s)[0] for s in ("S01", "S02", "S03"))] == [1, 2, 3]
    (run,) = group_runs(gfilm, "G01")
    assert (run.run, run.res, run.pieces) == ("R01", "480p", [("S01", "T01"), ("S02", "T01"), ("S03", "T01")])
    assert group_clip(gfilm, "G01", "R01", "480p").parent.name == "_groups"


def test_sidecar_has_the_keys_of_the_design(gfilm):
    run_group(gfilm)
    d = json.loads(group_sidecar(gfilm, "G01", "R01", "480p").read_text(encoding="utf-8"))
    assert {"group", "run", "res", "clip", "job", "cost_usd", "seconds", "cuts", "pieces"} <= set(d)
    assert d["clip"] == "06_generations/_groups/G01_R01_480p.mp4" and d["job"] == "fake-1" and d["seconds"] == 17
    assert set(d["cuts"][0]) == {"after", "before", "planned_s", "found_s", "found", "step"}
    assert [c["found"] for c in d["cuts"]] == [True, True]
    assert (d["cuts"][0]["after"], d["cuts"][0]["before"], d["cuts"][0]["planned_s"]) == ("S01", "S02", 7)
    assert set(d["pieces"][0]) == {"shot", "take", "from_s", "to_s", "planned_s", "length_s", "trim_s"}


def test_group_video_is_outside_the_check_clip_pattern(gfilm):
    from story_shorts import check_clip

    run_group(gfilm)
    listed = check_clip.check_all_pending(gfilm, local_only=True, dry_run=True)
    names = [str(x) for x in listed]
    assert not any("_groups" in n or "G01_R" in n for n in names)
    assert sorted(piece_clips(gfilm)) == ["S01_T01_480p.mp4", "S02_T01_480p.mp4", "S03_T01_480p.mp4"]


def test_a_late_cut_trims_the_long_piece_and_says_the_short_one_is_short(gfilm, capsys):
    (gfilm / "01_story").mkdir(exist_ok=True)
    (gfilm / "01_story" / "timing.json").write_text(json.dumps({"shots": {"S02": {"min_s": 5}}}), encoding="utf-8")
    run_group(gfilm, video=CutVideo([(7.625, "white"), (4.375, "gray"), (5, "black")]))
    out = capsys.readouterr().out
    assert re.search(r"warning: G01 R01: the cut between S01 and S02 landed at 7\.6\d* s, 0\.6\d* s after its plan \(7 s\)\.", out)
    assert re.search(r"S01's piece runs 7\.6\d* s against 7 s planned; its row has trim 7s", out)
    assert re.search(r"S02's piece runs 4\.3\d* s against 5 s planned \(0\.6\d* s short\)\. A trim cannot lengthen it\.", out)
    assert "min_s in 01_story/timing.json" in out
    assert takes(gfilm, "S01")[0].trim == 7.0 and takes(gfilm, "S02")[0].trim is None


def test_a_short_video_reports_its_short_last_piece_though_every_cut_is_on_plan(gfilm, capsys):
    run_group(gfilm, video=CutVideo([(7, "white"), (5, "gray"), (3.9, "black")]))
    out = capsys.readouterr().out
    assert "warning: G01 R01: the cut" not in out
    assert re.search(r"S03's piece runs 3\.9\d* s against 5 s planned \(1\.0\d* s short\)\. A trim cannot lengthen it\.", out)
    run_group(gfilm, video=CutVideo([(7, "white"), (5, "gray"), (6.2, "black")]))
    out = capsys.readouterr().out
    assert re.search(r"S03's piece runs 6\.\d+ s against 5 s planned; its row has trim 5s", out)


def test_a_recovered_group_logs_the_job_id_in_its_sidecar(gfilm):
    group_take.recover_group(gfilm, "G01", "job-9", res="480p", video=CutVideo(ON_PLAN), check=False)
    d = json.loads(group_sidecar(gfilm, "G01", "R01", "480p").read_text(encoding="utf-8"))
    assert d["job"] == "job-9"


def test_a_lone_retake_of_a_chained_member_estimates_once_the_piece_before_it_is_kept(gfilm, capsys, monkeypatch):
    from story_shorts.cli import main

    monkeypatch.chdir(gfilm)
    with pytest.raises(ProjectError, match=r"S02 is chained from S01, but no S01 take is marked kept"):
        run_shot(gfilm, "S02", alone=True, dry_run=True, video=FakeVideo())
    keep(gfilm, "S01", res="480p")
    assert main(["shot", "S02", "--alone", "--dry-run"]) == 0
    assert "Estimate (not a quote)" in capsys.readouterr().out


def test_a_short_piece_without_timing_json_stops_after_lengthen_it(gfilm, capsys):
    run_group(gfilm, video=CutVideo([(7.625, "white"), (4.375, "gray"), (5, "black")]))
    out = capsys.readouterr().out
    assert "A trim cannot lengthen it.\n" in out and "min_s" not in out


def test_a_cut_half_a_second_off_prints_nothing(gfilm, capsys):
    run_group(gfilm, video=CutVideo([(7.5, "white"), (4.5, "gray"), (5, "black")]))
    out = capsys.readouterr().out
    assert "landed" not in out and "runs" not in out
    assert takes(gfilm, "S01")[0].trim is None


def test_an_early_cut_suggests_a_head_and_writes_none(gfilm, capsys):
    run_group(gfilm, video=CutVideo([(6.375, "white"), (5.625, "gray"), (5, "black")]))
    out = capsys.readouterr().out
    assert re.search(r"S02 opens 0\.6\d* s before its planned beat; write head 0\.6\d*s in its row", out)
    assert all(t.head is None for s in ("S01", "S02", "S03") for t in takes(gfilm, s))


def test_a_flat_clip_splits_at_the_plan_and_says_so(gfilm, capsys):
    run_group(gfilm, video=CutVideo([(17, "white")]))
    out = capsys.readouterr().out
    assert "warning: G01 R01: no cut found within 1 s of 7 s (between S01 and S02); split at the plan." in out
    d = json.loads(group_sidecar(gfilm, "G01", "R01", "480p").read_text(encoding="utf-8"))
    assert [c["found"] for c in d["cuts"]] == [False, False] and d["cuts"][0]["found_s"] == 7
    assert len(piece_clips(gfilm)) == 3


def test_find_cuts_ignores_a_change_that_is_too_small_to_be_a_cut(tmp_path):
    clip = make_cut_clip(tmp_path / "c.mp4", [(3, "#808080"), (3, "#848484")])  # 4 grey levels apart
    (c,) = group_take.find_cuts(clip, [3.0], 1.0)
    assert not c.found and c.found_s == 3.0 and c.step < group_take.PROVISIONAL_CUT_MIN_STEP


def test_find_cuts_finds_a_cut_and_keeps_order(tmp_path):
    clip = make_cut_clip(tmp_path / "c.mp4", [(2, "white"), (2, "gray"), (2, "black")])
    a, b = group_take.find_cuts(clip, [2.25, 3.75], 1.0)
    assert a.found and abs(a.found_s - 2.0) < 0.05 and b.found and abs(b.found_s - 4.0) < 0.05
    assert a.found_s < b.found_s and a.planned_s == 2.25


def test_count_two_makes_two_runs_and_takes_keep_counting(gfilm):
    made, fake = run_group(gfilm, count=2)
    assert made == ["R01", "R02"] and len(fake.calls) == 2
    assert [t.take for t in takes(gfilm, "S02")] == ["T01", "T02"]
    assert [r.run for r in group_runs(gfilm, "G01")] == ["R01", "R02"]
    assert group_clip(gfilm, "G01", "R02", "480p").exists()


def test_the_spend_line_is_written_even_when_a_cut_fails(gfilm, monkeypatch):
    def boom(*a, **k):
        raise ProjectError("cut failed")

    monkeypatch.setattr(media, "cut_segment", boom)
    with pytest.raises(ProjectError, match="cut failed"):
        run_group(gfilm)
    (line,) = spend_lines(gfilm)
    assert line["item"] == "G01_R01_480p" and line["task"] == "frames" and line["group"] == "G01"
    assert line["run"] == "R01" and line["shots"] == ["S01", "S02", "S03"] and line["seconds"] == 17
    assert all(takes(gfilm, s) == [] for s in ("S01", "S02", "S03"))
    assert group_clip(gfilm, "G01", "R01", "480p").exists()


def test_the_spend_line_of_a_good_run(gfilm):
    run_group(gfilm)
    (line,) = spend_lines(gfilm)
    assert line["item"] == "G01_R01_480p" and line["usd"] == pytest.approx(1.7)


def test_cap_under_the_group_estimate_refuses_before_any_call(gfilm):
    with open(gfilm / "story-shorts.toml", "a", encoding="utf-8") as f:
        f.write("\n[budget]\ncap_usd = 0.5\n")
    fake = CutVideo(ON_PLAN)
    with pytest.raises(ProjectError, match="the budget cap is US\\$0.50"):
        group_take.run_group(gfilm, "G01", video=fake, check=False)
    assert fake.calls == [] and spend_lines(gfilm) == []


def test_wrong_shape_goes_to_raw_and_logs_no_rows(gfilm, capsys):
    fake = CutVideo(ON_PLAN, size=(640, 360))
    made = group_take.run_group(gfilm, "G01", video=fake, check=False)
    assert made == []
    assert (gfilm / "06_generations" / "_raw" / "G01_R01_480p.mp4").exists()
    assert len(spend_lines(gfilm)) == 1 and takes(gfilm, "S01") == [] and group_runs(gfilm, "G01") == []
    assert "no take was logged" in capsys.readouterr().out
    from story_shorts.cli import main



def test_exit_code_is_1_when_a_run_gives_no_video(gfilm, monkeypatch, capsys):
    monkeypatch.chdir(gfilm)
    monkeypatch.setattr(shot_mod, "video_backend_for", lambda *a, **k: FakeVideo(fail=True), raising=False)
    monkeypatch.setattr(group_take, "video_backend_for", lambda *a, **k: FakeVideo(fail=True))
    from story_shorts.cli import main

    assert main(["shot", "G01"]) == 1
    assert "no video; stopping (0 of 1 run(s) made)" in capsys.readouterr().out


def test_a_billed_failure_prints_the_recover_command_and_recover_splits_with_no_spend(gfilm, capsys):
    class Billed(CutVideo):
        def generate(self, *a, **k):  # paid for, no video
            self.billed, self.last_id = 1.7, "job-9"
            return None

    made = group_take.run_group(gfilm, "G01", video=Billed(ON_PLAN), check=False)
    assert made == []
    assert "recover it later, with no new spend: story-shorts shot G01 --recover job-9 --res 480p" in capsys.readouterr().out
    n = len(spend_lines(gfilm))
    assert group_take.recover_group(gfilm, "G01", "job-9", res="480p", video=CutVideo(ON_PLAN), check=False) == "R01"
    assert len(spend_lines(gfilm)) == n
    assert piece_clips(gfilm) == ["S01_T01_480p.mp4", "S02_T01_480p.mp4", "S03_T01_480p.mp4"]
    assert len(spend_lines(gfilm)) == 1  # the billed line only
    notes = takes(gfilm, "S02")[0].notes
    assert "recovered from job-9" in notes and "US$0.000 of the group's recovered call" in notes


def _failing_first_cut(monkeypatch):
    real, state = media.cut_segment, {"n": 0}

    def cut(*a, **k):
        state["n"] += 1
        if state["n"] == 1:
            raise ProjectError("ffmpeg failed")
        return real(*a, **k)

    monkeypatch.setattr(media, "cut_segment", cut)
    return real


def test_the_group_spend_line_carries_the_job_id_and_the_cost_note(gfilm):
    fake = CutVideo(ON_PLAN)
    fake.cost_note = "cost estimated: the poll gave no usage.cost"
    group_take.run_group(gfilm, "G01", video=fake, check=False)
    (line,) = spend_lines(gfilm)
    assert ", id fake-1" in line["detail"] and "; cost estimated: the poll gave no usage.cost" in line["detail"]


def test_a_failed_split_names_the_kept_video_and_the_resplit_spends_nothing(gfilm, capsys, monkeypatch):
    real = _failing_first_cut(monkeypatch)
    with pytest.raises(ProjectError, match="ffmpeg failed"):
        group_take.run_group(gfilm, "G01", video=CutVideo(ON_PLAN), check=False)
    out = capsys.readouterr().out
    assert "the paid video is kept at 06_generations/_groups/G01_R01_480p.mp4 and was not split" in out
    assert "story-shorts shot G01 --recover R01 --res 480p" in out
    assert takes(gfilm, "S01") == [] and group_runs(gfilm, "G01") == []
    monkeypatch.setattr(media, "cut_segment", real)
    monkeypatch.chdir(gfilm)
    n = len(spend_lines(gfilm))
    from story_shorts.cli import main

    assert main(["shot", "G01", "--recover", "R01", "--res", "480p", "--no-check"]) == 0
    assert len(spend_lines(gfilm)) == n == 1  # the call's own line only: no new call, no new spend
    assert piece_clips(gfilm) == ["S01_T01_480p.mp4", "S02_T01_480p.mp4", "S03_T01_480p.mp4"]
    (run,) = group_runs(gfilm, "G01")
    assert run.run == "R01" and [p for p in run.pieces] == [("S01", "T01"), ("S02", "T01"), ("S03", "T01")]
    side = json.loads(group_sidecar(gfilm, "G01", "R01", "480p").read_text(encoding="utf-8"))
    assert side["job"] == "fake-1" and side["run"] == "R01" and len(side["pieces"]) == 3
    assert "split again from R01" in takes(gfilm, "S02")[0].notes
    assert "of US$" in takes(gfilm, "S02")[0].notes and "recovered call" not in takes(gfilm, "S02")[0].notes


def test_a_resplit_of_a_run_that_is_already_split_or_missing_is_refused(gfilm):
    group_take.run_group(gfilm, "G01", video=CutVideo(ON_PLAN), check=False)
    with pytest.raises(ProjectError, match="G01 R01 is already split into takes"):
        group_take.resplit_group(gfilm, "G01", "R01", res="480p", check=False)
    with pytest.raises(ProjectError, match="no kept video 06_generations/_groups/G01_R05_480p.mp4"):
        group_take.resplit_group(gfilm, "G01", "R05", res="480p", check=False)


def test_a_resplit_dry_run_writes_nothing(gfilm, capsys, monkeypatch):
    _failing_first_cut(monkeypatch)
    with pytest.raises(ProjectError):
        group_take.run_group(gfilm, "G01", video=CutVideo(ON_PLAN), check=False)
    assert group_take.resplit_group(gfilm, "G01", "R01", res="480p", dry_run=True) is None
    assert group_runs(gfilm, "G01") == [] and "dry run: nothing sent" in capsys.readouterr().out


def test_recover_dry_run_sends_nothing(gfilm, capsys):
    fake = CutVideo(ON_PLAN)
    assert group_take.recover_group(gfilm, "G01", "job-9", res="480p", video=fake, dry_run=True) is None
    assert fake.calls == [] and "dry run: nothing sent" in capsys.readouterr().out


def test_shot_run_routes_a_group_recover(gfilm, monkeypatch):
    monkeypatch.chdir(gfilm)
    monkeypatch.setattr(group_take, "video_backend_for", lambda *a, **k: CutVideo(ON_PLAN))
    from story_shorts.cli import main

    assert main(["shot", "G01", "--recover", "job-3", "--res", "480p", "--no-check"]) == 0
    assert len(takes(gfilm, "S01")) == 1


# ---------------------------------------------------------------- checks after the split

def test_checks_run_once_per_piece_and_once_for_the_group(gfilm, monkeypatch, capsys):
    from story_shorts import check_clip as cc

    seen, groups = [], []
    monkeypatch.setattr(cc, "check_clip", lambda root, sid, take=None, **k: seen.append((sid, take)) or [])
    monkeypatch.setattr(cg, "check_group", lambda root, gid, run=None, **k: groups.append((gid, run)))
    run_group(gfilm, check=True)
    assert seen == [("S01", "T01"), ("S02", "T01"), ("S03", "T01")] and groups == [("G01", "R01")]

    def bad(*a, **k):
        raise ProjectError("no review model")

    monkeypatch.setattr(cg, "check_group", bad)
    run_group(gfilm, check=True)
    assert "G01 R02: check failed: no review model" in capsys.readouterr().out
    assert len(takes(gfilm, "S01")) == 2


# ---------------------------------------------------------------- retakes of one shot of a group

def test_a_shot_of_a_group_is_refused_with_both_costs(gfilm):
    with pytest.raises(ProjectError) as e:
        run_shot(gfilm, "S02", video=FakeVideo())
    lines = str(e.value).splitlines()
    assert lines[0] == "S02 is in group G01. Choose one:"
    assert lines[1].startswith("  retake it alone: story-shorts shot S02 --alone   (US$")
    assert "5 s at 480p; a chain frame from the piece before it, so it may not match its neighbours" in lines[1]
    assert "--with-refs" in lines[1]
    assert lines[2].startswith("  rerun the group: story-shorts shot G01   (US$") and "for 17 s at 480p; all 3 shots come out again)" in lines[2]


def test_a_dry_run_prints_the_choice_and_exits_0(gfilm, capsys):
    fake = FakeVideo()
    assert run_shot(gfilm, "S02", dry_run=True, video=fake) == []
    assert "S02 is in group G01. Choose one:" in capsys.readouterr().out and fake.calls == []
    from story_shorts.cli import main

    import os
    old = os.getcwd()
    os.chdir(gfilm)
    try:
        assert main(["shot", "S02", "--dry-run"]) == 0
    finally:
        os.chdir(old)


def test_a_chained_shot_can_be_retaken_alone_from_the_piece_before_it(gfilm):
    keep(gfilm, "S01", res="480p")
    fake = FakeVideo()
    assert run_shot(gfilm, "S02", alone=True, video=fake, check=False) == ["T01"]
    assert len(fake.calls) == 1 and fake.calls[0]["duration"] == 5 and len(fake.calls[0]["images"]) == 1
    (t,) = takes(gfilm, "S02")
    assert t.notes.endswith("retake of group G01") and t.group is None and "start from S01 T01" in t.notes


def test_alone_without_a_chain_is_refused_in_a_frame_group(film):
    build_group_film(film, mode="F2V")
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    del spec["shots"][1]["chain"]
    spec["shots"][1]["mode"] = "ING"
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    from story_shorts.prompts import build_prompts

    build_prompts(film)
    with pytest.raises(ProjectError, match=r'S02 is in group G01 but is not chained from S01: set "chain": true'):
        run_shot(film, "S02", alone=True, video=FakeVideo())


def test_a_later_member_with_its_own_start_frame_is_retaken_alone_from_it_as_the_menu_says(film):
    """Every way the refusal menu offers to retake a shot alone can be run."""
    build_group_film(film, mode="F2V")
    from story_shorts.prompts import build_prompts
    from test_shot import _png

    _png(film / "04_frames" / "S02_start.png")
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    del spec["shots"][1]["chain"]
    spec["shots"][1].update(mode="F2V", frames=["S02_start"])
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    build_prompts(film)
    with pytest.raises(ProjectError, match="story-shorts shot S02 --alone.*its own start frame"):
        run_shot(film, "S02", video=FakeVideo())
    fake = FakeVideo()
    assert run_shot(film, "S02", alone=True, video=fake, check=False) == ["T01"]
    assert fake.calls[0]["images"] == [film / "04_frames" / "S02_start.png"]


def test_alone_with_refs_sends_the_group_of_one_prompt_and_the_references(gfilm):
    fake = FakeVideo()
    assert run_shot(gfilm, "S02", alone=True, with_refs=True, video=fake, check=False) == ["T01"]
    call = fake.calls[0]
    assert call["prompt"].startswith("ONE TAKE: 5 s, one shot.")
    assert call["images"] == [gfilm / "02_references" / "hero.png"] and call["duration"] == 5
    assert takes(gfilm, "S02")[0].notes.endswith("retake of group G01 with references")


def _unchain(film, *ids):
    """Take "chain" off the named members of the group and rebuild the prompts."""
    from story_shorts.prompts import build_prompts

    path = film / "05_prompts" / "shots.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    for shot in spec["shots"]:
        if shot["id"] in ids:
            shot.pop("chain", None)
            shot["mode"] = "ING"
    path.write_text(json.dumps(spec), encoding="utf-8")
    build_prompts(film)


def test_alone_on_the_first_member_of_a_reference_group_sends_the_group_references_and_map(film):
    build_group_film(film)
    fake = FakeVideo()
    assert run_shot(film, "S01", alone=True, video=fake, check=False) == ["T01"]
    call = fake.calls[0]
    assert "REFERENCES: Image 1 is Hero: face and costume only." in call["prompt"]
    assert call["prompt"].startswith("ONE TAKE: 7 s, one shot.")
    assert call["images"] == [film / "02_references" / "hero.png"]
    assert takes(film, "S01")[0].notes.endswith("retake of group G01 with references")


def test_alone_on_a_later_unchained_member_of_a_reference_group_sends_the_references_and_map(film):
    build_group_film(film)
    _unchain(film, "S03")
    fake = FakeVideo()
    assert run_shot(film, "S03", alone=True, video=fake, check=False) == ["T01"]
    assert "REFERENCES: Image 1 is Hero" in fake.calls[0]["prompt"]
    assert fake.calls[0]["images"] == [film / "02_references" / "hero.png"]


def test_alone_on_a_chained_member_of_a_reference_group_keeps_the_chain_frame(film):
    build_group_film(film)
    keep(film, "S01", res="480p")
    fake = FakeVideo()
    assert run_shot(film, "S02", alone=True, video=fake, check=False) == ["T01"]
    assert "REFERENCES:" not in fake.calls[0]["prompt"] and len(fake.calls[0]["images"]) == 1
    assert takes(film, "S02")[0].notes.endswith("retake of group G01")


def test_the_first_member_of_a_frame_group_alone_stays_a_normal_shot(film):
    build_group_film(film, mode="F2V")
    fake = FakeVideo()
    assert run_shot(film, "S01", alone=True, video=fake, check=False) == ["T01"]
    assert "REFERENCES:" not in fake.calls[0]["prompt"]
    assert fake.calls[0]["images"] == [film / "04_frames" / "S01_start.png"]


def test_the_retake_choice_says_what_each_lone_retake_sends(film):
    build_group_film(film)
    _unchain(film, "S03")
    first = _choice(film, "S01")
    assert "the group's references and its reference map" in first and "--with-refs" not in first.splitlines()[1]
    assert "a chain frame from the piece before it" in _choice(film, "S02")
    assert "--with-refs to send the group's references" in _choice(film, "S02")
    assert 'no chain frame, so set "chain": true' not in first
    gframe = _choice_frame_group(film)
    assert "its own start frame" in gframe


def _choice(film, sid):
    with pytest.raises(ProjectError) as e:
        run_shot(film, sid, video=FakeVideo())
    return str(e.value)


def _choice_frame_group(film):
    build_group_film(film, mode="F2V")
    return _choice(film, "S01")


def test_alone_on_a_shot_outside_a_group_is_refused(film):
    from test_shot import build_film, happywan_film

    build_film(film)
    happywan_film(film)
    with pytest.raises(ProjectError, match="S01 is not in a group"):
        run_shot(film, "S01", alone=True, video=FakeVideo())


# ---------------------------------------------------------------- everything else keeps working per shot

def test_the_pieces_are_ordinary_takes(gfilm, monkeypatch):
    from story_shorts import cut, flaw_cmd, versions
    from story_shorts.restore_cmd import restore_file

    monkeypatch.chdir(gfilm)
    run_group(gfilm, video=CutVideo([(7.625, "white"), (4.375, "gray"), (5, "black")]))
    for sid in ("S01", "S02", "S03"):  # the user keeps each piece
        f = gfilm / "05_prompts" / f"{sid}.md"
        f.write_text(re.sub(r"\| T01 \| 480p \|  \|", "| T01 | 480p | ✓ |", f.read_text(encoding="utf-8")), encoding="utf-8")
    clip, take = kept_take(gfilm, "S01")
    assert clip.name == "S01_T01_480p.mp4" and take.trim == 7.0
    rows = cut.edit_list(gfilm)
    assert len(rows) == 3
    start = shot_mod._chain_start(gfilm, "S02", "S01", clip, take)
    assert start.exists()
    part = make_clip(gfilm / "06_generations" / "new.part.mp4", seconds=1.0)
    clip2 = gfilm / "06_generations" / "S02_T01_480p.mp4"
    versions.place(part, clip2)
    restore_file(gfilm, "06_generations/S02_T01_480p.mp4")
    assert media.clip_frames(clip2) == 105  # the piece as it was cut (4.375 s) is back
    assert flaw_cmd.log_flaw(gfilm, "S02", "T01", "face drifts after the cut") is not None


def test_the_group_spend_line_records_frame_rate_and_sound(gfilm):
    run_group(gfilm)
    (line,) = spend_lines(gfilm)
    assert line["asked"]["fps"] == 24 and line["asked"]["audio"] is True
    assert line["got"]["fps"] == 24.0 and line["got"]["audio"] is True and line["off"] == []


def test_a_group_on_a_film_that_needs_route_reasons_is_refused_and_a_dry_run_warns(gfilm, capsys):
    brief = gfilm / "01_story" / "brief.md"
    brief.write_text("- **Film kind:** photoreal\n", encoding="utf-8")
    fake = FakeVideo()
    with pytest.raises(ProjectError, match='no "route_reason"'):
        group_take.run_group(gfilm, "G01", video=fake)
    assert group_take.run_group(gfilm, "G01", dry_run=True, video=fake) == []
    assert "warn  01_story/brief.md says" in capsys.readouterr().out


def test_a_group_that_leaves_out_a_locked_prop_is_refused_before_any_call(gfilm, capsys):
    from test_shot import _png

    folder = gfilm / "02_references" / "props" / "compass"
    _png(folder / "hero.png")
    (folder / "prop.md").write_text("# Prop: compass\n\n## Locked description\n> A brass compass.\n", encoding="utf-8")
    spec_path = gfilm / "05_prompts" / "shots.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec["shots"][1]["action"] = "Hero lifts the compass."
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    from story_shorts.prompts import build_prompts

    build_prompts(gfilm)
    capsys.readouterr()
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="G01 names compass.*--allow-missing-refs"):
        group_take.run_group(gfilm, "G01", video=fake, check=False)
    assert fake.calls == [] and spend_lines(gfilm) == []
    group_take.run_group(gfilm, "G01", video=fake, dry_run=True)
    out = capsys.readouterr().out
    assert "a real run would be refused: G01 names compass" in out and "dry run: nothing sent" in out
    made, _ = run_group(gfilm, allow_missing_refs=True)
    assert made and "sent anyway (--allow-missing-refs)" in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--allow-missing-refs", "--allow-prompt-warnings"])
def test_the_command_line_hands_a_group_its_overrides(gfilm, monkeypatch, flag):
    from story_shorts.cli import main

    seen = {}
    monkeypatch.setattr(group_take, "run_group", lambda root, gid, **kw: seen.update(kw) or [])
    monkeypatch.chdir(gfilm)
    main(["shot", "G01", "--dry-run", flag])
    other = {"--allow-missing-refs": "allow_prompt_warnings", "--allow-prompt-warnings": "allow_missing_refs"}[flag]
    assert seen[flag[2:].replace("-", "_")] is True and seen[other] is False
