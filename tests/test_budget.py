"""The optional [budget] cap_usd: a reservation is made before every paid call and released when it ends."""
import dataclasses
import json
import threading
import time

import pytest
from fakes import FakeImages, FakeReviewer, FakeTts, FakeVideo
from helpers import make_clip

from conftest import spend_lines
from story_shorts import spend
from story_shorts.project import DEFAULT_PRICES, ProjectError, load_config
from story_shorts.spend import format_estimate, record
from test_shot import film_with_shots  # noqa: F401

RESERVATION_FILE = ".story-shorts/reservations.json"


def capped(project, usd):
    return dataclasses.replace(load_config(project), cap_usd=usd)


def set_cap(root, usd):
    """Put `[budget] cap_usd` in the film's story-shorts.toml."""
    f = root / "story-shorts.toml"
    text = f.read_text(encoding="utf-8")
    if "[budget]" in text:  # a film made by `init` has the table with its example commented out
        text = text.replace("# cap_usd = 25.00", f"cap_usd = {usd}")
    else:
        text += f"\n[budget]\ncap_usd = {usd}\n"
    f.write_text(text, encoding="utf-8")


def reservations(root):
    path = root / RESERVATION_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


class Spy:
    """Wraps a fake backend method: remembers the reservations held at the moment of each paid call."""

    def __init__(self, root, backend, method):
        self.seen = []
        real = getattr(backend, method)

        def wrapped(*a, **k):
            self.seen.append([e["usd"] for e in reservations(root)])
            return real(*a, **k)

        setattr(backend, method, wrapped)


# --- spend.reserve ----------------------------------------------------------------------------------

def test_no_cap_reserves_nothing(project):
    with spend.reserve(project, load_config(project), 5.0, "x"):
        assert not (project / RESERVATION_FILE).exists()
    assert not (project / RESERVATION_FILE).exists() and not (project / ".story-shorts/spend.jsonl").exists()


def test_reserve_holds_then_releases(project):
    cfg = capped(project, 1.0)
    with spend.reserve(project, cfg, 0.4, "a"):
        assert [e["usd"] for e in reservations(project)] == [0.4]
    assert not (project / RESERVATION_FILE).exists()
    assert not (project / ".story-shorts/spend.jsonl").exists()  # the log holds real spend only


def test_reserve_refuses_with_the_numbers(project):
    cfg = capped(project, 1.0)
    record(project, "refs", "a", 0.5)
    with spend.reserve(project, cfg, 0.3, "running"):
        with pytest.raises(ProjectError) as e:
            with spend.reserve(project, cfg, 0.3, "too much"):
                raise AssertionError("must not run")
    msg = str(e.value)
    assert "US$1.00" in msg and "US$0.50 spent" in msg and "US$0.30 reserved" in msg
    assert "estimated at US$0.30" in msg and "[budget] cap_usd" in msg and "story-shorts.toml" in msg
    assert reservations(project) == []  # the refused call held nothing, the finished one released


def test_reserve_releases_after_an_exception_and_a_failed_call(project):
    cfg = capped(project, 1.0)
    with pytest.raises(RuntimeError):
        with spend.reserve(project, cfg, 0.4, "a"):
            raise RuntimeError("backend down")
    assert reservations(project) == []
    with spend.reserve(project, cfg, 0.4, "b"):
        pass  # a failed call that bills nothing just ends the block
    assert reservations(project) == []


def test_two_threads_cannot_both_pass_when_one_fits(project):
    cfg = capped(project, 1.0)
    gate = threading.Barrier(2)
    outcome = []
    refused = threading.Event()

    def work():
        gate.wait()
        try:
            with spend.reserve(project, cfg, 0.7, "t"):
                outcome.append("ran")
                refused.wait(5)  # still holding when the other asks
        except ProjectError:
            outcome.append("refused")
            refused.set()

    threads = [threading.Thread(target=work) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcome) == ["ran", "refused"]


def test_stale_reservation_is_ignored_and_dropped(project):
    cfg = capped(project, 1.0)
    path = project / RESERVATION_FILE
    path.parent.mkdir(exist_ok=True)
    old = time.time() - spend.RESERVATION_TTL_S - 5
    path.write_text(json.dumps([{"id": "dead", "ts": old, "usd": 0.9, "label": "killed"}]), encoding="utf-8")
    with spend.reserve(project, cfg, 0.5, "fresh"):
        assert [e["label"] for e in reservations(project)] == ["fresh"]


def test_unreadable_reservation_file_holds_nothing(project):
    cfg = capped(project, 1.0)
    path = project / RESERVATION_FILE
    path.parent.mkdir(exist_ok=True)
    path.write_text("not json", encoding="utf-8")
    with spend.reserve(project, cfg, 0.5, "a"):
        pass


def test_dry_run_line_about_the_cap(project):
    cfg = capped(project, 1.0)
    record(project, "refs", "a", 0.8)
    assert "fits" in format_estimate([("x", 0.1)], project, cfg).splitlines()[-1]
    last = format_estimate([("x", 0.5)], project, cfg).splitlines()[-1]
    assert "US$1.00" in last and "US$0.80 spent" in last and "would pass the cap" in last
    assert format_estimate([("x", 0.5)], project, load_config(project)) == format_estimate([("x", 0.5)])


# --- image jobs -------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _jobs(root, n=2):
    from test_jobs import img_job, write_jobs

    return write_jobs(root, [img_job(f"j{i}") for i in range(n)])


def test_image_job_without_a_cap_writes_no_reservation_file(project):
    from story_shorts.jobs import run_jobs

    run_jobs(project, _jobs(project), backend=FakeImages())
    assert not (project / RESERVATION_FILE).exists() and len(spend_lines(project)) == 2


def test_image_job_reserves_before_the_call_and_releases(project):
    from story_shorts.jobs import run_jobs

    set_cap(project, 5)
    fake = FakeImages()
    spy = Spy(project, fake, "generate")
    run_jobs(project, _jobs(project), backend=fake)
    assert spy.seen == [[DEFAULT_PRICES["image"]]] * 2  # one reservation per job, at the image price
    assert reservations(project) == [] and len(spend_lines(project)) == 2


def test_image_job_retries_share_one_reservation(project):
    from story_shorts.jobs import run_jobs

    set_cap(project, 5)
    fake = FakeImages(fail_on=["job-j0"])
    spy = Spy(project, fake, "generate")
    run_jobs(project, _jobs(project, 1), backend=fake)
    assert len(spy.seen) == 3 and all(s == [DEFAULT_PRICES["image"]] for s in spy.seen)
    assert reservations(project) == []


def test_image_job_over_the_cap_is_refused_before_the_call(project):
    from story_shorts.jobs import run_jobs

    set_cap(project, 0.15)
    fake = FakeImages()
    with pytest.raises(ProjectError, match=r"budget cap is US\$0.15"):
        run_jobs(project, _jobs(project), backend=fake)
    assert len(fake.calls) == 1 and len(spend_lines(project)) == 1  # the first job was made, the second stopped
    assert reservations(project) == []


def test_image_job_failure_releases(project):
    from story_shorts.jobs import run_jobs

    set_cap(project, 5)
    run_jobs(project, _jobs(project, 1), backend=FakeImages(fail_on=["job-j0"]))
    assert reservations(project) == [] and spend_lines(project) == []


def test_unchanged_edit_releases(project):
    from story_shorts.jobs import run_jobs
    from test_jobs import make_png, write_jobs

    set_cap(project, 5)
    make_png(project, "04_frames/a.png", size=(90, 160))
    jobs = write_jobs(project, [{"id": "e", "out": "04_frames/b.png", "refs": ["04_frames/a.png"],
                                 "prompt": "Edit of the frame: change only the hat"}])
    run_jobs(project, jobs, backend=FakeImages(echo_first=True))
    assert reservations(project) == []


def test_image_dry_run_shows_the_cap(project, capsys):
    from story_shorts.jobs import run_jobs

    set_cap(project, 5)
    run_jobs(project, _jobs(project), dry_run=True)
    assert "Budget cap US$5.00: US$0.00 spent, this run fits" in capsys.readouterr().out


def test_dry_run_without_a_cap_prints_nothing_new(project, capsys):
    from story_shorts.jobs import run_jobs

    run_jobs(project, _jobs(project), dry_run=True)
    assert "Budget" not in capsys.readouterr().out


# --- narration --------------------------------------------------------------------------------------

def _narr(film):
    from test_narrate import LINES

    (film / "01_story" / "narration.json").write_text(json.dumps({"voice": "", "lines": LINES}), encoding="utf-8")
    voice = film / "02_references" / "voice"
    voice.mkdir(parents=True, exist_ok=True)
    (voice / "narrator.md").write_text("# Narrator\n\n## Locked voice\nPaste.\n\n> warm, calm\n", encoding="utf-8")
    return film


def test_narrate_reserves_per_line_and_releases(film):
    from story_shorts.narrate import run_narrate

    _narr(film)
    set_cap(film, 5)
    tts = FakeTts()
    spy = Spy(film, tts, "speak")
    run_narrate(film, tts=tts)
    assert len(spy.seen) == 2 and all(len(s) == 1 and s[0] > 0 for s in spy.seen)
    assert reservations(film) == [] and len(spend_lines(film)) == 2


def test_narrate_stops_at_the_line_that_crosses_the_cap(film):
    from story_shorts.narrate import run_narrate

    _narr(film)
    set_cap(film, 0.001)  # a line is estimated at about US$0.00 x: set the log near the cap instead
    record(film, "narrate", "earlier", 0.0009)
    tts = FakeTts()
    with pytest.raises(ProjectError, match="budget cap"):
        run_narrate(film, tts=tts)
    assert tts.calls == [] and reservations(film) == []


def test_narrate_audition_reserves(film):
    from story_shorts.narrate import run_narrate

    _narr(film)
    set_cap(film, 5)
    tts = FakeTts()
    spy = Spy(film, tts, "speak")
    run_narrate(film, tts=tts, audition=["N01"], voices=["Kore", "Achird"])
    assert len(spy.seen) == 2 and all(len(s) == 1 for s in spy.seen) and reservations(film) == []


def test_narrate_exception_releases(film):
    from story_shorts.narrate import run_narrate

    _narr(film)
    set_cap(film, 5)
    tts = FakeTts()

    def boom(*a, **k):
        raise RuntimeError("tts down")

    tts.speak = boom
    with pytest.raises(ProjectError, match="tts down"):
        run_narrate(film, tts=tts)
    assert reservations(film) == []


# --- shot, edit, the clip and cut checks ------------------------------------------------------------

@pytest.mark.ffmpeg
def test_frames_take_reserves_before_the_call(film_with_shots):
    from story_shorts.shot import run_shot

    film = film_with_shots
    set_cap(film, 5)
    v = FakeVideo()
    spy = Spy(film, v, "generate")
    run_shot(film, "S01", video=v, check=False)
    assert len(spy.seen) == 1 and spy.seen[0] == [pytest.approx(0.023 * 6)]
    assert reservations(film) == [] and len(spend_lines(film)) == 1


@pytest.mark.ffmpeg
def test_frames_take_over_the_cap_is_refused_before_the_call(film_with_shots):
    from story_shorts.shot import run_shot

    film = film_with_shots
    set_cap(film, 0.01)
    v = FakeVideo()
    with pytest.raises(ProjectError, match="budget cap"):
        run_shot(film, "S01", video=v, check=False)
    assert v.calls == [] and spend_lines(film) == []


@pytest.mark.ffmpeg
def test_frames_takes_stop_where_the_cap_would_be_crossed(film_with_shots):
    from story_shorts.shot import run_shot

    film = film_with_shots
    per_take = load_config(film).prices["video_360p_per_s"] * 6
    set_cap(film, per_take * 1.5)
    v = FakeVideo()
    with pytest.raises(ProjectError, match="budget cap"):
        run_shot(film, "S01", count=3, video=v, check=False)
    assert len(v.calls) == 1 and len(spend_lines(film)) == 1  # the first take is kept
    assert reservations(film) == []


@pytest.mark.ffmpeg
def test_frames_failed_call_and_wrong_shape_release(film_with_shots):
    from story_shorts.shot import run_shot

    film = film_with_shots
    set_cap(film, 5)
    run_shot(film, "S01", video=FakeVideo(fail=True), check=False)
    assert reservations(film) == []
    run_shot(film, "S01", video=FakeVideo(size=(320, 180)), check=False)
    assert reservations(film) == [] and len(spend_lines(film)) == 1


@pytest.mark.ffmpeg
def test_frames_gflow_is_outside_the_cap(film_with_shots):
    from story_shorts.shot import run_shot

    film = film_with_shots
    set_cap(film, 0.001)
    v = FakeVideo()
    spy = Spy(film, v, "generate")
    run_shot(film, "S01", backend="gflow", video=v, check=False)
    assert spy.seen == [[]]


@pytest.mark.ffmpeg
def test_clay_restyle_reserves_and_stops(film):
    from test_shot import _blender_film, _fake_clay

    from story_shorts.shot import run_shot

    _blender_film(film, attach=[])
    _fake_clay(film)
    set_cap(film, 5)
    v = FakeVideo(seconds=5.0)
    spy = Spy(film, v, "edit")
    run_shot(film, "S04", video=v, check=False, refs=False)
    assert len(spy.seen) == 1 and len(spy.seen[0]) == 1 and reservations(film) == []


@pytest.mark.ffmpeg
def test_clay_restyle_over_the_cap_is_refused_before_the_call(film):
    from test_shot import _blender_film, _fake_clay

    from story_shorts.shot import run_shot

    _blender_film(film, attach=[])
    _fake_clay(film)
    set_cap(film, 0.01)
    v = FakeVideo(seconds=5.0)
    with pytest.raises(ProjectError, match="budget cap"):
        run_shot(film, "S04", video=v, check=False, refs=False)
    assert v.calls == [] and spend_lines(film) == []


@pytest.mark.ffmpeg
def test_edit_reserves_before_the_call_and_refuses(film):
    from story_shorts.edit import run_edit
    from test_shot import build_film, keep

    build_film(film)
    keep(film, "S01", "T04", notes="trim 1.5s")
    set_cap(film, 5)
    v = FakeVideo()
    spy = Spy(film, v, "edit")
    run_edit(film, "S01", "T04", instruction="Make the sky pink.", video=v)
    assert len(spy.seen) == 1 and len(spy.seen[0]) == 1 and reservations(film) == []
    record(film, "edit", "earlier", 4.99)
    v2 = FakeVideo()
    with pytest.raises(ProjectError, match="budget cap"):
        run_edit(film, "S01", "T04", instruction="Make the sky blue.", video=v2)
    assert v2.calls == []


@pytest.mark.ffmpeg
def test_edit_failed_call_releases(film):
    from story_shorts.edit import run_edit
    from test_shot import build_film, keep

    build_film(film)
    keep(film, "S01", "T04")
    set_cap(film, 5)
    with pytest.raises(ProjectError, match="failed"):
        run_edit(film, "S01", "T04", instruction="x", video=FakeVideo(fail=True))
    assert reservations(film) == []


def _clip_film(film_with_shots):
    from test_check_clip import _take

    _take(film_with_shots, seconds=6.0)
    return film_with_shots


@pytest.mark.ffmpeg
def test_check_clip_review_reserves_and_releases(film_with_shots):
    from story_shorts.check_clip import check_clip

    film = _clip_film(film_with_shots)
    set_cap(film, 5)
    rev = FakeReviewer({"verdict": "pass", "score": 9, "summary": "ok", "issues": []})
    spy = Spy(film, rev, "review")
    check_clip(film, "S01", reviewer=rev)
    assert spy.seen == [[0.01]] and reservations(film) == [] and len(spend_lines(film)) == 1


@pytest.mark.ffmpeg
def test_check_clip_over_the_cap_is_refused_before_the_call(film_with_shots):
    from story_shorts.check_clip import check_clip

    film = _clip_film(film_with_shots)
    set_cap(film, 0.005)
    rev = FakeReviewer({"verdict": "pass", "score": 9, "summary": "ok", "issues": []})
    with pytest.raises(ProjectError, match="budget cap"):
        check_clip(film, "S01", reviewer=rev)
    assert rev.calls == [] and reservations(film) == []


@pytest.mark.ffmpeg
def test_check_clip_failed_review_releases(film_with_shots):
    from story_shorts.check_clip import check_clip

    film = _clip_film(film_with_shots)
    set_cap(film, 5)
    check_clip(film, "S01", reviewer=FakeReviewer(RuntimeError("quota")))
    assert reservations(film) == []


def _confirm_args(film):
    from story_shorts.check_clip import SPARSE_WRONG
    from story_shorts.review import Flag

    clip = make_clip(film / "c.mp4", seconds=3.0)
    return clip, [Flag(SPARSE_WRONG[0], "high", "a cup vanishes", 1.0)]


@pytest.mark.ffmpeg
def test_confirmation_call_is_refused_by_the_cap_and_the_first_review_stands(film):
    from story_shorts.check_clip import confirm_high_issues

    set_cap(film, 0.005)
    cfg = load_config(film)
    rev = FakeReviewer({"results": []})
    clip, parsed = _confirm_args(film)
    out = confirm_high_issues(film, rev, cfg, clip, "S01", "T01", parsed, 3.0)
    assert out is not None and out["status"] == "failed" and not out["billed"]
    assert "budget cap" in out["reason"]
    assert rev.calls == [] and reservations(film) == []


@pytest.mark.ffmpeg
def test_confirmation_call_holds_the_reservation_while_it_runs(film):
    from story_shorts.check_clip import confirm_high_issues

    set_cap(film, 5)
    cfg = load_config(film)
    rev = FakeReviewer({"results": []})
    spy = Spy(film, rev, "review")
    clip, parsed = _confirm_args(film)
    confirm_high_issues(film, rev, cfg, clip, "S01", "T01", parsed, 3.0)
    assert spy.seen == [[0.01]] and reservations(film) == [] and len(spend_lines(film)) == 1


@pytest.mark.ffmpeg
def test_check_cuts_listen_reserves_and_refuses(film):
    from story_shorts.check_cuts import check_cuts
    from test_check_cuts import _build

    out = _build(film)
    set_cap(film, 5)
    rev = FakeReviewer({"overall": "ok", "shots": []})
    spy = Spy(film, rev, "review")
    check_cuts(film, out, listen=True, reviewer=rev)
    assert spy.seen == [[0.01]] and reservations(film) == []
    record(film, "check-cuts", "earlier", 4.995)
    rev2 = FakeReviewer({"overall": "ok", "shots": []})
    with pytest.raises(ProjectError, match="budget cap"):
        check_cuts(film, out, listen=True, reviewer=rev2)
    assert rev2.calls == []


def test_check_dry_runs_show_the_cap(film, capsys):
    from story_shorts.review import print_dry_run

    set_cap(film, 5)
    print_dry_run("check-clip", ["S01_T01"], 1, 0.01, root=film, cfg=load_config(film))
    assert "Budget cap US$5.00" in capsys.readouterr().out


# --- every dry run shows the cap, and shows nothing new without one ------------------------------------

def _dry_narrate(film):
    from story_shorts.narrate import run_narrate

    run_narrate(_narr(film), dry_run=True, tts=FakeTts())


def _dry_shot(film):
    from story_shorts.shot import run_shot

    run_shot(film, "S01", dry_run=True, video=FakeVideo())


def _dry_clay(film):
    from test_shot import _blender_film, _fake_clay

    from story_shorts.shot import run_shot

    _blender_film(film, attach=[])
    _fake_clay(film)
    run_shot(film, "S04", dry_run=True, video=FakeVideo(), refs=False)


def _dry_recover(film):
    from story_shorts.shot import recover_take

    recover_take(film, "S01", "int-7", res="720p", dry_run=True, video=FakeVideo())


def _dry_edit(film):
    from story_shorts.edit import run_edit
    from test_shot import build_film, keep

    build_film(film)
    keep(film, "S01", "T04")
    run_edit(film, "S01", "T04", instruction="Add rain.", dry_run=True, video=FakeVideo())


def _dry_check_clip(film):
    from story_shorts.check_clip import check_clip

    check_clip(_clip_film(film), "S01", dry_run=True)


def _dry_check_cuts(film):
    from story_shorts.check_cuts import check_cuts
    from test_check_cuts import _build

    check_cuts(film, _build(film), listen=True, dry_run=True)


def _dry_music(film):
    from story_shorts.music import run_music

    run_music(film, mood="calm", seconds=60, dry_run=True)


DRY_RUNS = [_dry_music, _dry_narrate, _dry_shot, _dry_clay, _dry_recover, _dry_edit, _dry_check_clip, _dry_check_cuts]


@pytest.mark.ffmpeg
@pytest.mark.parametrize("dry", DRY_RUNS, ids=lambda f: f.__name__[5:])
def test_every_dry_run_shows_the_cap(film_with_shots, capsys, dry):
    set_cap(film_with_shots, 5)
    dry(film_with_shots)
    assert "Budget cap US$5.00" in capsys.readouterr().out


@pytest.mark.ffmpeg
@pytest.mark.parametrize("dry", DRY_RUNS, ids=lambda f: f.__name__[5:])
def test_every_dry_run_without_a_cap_shows_no_cap_line(film_with_shots, capsys, dry):
    dry(film_with_shots)
    assert "Budget cap" not in capsys.readouterr().out


def test_a_reservation_file_that_cannot_be_written_is_a_project_error(project, monkeypatch):
    def deny(*a, **k):
        raise PermissionError("in use")

    monkeypatch.setattr(spend.os, "replace", deny)
    with pytest.raises(ProjectError, match="reservations.json"):
        with spend.reserve(project, capped(project, 5), 1.0):
            pytest.fail("the call must not run")


@pytest.mark.ffmpeg
def test_check_cuts_blind_dry_run_and_cap(film, capsys):
    from helpers import make_clip
    from story_shorts.check_cuts import check_cuts

    clip = make_clip(film / "08_exports" / "v.mp4", seconds=61.0, size=(90, 160))
    set_cap(film, 5)
    check_cuts(film, clip, blind=True, dry_run=True)
    out = capsys.readouterr().out
    assert "Estimate (not a quote)" in out and "Total US$0.02" in out and "Budget cap US$5.00" in out
    assert "1 review call per started minute (61 s = 2)" in out
    assert spend_lines(film) == [] and reservations(film) == []
    rev = FakeReviewer({"retelling": "x", "confusing": [], "ending_understood": "yes"})
    spy = Spy(film, rev, "review")
    check_cuts(film, clip, blind=True, reviewer=rev)
    assert spy.seen == [[0.02]] and reservations(film) == []
    record(film, "check-cuts", "earlier", 4.985)
    rev2 = FakeReviewer({"retelling": "x", "confusing": [], "ending_understood": "yes"})
    with pytest.raises(ProjectError, match="budget cap"):
        check_cuts(film, clip, blind=True, reviewer=rev2)
    assert rev2.calls == []
