"""`story-shorts take` and the ledger of paid results: outcomes, the stop after two rejections, high flags that must be
answered, takes made elsewhere, and what `status` says of spend, renders and unfetched jobs."""
import hashlib
import json
import os
import subprocess
import sys

import pytest
from conftest import spend_lines
from fakes import FakeVideo
from helpers import make_clip
from helpers_group import build_group_film
from test_shot import _shot, build_film

from story_shorts import check_clip as cc
from story_shorts import outcomes, progress, spend
from story_shorts.cli import main
from story_shorts.edit import run_edit
from story_shorts.project import ProjectError, load_config
from story_shorts.review import Flag, write_report
from story_shorts.shot import run_shot
from story_shorts.shotfile import append_take, takes


@pytest.fixture(autouse=True)
def _no_checks(monkeypatch):
    """The clip check calls the review model."""
    monkeypatch.setattr(cc, "check_clip", lambda *a, **k: [])


@pytest.fixture
def shots(film, monkeypatch):
    build_film(film, shots=[_shot("S01", attach=["hero"]), _shot("S02", attach=["hero"])], extra_frames=())
    monkeypatch.chdir(film)
    return film


def paid(root, sid="S01", **kw) -> str:
    """One paid take of a shot with a fake video; returns its take id."""
    [tid] = run_shot(root, sid, video=FakeVideo(seconds=4.0), check=False, **kw)
    return tid


def reject(sid, tid, kind="anatomy", reason="six fingers at 2s"):
    assert main(["take", "reject", sid, tid, "--kind", kind, "--reason", reason]) == 0


def ticked(root, sid) -> list:
    return [t.take for t in takes(root, sid) if t.kept]


def report(root, sid, tid, *flags, **extra):
    write_report(root, "clips", f"{sid}_{tid}", [Flag(*f) for f in flags], {"notes": [], **extra})


HIGH = ("anatomy", "high", "a sixth finger", 1.5)


# ---------------------------------------------------------------- the stop after two rejected paid results

def test_a_third_paid_attempt_on_a_twice_rejected_shot_needs_a_cause(shots, capsys):
    reject("S01", paid(shots))
    reject("S01", paid(shots), kind="identity", reason="another face")
    before = spend_lines(shots)
    fake = FakeVideo(seconds=4.0)
    with pytest.raises(ProjectError, match=r"S01 has 2 rejected paid results.*take cause S01.*Nothing was sent"):
        run_shot(shots, "S01", video=fake, check=False)
    assert fake.calls == [] and spend_lines(shots) == before

    capsys.readouterr()
    assert run_shot(shots, "S01", dry_run=True, video=fake, check=False) == []
    out = capsys.readouterr().out
    total = sum(line["usd"] for line in before)
    assert f"S01: 2 paid attempts so far, US${total:.2f}; 2 rejected with no cause recorded since" in out
    assert "Free first: trim the bad stretch off" in out
    assert "warn  S01 has 2 rejected paid results" in out and "dry run: nothing sent" in out

    # another shot is not held back
    assert run_shot(shots, "S02", dry_run=True, video=fake, check=False) == []
    assert "warn  S02" not in capsys.readouterr().out

    assert main(["take", "cause", "S01", "--cause", "the frame shows the hand open", "--change", "reference"]) == 0
    assert paid(shots) == "T03"
    reject("S01", "T03")  # one rejection since the cause is not yet a pattern
    assert paid(shots) == "T04"


def test_a_quote_shows_attempts_spend_and_the_free_option_before_any_rejection(shots, capsys):
    paid(shots)
    capsys.readouterr()
    run_shot(shots, "S01", dry_run=True, check=False)
    out = capsys.readouterr().out
    assert "S01: 1 paid attempt so far, US$0.14" in out and "Free first:" in out and "warn  S01" not in out


@pytest.mark.ffmpeg
def test_the_stop_also_holds_a_paid_edit(shots, capsys):
    first, second = paid(shots), paid(shots)
    reject("S01", first)
    reject("S01", second)
    fake = FakeVideo(seconds=4.0)
    with pytest.raises(ProjectError, match="2 rejected paid results"):
        run_edit(shots, "S01", second, instruction="Give the hand five fingers.", video=fake)
    assert fake.calls == []
    capsys.readouterr()
    assert run_edit(shots, "S01", second, instruction="Give the hand five fingers.", dry_run=True) == ""
    out = capsys.readouterr().out
    assert "S01: 2 paid attempts so far" in out and "warn  S01 has 2 rejected paid results" in out


def test_free_takes_do_not_count_and_a_second_line_on_one_take_is_one_rejection(shots):
    clip = make_clip(shots / "fix.mp4", seconds=2.0)
    assert main(["take", "add", "S01", str(clip), "--note", "local fix", "--cost", "0"]) == 0
    reject("S01", "T01")
    reject("S01", paid(shots))
    reject("S01", "T02", reason="worse at 3s")
    assert len(outcomes.Book(shots).open_rejections("S01")) == 1
    assert paid(shots) == "T03"


def test_a_group_call_is_refused_when_a_member_was_rejected_twice(film, monkeypatch, capsys):
    from story_shorts import group_take

    build_group_film(film)
    monkeypatch.chdir(film)
    for tid in ("T01", "T02"):  # two pieces of S02 from two group calls
        rid = "R01" if tid == "T01" else "R02"
        spend.record(film, "shot", f"G01_{rid}_480p", 1.7, "group", extra={"shots": ["S01", "S02", "S03"]})
        append_take(film, "S02", tid, "480p", f"group G01 {rid} piece 2 of 3, from 7s to 12s of the group take")
        reject("S02", tid)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="S02 has 2 rejected paid results"):
        group_take.run_group(film, "G01", video=fake, check=False)
    assert fake.calls == []
    capsys.readouterr()
    group_take.run_group(film, "G01", dry_run=True, video=fake)
    out = capsys.readouterr().out
    assert "S02: 2 paid attempts so far, US$3.40 (2 of them group calls shared with other shots" in out
    assert "warn  S02 has 2 rejected paid results" in out


def test_the_same_kind_on_two_shots_warns_and_names_both(shots, capsys):
    reject("S01", paid(shots), kind="Lens look", reason="stares into the lens")
    capsys.readouterr()
    reject("S02", paid(shots, "S02"), kind="lens_look", reason="same")
    warning = "the same flaw kind, lens_look, was rejected on S01 T01 and S02 T01"
    assert warning in capsys.readouterr().out
    run_shot(shots, "S02", dry_run=True, check=False)
    assert warning in capsys.readouterr().out
    assert any(warning in line for line in outcomes.status_lines(shots))
    main(["take", "cause", "S01", "--cause", "the clay faces the camera", "--change", "blocking"])
    assert not any("same flaw kind" in line for line in outcomes.status_lines(shots))


def test_reject_needs_a_kind_and_a_take(shots, capsys):
    assert main(["take", "reject", "S01", "T09", "--kind", "motion", "--reason", "x"]) == 2
    assert "no take T09" in capsys.readouterr().err
    tid = paid(shots)
    assert main(["take", "reject", "S01", tid, "--kind", " ", "--reason", "x"]) == 2
    assert not (shots / outcomes.LOG).exists()
    assert main(["take", "cause", "S09", "--cause", "x", "--change", "prompt"]) == 2
    assert main(["take", "cause", "S01", "--cause", "  ", "--change", "prompt"]) == 2
    assert not (shots / outcomes.LOG).exists()


# ---------------------------------------------------------------- high flags

def test_a_take_with_an_unanswered_high_flag_cannot_be_marked_kept(shots, capsys):
    tid = paid(shots)
    report(shots, "S01", tid, HIGH, ("tone", "medium", "a tone jump", 0.5))
    assert main(["take", "keep", "S01", tid]) == 2
    err = capsys.readouterr().err
    assert "#1 [anatomy] at 1.5s: a sixth finger" in err and "tone" not in err
    assert ticked(shots, "S01") == []

    # a dismissal says what was looked at
    assert main(["take", "answer", "S01", tid, "--flag", "1", "--dismissed"]) == 2
    assert "--seen" in capsys.readouterr().err
    assert main(["take", "answer", "S01", tid, "--flag", "2", "--confirmed"]) == 2
    assert main(["take", "answer", "S01", tid, "--flag", "1", "--dismissed", "--image", "no.png"]) == 2
    assert main(["take", "keep", "S01", tid]) == 2 and ticked(shots, "S01") == []

    assert main(["take", "answer", "S01", tid, "--flag", "1", "--dismissed", "--seen", "1.4, 1.6s"]) == 0
    [answer] = [json.loads(x) for x in (shots / outcomes.ANSWERS).read_text(encoding="utf-8").splitlines()]
    assert answer["verdict"] == "dismissed" and answer["seen"] == [1.4, 1.6] and answer["text"] == "a sixth finger"
    assert main(["take", "keep", "S01", tid]) == 0 and ticked(shots, "S01") == [tid]


def test_a_confirmed_flag_and_an_image_are_answers_too(shots, capsys):
    tid = paid(shots)
    report(shots, "S01", tid, HIGH, ("set_continuity", "high", "a second lamp", 2.0))
    (shots / "qc" / "still.png").parent.mkdir(exist_ok=True)
    (shots / "qc" / "still.png").write_bytes(b"png")
    assert main(["take", "answer", "S01", tid, "--flag", "1", "--confirmed"]) == 0
    assert main(["take", "answer", "S01", tid, "--flag", "2", "--dismissed", "--image", "qc/still.png"]) == 0
    capsys.readouterr()
    assert main(["take", "answer", "S01", tid]) == 0
    out = capsys.readouterr().out
    assert "a sixth finger [confirmed]" in out and "a second lamp [dismissed]" in out
    assert main(["take", "keep", "S01", tid]) == 0
    # a later check with another finding asks again
    report(shots, "S01", tid, ("identity", "high", "another face", 1.0))
    assert main(["take", "keep", "S01", tid]) == 2


def test_a_free_remeasure_keeps_the_paid_reviews_high_flags_open(shots):
    tid = paid(shots)
    issue = {"t": 1.5, "category": "anatomy", "severity": "high", "what": "a sixth finger"}
    withdrawn = {"t": 2.5, "category": "object_permanence", "severity": "high", "what": "a cup vanishes"}
    report(shots, "S01", tid, review={"verdict": "reject", "issues": [issue, withdrawn]},
           confirmation={"issues": [{**withdrawn, "confirmed": False}]})
    assert outcomes.high_flags(shots, "S01", tid) == [{"category": "anatomy", "at": 1.5, "text": "a sixth finger"}]


def test_status_and_cut_list_a_row_ticked_by_hand_with_an_unanswered_flag(shots, capsys):
    one, two = paid(shots), paid(shots, "S02")
    report(shots, "S02", two, HIGH)
    for sid, tid in (("S01", one), ("S02", two)):
        md = shots / "05_prompts" / f"{sid}.md"
        md.write_text(md.read_text(encoding="utf-8").replace(f"| {tid} | 360p |  |", f"| {tid} | 360p | ✓ |"),
                      encoding="utf-8")
    for command in ("status", "cut"):
        capsys.readouterr()
        assert main([command]) == 0
        out = capsys.readouterr().out
        assert "nobody answered" in out and f"S02 {two} #1 [anatomy] at 1.5s" in out and f"S01 {one} #" not in out


def test_keep_unticks_the_other_take_and_records_it_as_superseded(shots):
    one, two = paid(shots), paid(shots)
    assert main(["take", "keep", "S01", one]) == 0 and ticked(shots, "S01") == [one]
    assert outcomes.Book(shots).of_item(f"S01_{one}_360p") == "used" and not (shots / outcomes.LOG).exists()
    assert main(["take", "keep", "S01", two]) == 0 and ticked(shots, "S01") == [two]
    assert outcomes.Book(shots).of_item(f"S01_{one}_360p") == "superseded"
    assert main(["take", "keep", "S01", one]) == 0  # back again: the latest line wins
    book = outcomes.Book(shots)
    assert book.of_item(f"S01_{one}_360p") == "used" and book.of_item(f"S01_{two}_360p") == "superseded"
    reject("S01", one)  # a rejected take is no longer kept
    assert ticked(shots, "S01") == []


# ---------------------------------------------------------------- take add

def sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.ffmpeg
def test_take_add_refuses_a_wrong_shape_and_records_nothing(shots, capsys):
    clip = make_clip(shots / "wide.mp4", seconds=2.0, size=(320, 180))
    md = (shots / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert main(["take", "add", "S01", str(clip), "--note", "x", "--cost", "1.0"]) == 2
    assert "not the film's 9:16" in capsys.readouterr().err
    assert spend_lines(shots) == [] and takes(shots, "S01") == []
    assert (shots / "05_prompts" / "S01.md").read_text(encoding="utf-8") == md
    assert not list((shots / "06_generations").glob("S01_*"))


@pytest.mark.ffmpeg
def test_take_add_records_an_accepted_clip_with_silent_sound_and_its_cost(shots, capsys):
    from story_shorts import media

    clip = make_clip(shots / "out" / "patched.mp4", seconds=2.0, audio=False)
    before = sha(clip)
    assert main(["take", "add", "S01", str(clip), "--note", "trim 3s by hand | twice", "--cost", "0.7",
                 "--keep"]) == 0
    out = capsys.readouterr().out
    assert "length is not as planned" in out and "check-clip S01 --take T01" in out
    target = shots / "06_generations" / "S01_T01_180p.mp4"
    assert sha(clip) == before and media.has_audio(target) and media.clip_frames(target) == media.clip_frames(clip)
    [row] = takes(shots, "S01")
    assert row.kept and row.res == "180p" and row.trim is None
    assert row.notes == "added from patched.mp4, US$0.700, silent sound added: trim: 3s by hand / twice"
    [line] = spend_lines(shots)
    assert (line["command"], line["item"], line["usd"]) == ("take", "S01_T01_180p", 0.7)

    free = make_clip(shots / "free.mp4", seconds=2.0)
    assert main(["take", "add", "S01", "free.mp4", "--note", "reversed", "--cost", "0", "--res", "720p"]) == 0
    assert len(spend_lines(shots)) == 1
    assert sha(shots / "06_generations" / "S01_T02_720p.mp4") == sha(free)
    assert ticked(shots, "S01") == ["T01"]
    assert main(["take", "add", "S01", "free.mp4", "--note", "x", "--cost", "-1"]) == 2


# ---------------------------------------------------------------- status and the table

def test_status_shows_used_and_rejected_spend_apart_with_a_hit_rate(shots, capsys):
    one, two, _three = paid(shots), paid(shots), paid(shots, "S02")
    main(["take", "keep", "S01", one])
    reject("S01", two)
    spend.record(shots, "edit", "S01_T03_360p", 0.5, "edit", extra={"model": "m/edit"})
    append_take(shots, "S01", "T03", "360p", "edit of T01")
    reject("S01", "T03")
    spend.record(shots, "narrate", "L01", 9.0, "not a video")
    capsys.readouterr()
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Paid results: used US$0.14, rejected US$0.64, open US$0.14" in out
    assert "  edit on m/edit: used US$0.00, rejected US$0.50, open US$0.00; hit rate 0 of 1 judged (0%)" in out
    model = load_config(shots).models["video"]
    assert f"  shot on {model}: used US$0.14, rejected US$0.14, open US$0.14; hit rate 1 of 2 judged (50%)" in out
    assert "Stopped: S01 has 2 rejected paid results" in out


def test_a_refused_video_counts_as_rejected_and_a_lost_one_as_open(shots):
    spend.record(shots, "shot", "S01_T01_360p", 0.3, "wrong shape", extra={"off": ["shape"]})
    spend.record(shots, "shot", "S01_T02_360p", 0.2, "billed, no video; interaction abc", extra={"no_video": True})
    spend.record(shots, "shot", "S01_T03_360p", 0.1, "billed, no video; no interaction id", extra={"no_video": True})
    assert [c.outcome for c in outcomes.Book(shots).calls()] == ["rejected", "open", "rejected"]
    append_take(shots, "S01", "T04", "360p", "recovered from abc")
    reject("S01", "T04")
    assert [c.outcome for c in outcomes.Book(shots).calls()] == ["rejected", "rejected", "rejected"]
    assert len(outcomes.Book(shots).open_rejections("S01")) == 1


def test_batch_table_prints_item_cost_outcome_and_reason(shots, capsys):
    one, two = paid(shots), paid(shots)
    reject("S01", two, kind="motion", reason="slides at 2s")
    capsys.readouterr()
    lines = outcomes.batch_table(shots, ["S01 T01", "S01_T02_360p"])
    assert capsys.readouterr().out.splitlines() == lines
    assert lines[0].split() == ["item", "cost", "outcome", "reason"]
    assert lines[1].split() == ["S01_T01_360p", "US$0.14", "open"]
    assert lines[2].split(None, 3) == ["S01_T02_360p", "US$0.14", "rejected", "motion: slides at 2s"]
    assert main(["take", "table"]) == 0
    assert capsys.readouterr().out.splitlines() == lines
    assert one == "T01"
    assert main(["take", "table", "nonsense"]) == 2
    append_take(shots, "S02", "T01", "360p", "group G01 R01 piece 2 of 3, from 7s to 12s of the group take")
    assert outcomes.batch_table(shots, ["S02 T01"])[1].split() == ["S02_T01_360p", "in", "G01", "R01", "open"]


def test_a_torn_or_foreign_line_does_not_break_the_ledger(shots):
    reject("S01", paid(shots))
    with open(shots / outcomes.LOG, "a", encoding="utf-8") as f:
        f.write('{"item": "S01_T0\n[1]\n')
    reject("S01", paid(shots))
    assert len(outcomes.Book(shots).open_rejections("S01")) == 2


def dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_status_shows_a_running_render_and_marks_a_dead_one_interrupted(shots, capsys):
    running = shots / "03_blender" / "shots" / "S01" / "clay" / progress.FILE
    with progress.Progress(running, "S01 clay", 100) as p:
        p.step(40)
        lines = outcomes.render_lines(shots)
    assert len(lines) == 1
    assert lines[0].startswith("Rendering: S01 clay, 40 of 100 frames done, about ") and lines[0].endswith(" left")
    assert outcomes.render_lines(shots) == []  # a finished render is not listed

    data = progress.read(running)
    data.update(state="running", pid=dead_pid(), frames_done=40)
    running.write_text(json.dumps(data), encoding="utf-8")
    other = shots / "03_blender" / "shots" / "S02" / "driver" / progress.FILE
    other.parent.mkdir(parents=True)
    other.write_text(json.dumps({**data, "state": "failed", "pid": os.getpid()}), encoding="utf-8")
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Interrupted render: S01 clay, 40 of 100 frames done; story-shorts clay S01" in out
    assert "Failed render: S02 driver, 40 of 100 frames done; story-shorts driver S02" in out


def test_status_lists_paid_jobs_that_were_never_fetched(shots, capsys):
    claims = shots / ".story-shorts" / "claims"
    claims.mkdir(parents=True)
    for label, state, job in (("S01_T01_720p", "submitted", "job-1"), ("S02_T01_720p", "sent", None),
                              ("S02_T02_720p", "claimed", None), ("S02_T03_720p", "done", "job-3")):
        (claims / f"{label}.claim").write_text(json.dumps({"label": label, "state": state, "job_id": job, "ts": 0}),
                                               encoding="utf-8")
    (claims / "junk.claim").write_text("not json", encoding="utf-8")
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "S01_T01_720p (job job-1" in out and "story-shorts shot S01 --recover job-1 --res 720p" in out
    assert "may have started: S02_T01_720p" in out
    assert "S02_T02" not in out and "S02_T03" not in out


def test_status_of_a_film_that_paid_for_nothing_adds_no_lines(shots):
    assert outcomes.status_lines(shots) == []
