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

    def __init__(self, root=None, answer="deleted", held=None, **kw):
        super().__init__(**kw)
        self.root, self.answer, self.deleted, self.seen = root, answer, [], []
        self.held, self.asked = held, []  # `held`: the ids Google has for this key (None: all of them)

    def find_request(self, interaction_id):
        self.asked.append(interaction_id)
        return "found" if self.held is None or interaction_id in self.held else "gone"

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


class _Answer:
    """A 200 whose body must not be read: it holds the whole video."""
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *a):
        raise AssertionError("the body was read")


def test_the_stored_request_is_asked_for_and_deleted_as_google_answers(monkeypatch):
    """DELETE answers 200 whether or not the request was there, so only GET says (200 or 404); a malformed id gets 400."""
    held, sent = {"v1_a%2Fb"}, []

    def urlopen(req, timeout=None):
        method, iid = req.get_method(), req.full_url.rsplit("/", 1)[1]
        sent.append((method, req.full_url, timeout))
        if iid == "down":
            raise OSError("down")
        if iid == "bad" or (method == "GET" and iid not in held):
            raise urllib.error.HTTPError(req.full_url, 400 if iid == "bad" else 404, "no", {}, None)
        if method == "DELETE":
            held.discard(iid)
        return _Answer()

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    api = OmniAPI("k", "m", {})
    assert [api.find_request("v1_a/b"), api.delete_request("v1_a/b"), api.find_request("v1_a/b")] == [
        "found", "deleted", "gone"]
    assert api.delete_request("v1_a/b") == "deleted"  # already gone, and still a 200
    assert [api.find_request("bad"), api.delete_request("bad"), api.find_request("down")] == [
        "HTTP 400", "HTTP 400", "down"]
    assert sent[1][:2] == ("DELETE", "https://generativelanguage.googleapis.com/v1beta/interactions/v1_a%2Fb")
    assert all(t <= 30 for _, _, t in sent)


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
    assert v.deleted == v.asked == [] and "would delete  v1-kept" in out and "dry run" in out and "only copy" in out
    assert "would ask Google about  who-knows" in out
    assert stored_requests.run_delete(shots) == 0
    out = capsys.readouterr().out
    assert sorted(v.deleted) == sorted(v.asked) == ["v1-edit", "v1-kept", "who-knows"]  # never an OpenRouter id
    assert "story-shorts shot S02 --recover v1-lost --res 360p" in out and "v1-no-file" in out
    assert "OpenRouter" in out and "only copy" in out
    v.deleted.clear()
    stored_requests.run_delete(shots)
    assert v.deleted == [] and "3 deleted earlier" in capsys.readouterr().out


def test_a_request_google_does_not_have_is_not_recorded_as_deleted(shots, monkeypatch, capsys):
    _old_film(shots)
    v = Stored(held=set())
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: v)
    assert stored_requests.run_delete(shots) == 0
    out = capsys.readouterr().out
    assert "already gone, or another key's  v1-kept" in out and "left  who-knows" in out
    assert v.deleted == [] and "only copy" not in out
    assert not stored_requests.was_deleted(shots, "v1-kept")  # --recover may still try it
    v.held = None  # the right key
    stored_requests.run_delete(shots)
    assert "v1-kept" in v.deleted


@pytest.mark.parametrize("answer", ["find", "delete"])
def test_delete_requests_leaves_what_google_would_not_answer_for(shots, monkeypatch, capsys, answer):
    _old_film(shots)
    v = Stored(answer="HTTP 403" if answer == "delete" else "deleted")
    if answer == "find":
        v.find_request = lambda iid: "HTTP 400"
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: v)
    assert stored_requests.run_delete(shots) == 1
    assert "run the command again" in capsys.readouterr().out and not stored_requests.was_deleted(shots, "v1-kept")


def test_delete_requests_keeps_the_request_of_a_video_that_does_not_open(shots, monkeypatch, capsys):
    _old_film(shots)
    (shots / "06_generations" / "S01_T01_360p.mp4").write_bytes(b"half a download")
    v = Stored()
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: v)
    stored_requests.run_delete(shots)
    assert "v1-kept" not in v.asked and "left  v1-kept" in capsys.readouterr().out


def test_delete_requests_deletes_nothing_without_ffprobe(shots, monkeypatch):
    _old_film(shots)
    monkeypatch.setattr(stored_requests.shutil, "which", lambda name: None)
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: pytest.fail("asked"))
    with pytest.raises(ProjectError, match="nothing was deleted"):
        stored_requests.run_delete(shots)


def test_the_spend_line_keeps_the_id_when_the_row_is_not_there(shots, monkeypatch, capsys):
    """A wrong-shape video has no row, a row can be removed and a delete can fail: the spend log still names them."""
    keep_requests(shots)
    run_shot(shots, "S01", video=Stored(size=(320, 180)))
    run_shot(shots, "S02", video=Stored())
    f = shots / "05_prompts" / "S02.md"
    f.write_text("\n".join(x for x in f.read_text(encoding="utf-8").splitlines() if not x.startswith("| T01")),
                 encoding="utf-8")
    assert [e["request_id"] for e in spend_lines(shots)] == ["fake-1", "fake-1"]
    lines = (shots / ".story-shorts" / "spend.jsonl").read_text(encoding="utf-8")  # two calls, two ids
    (shots / ".story-shorts" / "spend.jsonl").write_text(
        lines.replace('"request_id": "fake-1"', '"request_id": "wrong-shape"', 1), encoding="utf-8")
    v = Stored()
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: v)
    assert stored_requests.run_delete(shots) == 0 and sorted(v.deleted) == ["fake-1", "wrong-shape"]


def test_a_take_number_used_again_does_not_stand_for_the_earlier_call(shots, monkeypatch, capsys):
    for iid in ("v1-first", "v1-second"):
        spend.record(shots, "shot", "S01_T01_360p", 0.1, "api, 6s, generate, frames or references",
                     extra={"request_id": iid})
    make_clip(shots / "06_generations" / "S01_T01_360p.mp4", seconds=1.0)
    v = Stored()
    monkeypatch.setattr(stored_requests, "_api", lambda root, cfg: v)
    stored_requests.run_delete(shots)
    assert v.deleted == ["v1-second"] and "left  v1-first" in capsys.readouterr().out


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
