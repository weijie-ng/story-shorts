"""The requests Google keeps: deleted once their video is safe, and `delete-requests` for older ones."""
import contextlib
import urllib.error

import pytest

from conftest import spend_lines
from fakes import FakeVideo
from helpers import make_clip
from helpers_group import CutVideo, build_group_film
from story_shorts import check_clip as cc
from story_shorts import check_group, group_take, spend, stored_requests
from story_shorts.backends.omni_api import OmniAPI
from story_shorts.cli import main
from story_shorts.edit import run_edit
from story_shorts.project import ProjectError, load_config
from story_shorts.shot import recover_take, run_shot
from story_shorts.shotfile import takes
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


class Stored(FakeVideo):
    """A FakeVideo whose provider stores requests: `deleted` holds what was asked to be deleted, with the number of
    spend lines and of take rows there were at that moment."""

    def __init__(self, root=None, answer="deleted", **kw):
        super().__init__(**kw)
        self.root, self.answer, self.deleted, self.seen = root, answer, [], []

    def delete_request(self, interaction_id):
        self.deleted.append(interaction_id)
        if self.root:
            self.seen.append((len(spend_lines(self.root)), len(takes(self.root, "S01"))))
        return self.answer


class Billed(Stored):
    """A call that was billed and gave no video (the download failed, say)."""

    def generate(self, *a, **k):
        self.billed, self.last_id = 0.3, "int-9"
        return None

    def edit(self, *a, **k):
        self.billed, self.last_id = 0.3, "int-9"
        return None


def privacy(root, line):
    """Put `line` in place of the [privacy] setting of the film."""
    f = root / "story-shorts.toml"
    text = f.read_text(encoding="utf-8")
    if "keep_requests = false" not in text:  # a film rewritten by a helper has no table yet
        text += "\n[privacy]\nkeep_requests = false\n"
    f.write_text(text.replace("keep_requests = false", line), encoding="utf-8")


def keep_requests(root):
    privacy(root, "keep_requests = true")


# ---------------------------------------------------------------- the stored request

def test_a_take_on_disk_has_its_request_deleted_after_the_spend_line_and_the_row(shots):
    v = Stored(shots)
    run_shot(shots, "S01", video=v)
    assert v.deleted == ["fake-1"] and v.seen == [(1, 1)]
    assert stored_requests.was_deleted(shots, "fake-1")


def test_the_setting_keeps_the_request(shots):
    keep_requests(shots)
    v = Stored()
    run_shot(shots, "S01", video=v)
    assert v.deleted == []


@pytest.mark.parametrize("text, message", [("keep_requests = 1", "keep_requests"), ("keep = true", "unknown key")])
def test_a_bad_privacy_setting_is_refused(film, text, message):
    privacy(film, text)
    with pytest.raises(ProjectError, match=message):
        load_config(film)


def test_a_call_that_gave_no_video_keeps_its_request(shots):
    v = Billed()
    assert run_shot(shots, "S01", video=v) == []
    assert v.deleted == []


def test_a_failed_delete_says_nothing_and_is_not_remembered(shots, capsys):
    v = Stored(answer="HTTP 500")
    assert run_shot(shots, "S01", video=v) == ["T01"]
    assert "500" not in capsys.readouterr().out and not stored_requests.was_deleted(shots, "fake-1")


def test_a_wrong_shape_video_is_on_disk_so_its_request_goes(shots):
    v = Stored(size=(320, 180))
    run_shot(shots, "S01", video=v)
    assert v.deleted == ["fake-1"]


def test_an_edit_deletes_its_request(shots):
    keep(shots, "S01", "T04")
    v = Stored()
    v.last_id = "edit-1"
    run_edit(shots, "S01", "T04", instruction="Add rain.", video=v)
    assert v.deleted == ["edit-1"]


def test_a_group_call_deletes_its_request(film):
    build_group_film(film)

    class Group(CutVideo):
        def delete_request(self, iid):
            self.deleted = iid
            return "deleted"

    v = Group(PLAN)
    group_take.run_group(film, "G01", video=v, check=False)
    assert v.deleted == "fake-1"


def test_recover_deletes_after_the_take_is_logged_and_says_so_the_next_time(shots):
    v = Stored(shots)
    recover_take(shots, "S01", "int-9", res="360p", video=v)
    assert v.deleted == ["int-9"] and v.seen == [(0, 1)]
    with pytest.raises(ProjectError, match="only copy"):
        recover_take(shots, "S01", "int-9", res="360p", video=v)
    assert len(takes(shots, "S01")) == 1


def test_delete_request_sends_delete_and_never_raises(monkeypatch):
    sent = []

    def urlopen(req, timeout=None):
        sent.append((req.get_method(), req.full_url, timeout))
        if len(sent) == 1:
            return contextlib.nullcontext()
        raise (urllib.error.HTTPError(req.full_url, 404 if len(sent) == 2 else 500, "no", {}, None) if len(sent) < 4
               else OSError("down"))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    api = OmniAPI("k", "m", {})
    assert [api.delete_request("v1_a/b") for _ in range(4)] == ["deleted", "gone", "HTTP 500", "down"]
    assert sent[0][:2] == ("DELETE", "https://generativelanguage.googleapis.com/v1beta/interactions/v1_a%2Fb")
    assert sent[0][2] <= 30


# ---------------------------------------------------------------- delete-requests

def _row(root, sid, take, notes, clip=True):
    f = root / "05_prompts" / f"{sid}.md"
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + f"\n| {take} | 360p |  | {notes} |\n", encoding="utf-8")
    if clip:
        make_clip(root / "06_generations" / f"{sid}_{take}_360p.mp4", seconds=1.0)


def _old_film(root):
    """Records of a film made before requests were deleted."""
    omni = "api US$0.138, gemini-omni-1.2-flash, 6s, generate, frames or references"
    _row(root, "S01", "T01", f"{omni}, id v1-kept")
    _row(root, "S01", "T02", f"{omni}, id v1-no-file", clip=False)
    _row(root, "S01", "T03", "api US$0.300, alibaba/happywan, 6s, frame_images, first frame, id or-job")
    _row(root, "S01", "T04", "recovered from who-knows")
    _row(root, "S01", "T05", "edit of T01: Put a card saying, id 7 on it, api US$0.138, edit task, uploaded clip, id v1-edit")
    spend.record(root, "shot", "S02_T01_360p", 0.3, "billed, no video; interaction v1-lost, generate, frames or references",
                 extra={"no_video": True, "recoverable": True})


def test_delete_requests_deletes_only_what_is_safely_on_disk(shots, monkeypatch, capsys):
    _old_film(shots)
    v = Stored()
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: v)
    assert stored_requests.run_delete(shots, dry_run=True) == 0
    out = capsys.readouterr().out
    assert v.deleted == [] and "v1-kept" in out and "dry run" in out and "only copy" in out
    assert stored_requests.run_delete(shots) == 0
    out = capsys.readouterr().out
    assert sorted(v.deleted) == ["v1-edit", "v1-kept"]
    assert "story-shorts shot S02 --recover v1-lost --res 360p" in out and "v1-no-file" in out
    assert "who-knows" in out and "OpenRouter" in out and "only copy" in out
    v.deleted.clear()
    stored_requests.run_delete(shots)
    assert v.deleted == [] and "2 deleted earlier" in capsys.readouterr().out


def test_delete_requests_takes_not_found_as_gone_and_reports_a_failure(shots, monkeypatch, capsys):
    _old_film(shots)
    v = Stored(answer="gone")
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: v)
    assert stored_requests.run_delete(shots) == 0 and "already gone" in capsys.readouterr().out
    assert not stored_requests.was_deleted(shots, "v1-kept")  # not deleted by us: --recover may try it
    v.deleted.clear()
    stored_requests.run_delete(shots)
    assert v.deleted == []
    (shots / ".story-shorts" / "deleted_requests.jsonl").unlink()
    v.answer = "HTTP 403"
    assert stored_requests.run_delete(shots) == 1 and "HTTP 403" in capsys.readouterr().out


def test_delete_requests_takes_a_group_run_only_with_its_group_video(film, monkeypatch, capsys):
    build_group_film(film)
    keep_requests(film)
    v = CutVideo(PLAN)
    group_take.run_group(film, "G01", video=v, check=False)
    stored = Stored()
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: stored)
    # a HappyWan film's ids are OpenRouter's
    assert stored_requests.run_delete(film) == 0 and stored.deleted == []
    assert "OpenRouter" in capsys.readouterr().out


def test_delete_requests_is_a_command(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["delete-requests", "--dry-run"]) == 0
    assert "no stored request" in capsys.readouterr().out
