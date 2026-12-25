"""`story-shorts take` and the ledger of paid results: outcomes, the stop after two rejections, high flags that must be
answered, takes made elsewhere, and what `status` says of spend, renders and unfetched jobs."""
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

import pytest
from PIL import Image
from conftest import spend_lines
from fakes import FakeVideo
from helpers import make_clip
from helpers_group import build_group_film
from test_shot import _shot, build_film

from story_shorts import check_clip as cc
from story_shorts import claims as job_claims
from story_shorts import outcomes, paid_results, progress, shotfile, spend, take_cmd
from story_shorts.cli import main
from story_shorts.edit import run_edit
from story_shorts.project import ProjectError, load_config
from story_shorts.review import Flag, write_report
from story_shorts.shot import held_take, next_free_take, recover_take, run_shot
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
    Image.new("RGB", (9, 16)).save(shots / "qc" / "still.png")
    # any other file is no picture of the frames
    assert main(["take", "answer", "S01", tid, "--flag", "2", "--dismissed", "--image", "story-shorts.toml"]) == 2
    assert "not an image" in capsys.readouterr().err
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


def test_an_answer_without_a_flag_number_records_nothing(shots, capsys):
    tid = paid(shots)
    report(shots, "S01", tid, HIGH)
    assert main(["take", "answer", "S01", tid, "--dismissed", "--seen", "1.5"]) == 2
    assert "--flag N" in capsys.readouterr().err and not (shots / outcomes.ANSWERS).exists()
    # a take that was never checked is not said to have no flag
    assert main(["take", "answer", "S02", "T01"]) == 2
    assert "no check-clip report" in capsys.readouterr().err


def test_a_group_reviews_high_flag_holds_the_piece_it_touches(shots, capsys):
    """The review of a group's whole video flags one shot: that piece is not kept unanswered, the other one is."""
    for sid, piece in (("S01", 1), ("S02", 2)):
        append_take(shots, sid, "T01", "360p", f"group G01 R01 piece {piece} of 2, from 0s to 6s of the group take")
        (shots / "06_generations").mkdir(exist_ok=True)
        (shots / "06_generations" / f"{sid}_T01_360p.mp4").write_bytes(b"clip")
    folder = shots / "qc" / "groups"
    folder.mkdir(parents=True, exist_ok=True)
    flag = {"category": "identity", "severity": "high", "text": "(between S02 and S02) another face", "at": 7.0}
    (folder / "G01_R01.json").write_text(json.dumps({"review": {"verdict": "reject"}, "flags": [flag]}),
                                         encoding="utf-8")
    assert main(["take", "keep", "S01", "T01"]) == 0
    assert main(["take", "keep", "S02", "T01"]) == 2
    assert "#1 [identity] at 7s of G01 R01" in capsys.readouterr().err
    assert main(["take", "answer", "S02", "T01", "--flag", "1", "--dismissed", "--seen", "7.0"]) == 0
    assert main(["take", "keep", "S02", "T01"]) == 0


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

def test_every_replaced_take_stays_superseded_however_often_the_tick_moves(shots):
    one, two = paid(shots), paid(shots)
    for tid in (one, two, one, two):
        assert main(["take", "keep", "S01", tid]) == 0
    book = outcomes.Book(shots)
    assert [c.outcome for c in book.calls()] == ["superseded", "used"]


def test_runs_marking_takes_of_one_shot_at_once_leave_one_tick_and_a_true_ledger(shots, monkeypatch):
    """Each run reads which take is ticked before it ticks its own: two at once must not both read the old tick."""
    one, two, three = paid(shots), paid(shots), paid(shots)
    take_cmd.keep_take(shots, "S01", one)
    real = shotfile.tick_take

    def slow(*a, **k):
        time.sleep(0.3)  # both runs have read the table by now unless one holds the other back
        real(*a, **k)

    monkeypatch.setattr(shotfile, "tick_take", slow)
    failed = []

    def keep(tid):
        try:
            take_cmd.keep_take(shots, "S01", tid)
        except Exception as e:  # pragma: no cover - reported below
            failed.append(e)

    runs = [threading.Thread(target=keep, args=(tid,)) for tid in (two, three)]
    for t in runs:
        t.start()
    for t in runs:
        t.join()
    assert failed == []
    [kept] = ticked(shots, "S01")
    book = outcomes.Book(shots)
    assert {c.item.split("_")[1]: c.outcome for c in book.calls()} == {
        tid: "used" if tid == kept else "superseded" for tid in (one, two, three)}


def test_a_call_that_gave_no_video_keeps_its_own_outcome(shots):
    """Its take id is given out again, so the next take's outcome must not be read as its outcome."""
    class Lost(FakeVideo):
        def generate(self, *a, **k):
            self.billed, self.last_id, self.recoverable = 0.5, "job-lost", True
            return None

    assert run_shot(shots, "S01", video=Lost(), check=False) == []
    tid = paid(shots)
    assert tid == "T01"
    reject("S01", tid)
    book = outcomes.Book(shots)
    assert [(c.usd, c.outcome) for c in book.calls()][0] == (0.5, "open")
    assert book.calls()[1].outcome == "rejected"
    lines = outcomes.batch_table(shots, ["S01 T01"])
    assert len(lines) == 3 and "billed, no video" in lines[1] and "US$0.50" in lines[1]
    # recovered and kept, the money of the lost call reads used
    append_take(shots, "S01", "T02", "360p", "recovered from job-lost")
    (shots / "06_generations" / "S01_T02_360p.mp4").write_bytes(b"clip")
    assert main(["take", "keep", "S01", "T02"]) == 0
    assert [c.outcome for c in outcomes.Book(shots).calls()] == ["used", "rejected"]


def test_a_spend_log_from_before_outcomes_reads_as_open_and_refuses_nothing(shots, capsys):
    for n, detail in ((1, "api, 6s"), (2, "api, clay restyle 4s, wrong shape"), (3, "billed, no video; interaction x1")):
        spend.record(shots, "shot", f"S01_T0{n}_360p", 0.2, detail)
    spend.record(shots, "shot", "G01_R01_360p", 1.0, "api, group of 2")  # no "shots" list in an old line
    assert [c.outcome for c in outcomes.Book(shots).calls()] == ["open"] * 4
    assert run_shot(shots, "S01", dry_run=True, check=False) == []
    out = capsys.readouterr().out
    assert "3 paid attempts so far, US$0.60" in out and "warn  S01" not in out
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Paid results: used US$0.00, rejected US$0.00, open US$1.60" in out
    assert "open US$1.60; nothing judged yet" in out
    assert paid(shots).startswith("T")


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
    for label, state, job in (("S01_720p", "submitted", "job-1"), ("S02_720p", "sent", None),
                              ("S03_720p", "claimed", None), ("S04_720p", "done", "job-3")):
        (claims / f"{label}.json").write_text(json.dumps({"label": label, "state": state, "job_id": job, "ts": 0}),
                                              encoding="utf-8")
    (claims / "junk.json").write_text("not json", encoding="utf-8")
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "S01_720p (job job-1" in out and "story-shorts shot S01 --recover job-1 --res 720p" in out
    assert "may have started: S02_720p" in out
    assert "S03_720p" not in out and "S04_720p" not in out


def test_only_the_records_in_the_claims_folder_are_paid_jobs(shots):
    state = shots / ".story-shorts"
    record = json.dumps({"state": "submitted", "job_id": "job-1", "ts": 0})
    for name in ("claims/S01_720p.claim", "S02_720p.job.json", "jobs/S03_720p.json", "claims/old/S04_720p.json"):
        (state / name).parent.mkdir(parents=True, exist_ok=True)
        (state / name).write_text(record, encoding="utf-8")
    assert outcomes.job_records(shots) == []


@pytest.mark.ffmpeg
def test_take_add_never_logs_the_money_for_one_video_twice(shots, capsys):
    clip = make_clip(shots / "out é" / "a patched clip.mp4", seconds=2.0, audio=False)
    add = ["take", "add", "S01", str(clip), "--note", "patched", "--cost", "0.5"]
    assert main(add) == 0
    capsys.readouterr()
    assert main(add) == 2
    assert "already in the spend log as S01_T01_180p" in capsys.readouterr().err
    paid_tid = paid(shots)  # a take of `shot`, whose call is logged, added again with a cost
    own = shots / "06_generations" / f"S01_{paid_tid}_360p.mp4"
    make_clip(own, seconds=2.0)
    assert main(["take", "add", "S01", str(own), "--note", "copy", "--cost", "0.1"]) == 2
    assert len(spend_lines(shots)) == 2 and len(takes(shots, "S01")) == 2
    assert main(["take", "add", "S01", str(own), "--note", "copy", "--cost", "0"]) == 0
    assert not list((shots / "06_generations").glob("_adding_*"))


@pytest.mark.ffmpeg
def test_a_free_take_is_never_counted_as_paid(shots):
    """Not by the words of its note, and not through the id of a call that gave no video."""
    spend.record(shots, "shot", "S01_T01_180p", 0.5, "billed, no video; no interaction id", extra={"no_video": True})
    clip = make_clip(shots / "fix.mp4", seconds=2.0)
    tid = take_cmd.add_take(shots, "S01", clip, note="sky recovered from T01, group G01 R01 piece 1 of 2", cost=0)
    assert tid == "T02"  # T01 is the lost call's
    [row] = takes(shots, "S01")
    assert row.group is None and "recovered from" not in row.notes
    assert not outcomes.Book(shots).paid("S01_T02_180p")
    assert main(["take", "reject", "S01", "T01", "--kind", "motion", "--reason", "x"]) == 2  # no video to reject


@pytest.mark.ffmpeg
def test_takes_added_at_once_get_their_own_ids(shots, monkeypatch):
    clips = [make_clip(shots / f"{n}.mp4", seconds=n) for n in (1.0, 2.0)]
    real = take_cmd.next_free_take

    def slow(*a, **k):
        tid = real(*a, **k)
        time.sleep(0.3)
        return tid

    monkeypatch.setattr(take_cmd, "next_free_take", slow)
    runs = [threading.Thread(target=take_cmd.add_take, args=(shots, "S01", c), kwargs={"note": "x", "cost": 0})
            for c in clips]
    for t in runs:
        t.start()
    for t in runs:
        t.join()
    assert sorted(t.take for t in takes(shots, "S01")) == ["T01", "T02"]
    saved = sorted((shots / "06_generations").glob("S01_*.mp4"))
    assert sorted(map(sha, saved)) == sorted(map(sha, clips))  # neither wrote over the other


@pytest.mark.ffmpeg
def test_the_same_add_run_twice_at_once_logs_the_money_once(shots, monkeypatch):
    clip = make_clip(shots / "fix.mp4", seconds=2.0)
    real = take_cmd._refuse_logged

    def slow(*a):
        real(*a)
        time.sleep(0.5)

    monkeypatch.setattr(take_cmd, "_refuse_logged", slow)
    refused = []

    def add():
        try:
            take_cmd.add_take(shots, "S01", clip, note="x", cost=0.5)
        except ProjectError as e:
            refused.append(str(e))

    runs = [threading.Thread(target=add) for _ in range(2)]
    for t in runs:
        t.start()
    for t in runs:
        t.join()
    assert len(spend_lines(shots)) == 1 and len(takes(shots, "S01")) == 1
    assert len(refused) == 1 and "already in the spend log" in refused[0]
    assert not list((shots / "06_generations").glob("_adding_*"))


def test_status_tells_a_job_a_process_is_on_from_one_left_behind(shots):
    claims = shots / ".story-shorts" / "claims"
    claims.mkdir(parents=True)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        for label, state, job, pid in (("S01_720p", "submitted", "job-1", other.pid),
                                       ("S02_720p", "submitted", "job-2", dead_pid()),
                                       ("S03_480p", "sent", None, dead_pid())):
            (claims / f"{label}.json").write_text(
                json.dumps({"label": label, "state": state, "job_id": job, "pid": pid, "ts": 0}), encoding="utf-8")
        held, let_go = threading.Event(), threading.Event()

        def working():  # the one sign that a command is on a record: the lock it holds (claims.working)
            with job_claims.working(shots, "S01_720p"):
                held.set()
                let_go.wait(30)

        command = threading.Thread(target=working)
        command.start()
        assert held.wait(30)
        try:
            running, left, sent = outcomes.job_lines(shots)
        finally:
            let_go.set()
            command.join()
        # its process number is in use, by whoever the system gave it to next: it says nothing
        assert "story-shorts shot S01 --recover job-1 --res 720p" in outcomes.job_lines(shots)[0]
    finally:
        other.kill()
        other.wait()
    assert running.startswith("Paid job running: S01_720p (job job-1") and "--recover" not in running
    assert "story-shorts shot S02 --recover job-2 --res 720p" in left
    assert "may have started: S03_480p" in sent and "story-shorts shot S03 --recover <job id> --res 480p" in sent


def test_status_of_a_film_that_paid_for_nothing_adds_no_lines(shots):
    assert outcomes.status_lines(shots) == []


# ---------------------------------------------------------------- a paid trial that was never meant to be kept

def test_a_test_take_counts_neither_against_the_shot_nor_in_the_hit_rate(shots, capsys):
    reject("S01", paid(shots))
    trial = paid(shots)
    assert main(["take", "keep", "S01", trial]) == 0
    capsys.readouterr()
    assert main(["take", "reject", "S01", trial, "--test", "--reason", "trying the look"]) == 0
    assert f"test S01_{trial}_360p: trying the look" in capsys.readouterr().out
    assert ticked(shots, "S01") == [] and len(outcomes.Book(shots).open_rejections("S01")) == 1
    paid(shots)  # one rejection and one test: not a patch loop
    text = "\n".join(outcomes.status_lines(shots))
    assert "rejected US$0.14, open US$0.14, test US$0.14" in text and "hit rate 0 of 1 judged" in text


def test_a_rejected_take_cannot_be_made_a_test_to_get_past_the_stop(shots, capsys):
    reject("S01", paid(shots))
    second = paid(shots)
    reject("S01", second)
    capsys.readouterr()
    assert main(["take", "reject", "S01", second, "--test", "--reason", "was only a test"]) == 2
    assert "take cause S01" in capsys.readouterr().err
    assert len(outcomes.Book(shots).open_rejections("S01")) == 2
    assert main(["take", "reject", "S02", paid(shots, "S02"), "--test", "--reason", " "]) == 2
    assert main(["take", "reject", "S02", "T01", "--reason", "no kind"]) == 2


@pytest.mark.ffmpeg
def test_a_line_separator_in_typed_or_reported_text_does_not_lose_its_line(shots):
    a = paid(shots)
    report(shots, "S01", a, ("anatomy", "high", "a sixth finger\u2028on the left hand", 1.5))
    assert main(["take", "answer", "S01", a, "--flag", "1", "--dismissed", "--seen", "1.5"]) == 0
    assert main(["take", "keep", "S01", a]) == 0
    b, c = paid(shots), paid(shots)
    reject("S01", b, reason="six fingers\u2028at 2s")
    reject("S01", c, reason="a bent\x85wrist at 3s")
    assert len(outcomes.Book(shots).open_rejections("S01")) == 2
    assert main(["take", "cause", "S01", "--cause", "the pose\u2029hides the hand", "--change", "blocking"]) == 0
    assert outcomes.Book(shots).open_rejections("S01") == []


# ---------------------------------------------------------------- one take id, one run

class Meanwhile(FakeVideo):
    """A video model during whose first call another command runs, before this call's video is on disk."""

    def __init__(self, other, **kw):
        super().__init__(**{"seconds": 4.0, **kw})
        self.other = other

    def _run_other(self):
        other, self.other = self.other, None
        if other:
            other()

    def generate(self, *a, **k):
        self._run_other()
        return super().generate(*a, **k)

    def edit(self, *a, **k):
        self._run_other()
        return super().edit(*a, **k)

    def recover(self, *a, **k):
        self._run_other()
        return super().recover(*a, **k)


def held(root) -> list:
    return list((root / ".story-shorts" / "held_takes").glob("*"))


def paid_files(root) -> list:
    return sorted(p.name for p in (root / "06_generations").glob("S01_T*.mp4"))


@pytest.mark.ffmpeg
def test_a_second_shot_run_during_a_call_gets_its_own_take(shots):
    other = []
    model = Meanwhile(lambda: other.append(paid(shots)))
    [first] = run_shot(shots, "S01", video=model, check=False)
    assert (first, other) == ("T01", ["T02"])
    assert paid_files(shots) == ["S01_T01_360p.mp4", "S01_T02_360p.mp4"] and held(shots) == []


@pytest.mark.ffmpeg
@pytest.mark.parametrize("call", ["edit", "recover"])
def test_take_add_during_a_paid_call_does_not_take_its_id(shots, call):
    clip = make_clip(shots / "fix.mp4", seconds=2.0)
    paid(shots)
    model = Meanwhile(lambda: take_cmd.add_take(shots, "S01", clip, note="local fix", cost=0, res="360p"))
    if call == "edit":
        tid = run_edit(shots, "S01", "T01", instruction="Make the sky blue.", video=model)
    else:
        tid = recover_take(shots, "S01", "job-1", res="360p", check=False, video=model)
    assert tid == "T02"
    assert sorted(t.take for t in takes(shots, "S01")) == ["T01", "T02", "T03"]
    assert sha(shots / "06_generations" / "S01_T03_360p.mp4") == sha(clip)  # the free take, not written over
    assert held(shots) == []


def test_an_id_is_held_only_while_its_run_lives_and_frees_after_a_failed_call(shots):
    with held_take(shots, "S01") as tid:
        assert tid == "T01" and next_free_take(shots, "S01") == "T02" and next_free_take(shots, "S02") == "T01"
    assert next_free_take(shots, "S01") == "T01"  # a call that gave no video leaves the id to the next run
    mark = shots / ".story-shorts" / "held_takes" / "S01_T01"
    mark.write_text(str(dead_pid()), encoding="utf-8")
    assert next_free_take(shots, "S01") == "T01"


@pytest.mark.ffmpeg
def test_a_group_split_leaves_a_held_take_id_alone(film, monkeypatch):
    from story_shorts import group_take

    build_group_film(film)
    monkeypatch.chdir(film)
    with held_take(film, "S02"):
        group_take.run_group(film, "G01", video=FakeVideo(seconds=17.0), check=False)
    assert [t.take for sid in ("S01", "S02", "S03") for t in takes(film, sid)] == ["T01", "T02", "T01"]


def group_files(root, folder="_groups") -> list:
    return sorted(p.name for p in (root / "06_generations" / folder).glob("G01_R*.mp4"))


@pytest.mark.ffmpeg
@pytest.mark.parametrize("call", ["run", "recover"])
def test_a_group_run_during_a_paid_group_call_gets_its_own_run_id(film, monkeypatch, call):
    from story_shorts import group_take

    build_group_film(film)
    monkeypatch.chdir(film)
    other = []
    model = Meanwhile(lambda: other.extend(group_take.run_group(film, "G01", video=FakeVideo(seconds=17.0),
                                                                check=False)), seconds=17.0)
    if call == "run":
        [first] = group_take.run_group(film, "G01", video=model, check=False)
    else:
        first = group_take.recover_group(film, "G01", "job-1", res="480p", check=False, video=model)
    assert (first, other) == ("R01", ["R02"])
    assert group_files(film) == ["G01_R01_480p.mp4", "G01_R02_480p.mp4"] and held(film) == []
    assert sorted(r.run for r in shotfile.group_runs(film, "G01")) == ["R01", "R02"]


@pytest.mark.ffmpeg
def test_a_wrong_shape_group_video_keeps_its_run_id(film, monkeypatch):
    from story_shorts import group_take

    build_group_film(film)
    monkeypatch.chdir(film)
    for _ in range(2):
        assert group_take.run_group(film, "G01", video=FakeVideo(seconds=17.0, size=(320, 180)), check=False) == []
    assert group_files(film, "_raw") == ["G01_R01_480p.mp4", "G01_R02_480p.mp4"]  # the first one is not written over


# ---------------------------------------------------------------- what status counts as paid

@pytest.mark.ffmpeg
def test_a_free_added_take_is_not_one_of_the_paid_videos(shots):
    clip = make_clip(shots / "fix.mp4", seconds=2.0)
    take_cmd.add_take(shots, "S01", clip, note="local fix", cost=0)
    assert paid_results.lines(shots) == []
    paid(shots)
    assert paid_results.lines(shots)[0] == "Paid videos: 1 take; US$0.14 in all"


def test_a_suggested_blocking_change_is_not_offered_as_a_free_fix(shots, capsys):
    reject("S01", paid(shots))
    stored = shots / "qc" / "clips" / "S01_T01.json"
    stored.parent.mkdir(parents=True, exist_ok=True)
    for fix, offered in (("blocking", False), ("trim", True)):  # the take made from a blocking change is paid
        stored.write_text(json.dumps({"suggested_fix": fix, "flags": []}), encoding="utf-8")
        lines = outcomes.history(outcomes.Book(shots), "S01")
        assert any("suggests a free fix for T01" in x for x in lines) is offered



@pytest.mark.ffmpeg
def test_keep_in_a_clone_holds_the_rows_high_flags_against_the_answers(shots):
    tid = paid(shots)
    cc.note_take(shots, "S01", tid, "reject 3/10, 1 issues (1 high)")  # the report is left out of the clone
    with pytest.raises(ProjectError, match="not here"):
        take_cmd.keep_take(shots, "S01", tid)
    assert ticked(shots, "S01") == []
    report(shots, "S01", tid, ("identity", "high", "the face changes", 1.0))
    assert main(["take", "answer", "S01", tid, "--flag", "1", "--dismissed", "--seen", "1.0"]) == 0
    (shots / "qc" / "clips" / f"S01_{tid}.json").unlink()  # the answers are kept in git
    take_cmd.keep_take(shots, "S01", tid)
    assert ticked(shots, "S01") == [tid]
