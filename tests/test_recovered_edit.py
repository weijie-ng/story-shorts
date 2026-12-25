"""`shot --recover` of an edit that was billed and gave no video makes the take the edit would have made."""
import pytest

from fakes import FakeVideo
from helpers import make_clip
from story_shorts import check_clip as cc
from story_shorts import edit_compare, media
from story_shorts.edit import run_edit
from story_shorts.project import ProjectError
from story_shorts.shot import recover_take
from story_shorts.shotfile import takes
from test_shot import build_film, keep

pytestmark = pytest.mark.ffmpeg


@pytest.fixture(autouse=True)
def _no_checks(monkeypatch):
    monkeypatch.setattr(cc, "check_clip", lambda *a, **k: [])


@pytest.fixture
def shots(film):
    return build_film(film)


class Billed(FakeVideo):
    """An edit that was billed and gave no video (the download failed, say)."""

    def edit(self, *a, **k):
        self.billed, self.last_id = 0.3, "int-9"
        return None


# ---------------------------------------------------------------- a recovered edit

def test_a_recovered_edit_is_trimmed_and_noted_as_the_edit_would_have_been(shots, monkeypatch):
    keep(shots, "S01", "T04", notes="head 0.5s, trim 1.5s")
    make_clip(shots / "06_generations" / "S01_T04_360p.mp4", seconds=2.875)
    with pytest.raises(ProjectError, match="failed"):
        run_edit(shots, "S01", "T04", instruction="Add rain.", video=Billed())
    v = FakeVideo(seconds=4.0)
    tid = recover_take(shots, "S01", "int-9", res="360p", video=v)
    t = takes(shots, "S01")[-1]
    assert t.take == tid and t.trim == 1.5 and t.head == 0.5
    assert t.notes.startswith("recovered from int-9, edit of T04, trim 1.5s, head 0.5s: Add rain.")
    clip = shots / "06_generations" / f"S01_{tid}_360p.mp4"
    assert media.clip_duration(clip) == pytest.approx(2.875, abs=0.1)
    assert media.clip_duration(shots / "06_generations" / "_raw" / clip.name) == pytest.approx(4.0, abs=0.1)
    edit = edit_compare.load(shots, "S01", tid, clip)
    assert edit and edit.take == "T04" and edit.asked.startswith("Add rain.")
    records = [p.name for p in (shots / "06_generations" / "_edits").glob("*.json")]
    assert records == [f"S01_{tid}.json"]  # the record of the lost call is gone once its take is saved
    assert recover_take(shots, "S01", "int-9", res="360p", video=FakeVideo()) == tid  # and it is not fetched twice


def test_the_edits_record_is_written_as_soon_as_the_id_is_known(shots):
    """A run stopped during the download has printed the id: --recover still finds the edit by it."""
    keep(shots, "S01", "T04")

    class Stopped(FakeVideo):
        def edit(self, *a, **k):
            self.on_id("int-7")
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_edit(shots, "S01", "T04", instruction="Add rain.", video=Stopped())
    recover_take(shots, "S01", "int-7", res="360p", video=FakeVideo())
    assert takes(shots, "S01")[-1].notes.startswith("recovered from int-7, edit of T04")


def test_an_edit_that_gave_its_video_leaves_no_call_record(shots):
    keep(shots, "S01", "T04")

    class Named(FakeVideo):
        def edit(self, *a, **k):
            self.last_id = "int-3"
            self.on_id("int-3")
            return super().edit(*a, **k)

    tid = run_edit(shots, "S01", "T04", instruction="Add rain.", video=Named())
    assert [p.name for p in (shots / "06_generations" / "_edits").glob("*.json")] == [f"S01_{tid}.json"]


def test_recovering_an_edit_at_another_resolution_is_refused(shots):
    keep(shots, "S01", "T04")
    with pytest.raises(ProjectError):
        run_edit(shots, "S01", "T04", instruction="Add rain.", video=Billed())
    with pytest.raises(ProjectError, match="--res 360p"):
        recover_take(shots, "S01", "int-9", res="720p", video=FakeVideo())
