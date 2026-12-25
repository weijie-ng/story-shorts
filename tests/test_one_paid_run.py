"""One paid run of a shot at a time: the stop after rejected results holds against two commands at once."""
import contextlib
import threading

import pytest

from fakes import FakeVideo
from helpers_group import CutVideo, build_group_film
from story_shorts import check_clip as cc
from story_shorts import check_group, group_take, outcomes, take_gate
from story_shorts.edit import run_edit
from story_shorts.project import ProjectError
from story_shorts.shot import run_shot
from test_shot import build_film, keep

pytestmark = pytest.mark.ffmpeg

PLAN = [(7, "white"), (5, "gray"), (5, "black")]


@pytest.fixture(autouse=True)
def _no_checks(monkeypatch):
    monkeypatch.setattr(cc, "check_clip", lambda *a, **k: [])
    monkeypatch.setattr(check_group, "check_group", lambda *a, **k: None)


@pytest.fixture
def shots(film):
    return build_film(film)


# ---------------------------------------------------------------- one paid run of a shot

@contextlib.contextmanager
def another_run(root, *sids):
    """Another command paying for `sids`: a thread, since a lock is reentrant in the thread that holds it."""
    held, done = threading.Event(), threading.Event()

    def hold():
        with take_gate.paying(root, sids):
            held.set()
            done.wait(30)

    thread = threading.Thread(target=hold)
    thread.start()
    assert held.wait(10)
    try:
        yield
    finally:
        done.set()
        thread.join()


def test_a_second_paid_run_of_a_shot_is_refused_before_anything_is_sent(shots):
    keep(shots, "S01", "T04")
    v = FakeVideo()
    with another_run(shots, "S01"):
        for run in (lambda: run_shot(shots, "S01", video=v),
                    lambda: run_edit(shots, "S01", "T04", instruction="x", video=v)):
            with pytest.raises(ProjectError, match="Nothing was sent"):
                run()
        assert v.calls == []
        run_shot(shots, "S01", dry_run=True, video=v)  # a dry run takes no lock
        assert run_shot(shots, "S02", video=v)  # another shot runs in parallel
    assert run_shot(shots, "S01", video=v)  # and the lock is let go


def test_a_group_holds_every_member(film):
    build_group_film(film)
    with another_run(film, "S02"):
        with pytest.raises(ProjectError, match="S02.*Nothing was sent"):
            group_take.run_group(film, "G01", video=CutVideo(PLAN), check=False)
    with another_run(film, "S03"):
        pass  # the refused group kept nothing


@pytest.mark.parametrize("how", ["count", "retry"])
def test_the_stop_is_checked_again_before_each_further_call(shots, monkeypatch, how):
    calls = []

    def stop_text(book, sid):
        return "S01 has 2 rejected paid results." if calls else None

    monkeypatch.setattr(outcomes, "stop_text", stop_text)

    class Once(FakeVideo):
        def generate(self, *a, **k):
            calls.append(1)
            return super().generate(*a, **k)

        def edit(self, *a, **k):
            calls.append(1)
            return super().edit(*a, **k)

    if how == "count":
        with pytest.raises(ProjectError, match="Nothing more was sent"):
            run_shot(shots, "S01", count=2, video=Once())
    else:
        keep(shots, "S01", "T04")
        monkeypatch.setattr("story_shorts.conformance.can_retry", lambda task: True)
        with pytest.raises(ProjectError, match="Nothing more was sent"):
            run_edit(shots, "S01", "T04", instruction="x", retry_shape=1, video=Once(size=(320, 180)))
    assert len(calls) == 1
