"""A video that is cut short still opens, so a request is deleted only once the whole file has been read."""
import shutil
import subprocess

import pytest

from fakes import FakeVideo
from helpers import make_clip
from story_shorts import check_clip as cc
from story_shorts import media, stored_requests
from story_shorts.edit import run_edit
from story_shorts.project import ProjectError
from story_shorts.shot import recover_take, run_shot
from story_shorts.shotfile import takes
from test_shot import build_film, keep
from test_stored_requests import Stored

pytestmark = pytest.mark.ffmpeg


@pytest.fixture(autouse=True)
def _no_checks(monkeypatch):
    monkeypatch.setattr(cc, "check_clip", lambda *a, **k: [])


@pytest.fixture
def shots(film):
    return build_film(film)


def _faststart(path):
    """`path` with its index at the front, as a download has it."""
    out = path.with_name("fast_" + path.name)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-c", "copy", "-movflags", "+faststart", str(out)],
                   check=True)
    out.replace(path)
    return path


def _cut(path, share):
    data = path.read_bytes()
    path.write_bytes(data[: int(len(data) * share)])
    return path


class Cut(Stored):
    """A call whose video comes back cut to half, its index still readable."""

    def _clip(self, out, asked=True):
        super()._clip(out, asked)
        _cut(_faststart(out), 0.5)


def _records(root):
    return sorted(p.name for p in (root / "06_generations" / "_edits").glob("*.json"))


@pytest.mark.parametrize("audio", [True, False])
def test_whole_videos_have_no_fault(tmp_path, audio):
    clip = make_clip(tmp_path / "a.mp4", seconds=2.0, audio=audio)
    assert media.video_fault(clip) == ""
    assert media.video_fault(_faststart(clip)) == ""


@pytest.mark.parametrize("front", [True, False], ids=["index-first", "index-last"])
@pytest.mark.parametrize("audio", [True, False])
@pytest.mark.parametrize("share", [0.9, 0.5, 0.2])
def test_a_cut_video_has_a_fault(tmp_path, front, audio, share):
    clip = make_clip(tmp_path / "a.mp4", seconds=4.0, audio=audio)
    assert media.video_fault(_cut(_faststart(clip) if front else clip, share))


def test_a_video_cut_between_two_packets_has_a_fault(tmp_path):
    clip = _faststart(make_clip(tmp_path / "a.mp4", seconds=2.0, audio=False))
    last = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=pos", "-of", "csv=p=0", str(clip)],
                          capture_output=True, text=True, check=True).stdout.split()[-1]
    clip.write_bytes(clip.read_bytes()[: int(last.strip(","))])
    assert media.video_fault(clip)


def test_a_cut_take_keeps_its_request_and_says_how_to_fetch_it(shots, monkeypatch, capsys):
    v = Cut(seconds=4.0)
    assert run_shot(shots, "S01", video=v, check=False) == ["T01"]
    out = capsys.readouterr().out
    assert v.deleted == [] and "incomplete" in out
    assert "story-shorts shot S01 --recover fake-1 --res 360p" in out
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: v)
    stored_requests.run_delete(shots)
    assert v.deleted == [] and "story-shorts shot S01 --recover fake-1 --res 360p" in capsys.readouterr().out
    recover_take(shots, "S01", "fake-1", res="360p", video=Stored(answer="HTTP 500"), check=False)
    stored_requests.run_delete(shots)  # the good copy is enough, whatever became of the first
    assert v.deleted == ["fake-1"]


def test_a_request_whose_first_video_was_unreadable_goes_once_it_is_fetched_whole(shots, monkeypatch):
    class Bad(Stored):
        def _clip(self, out, asked=True):
            out.write_bytes(b"not a video")
            self.last_file = out

    v = Bad()
    assert run_shot(shots, "S01", video=v, check=False) == [] and v.deleted == []
    recover_take(shots, "S01", "fake-1", res="360p", video=Stored(answer="HTTP 500"), check=False)
    later = Stored()
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: later)
    stored_requests.run_delete(shots)
    assert later.deleted == ["fake-1"]


def test_a_recovery_nothing_could_check_keeps_the_request(shots, monkeypatch, capsys):
    real = shutil.which
    monkeypatch.setattr(shutil, "which",
                        lambda name, *a, **k: None if name in ("ffmpeg", "ffprobe") else real(name, *a, **k))

    class Garbage(Stored):
        def recover(self, interaction_id, out):
            out.write_bytes(b"half a download")
            self.last_file = out
            return True

    v = Garbage()
    recover_take(shots, "S01", "int-9", res="360p", video=v, check=False)
    assert v.deleted == [] and "was not checked" in capsys.readouterr().out


def test_a_trimmed_take_of_a_cut_original_does_not_stand_for_it(shots, monkeypatch, capsys):
    keep(shots, "S01", "T04")
    v = Stored(answer="HTTP 500", seconds=4.0)
    v.last_id = "edit-1"
    tid = run_edit(shots, "S01", "T04", instruction="Add rain.", video=v)
    raw = shots / "06_generations" / "_raw" / f"S01_{tid}_360p.mp4"
    raw.parent.mkdir(exist_ok=True)
    _cut(_faststart(make_clip(raw, seconds=4.0)), 0.5)
    later = Stored()
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: later)
    stored_requests.run_delete(shots)
    assert later.deleted == []


# ---------------------------------------------------------------- the records of edits

class Edits(Stored):
    """An edit that says its id as soon as it is sent, a new one each time."""
    sent = 0

    def edit(self, *a, **k):
        self.sent += 1
        self.last_id = f"int-{self.sent}"
        if self.on_id:
            self.on_id(self.last_id)
        return super().edit(*a, **k)


def test_a_wrong_shape_edit_leaves_no_record(shots):
    keep(shots, "S01", "T04")
    with pytest.raises(ProjectError, match="came back"):
        run_edit(shots, "S01", "T04", instruction="Add rain.", video=Edits(size=(320, 180)))
    assert _records(shots) == []
    tid = run_edit(shots, "S01", "T04", instruction="Add rain.", video=Edits(sizes=[(320, 180)]), retry_shape=1)
    assert _records(shots) == [f"S01_{tid}.json"]


def test_an_edit_that_raises_before_any_id_leaves_no_record(shots):
    keep(shots, "S01", "T04")

    class Boom(FakeVideo):
        def edit(self, *a, **k):
            raise RuntimeError("upload failed")

    with pytest.raises(RuntimeError):
        run_edit(shots, "S01", "T04", instruction="Add rain.", video=Boom())
    assert _records(shots) == []


def test_a_cut_edit_keeps_its_record_so_it_can_be_fetched_as_the_edit(shots):
    keep(shots, "S01", "T04")

    class CutEdit(Edits, Cut):
        pass

    v = CutEdit(seconds=4.0)
    run_edit(shots, "S01", "T04", instruction="Add rain.", video=v)
    assert v.deleted == [] and len(_records(shots)) == 2  # the take's and the call's
    again = recover_take(shots, "S01", "int-1", res="360p", video=Stored(), check=False)
    assert takes(shots, "S01")[-1].notes.startswith("recovered from int-1, edit of T04")
    assert [n for n in _records(shots) if n.startswith("id_")] == [] and again
