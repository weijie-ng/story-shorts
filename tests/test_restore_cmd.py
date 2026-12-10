import pytest

from story_shorts.cli import main
from story_shorts.project import ProjectError
from story_shorts.restore_cmd import restore_file


def test_restore_a_frame(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    frame = film / "04_frames" / "a.png"
    old = film / "04_frames" / "_old"
    old.mkdir()
    (old / "a-20260101-120000.png").write_bytes(b"before")
    frame.write_bytes(b"now")
    assert main(["restore", "04_frames/a.png"]) == 0
    assert frame.read_bytes() == b"before"
    assert "put back a-20260101-120000.png" in capsys.readouterr().out
    assert [p.read_bytes() for p in old.iterdir()] == [b"now"]


def test_restore_without_an_earlier_version_is_refused(film, monkeypatch):
    monkeypatch.chdir(film)
    (film / "04_frames" / "a.png").write_bytes(b"now")
    with pytest.raises(ProjectError, match="no earlier version"):
        restore_file(film, "04_frames/a.png")


def test_restore_sends_a_narration_take_to_narrate(film, monkeypatch):
    monkeypatch.chdir(film)
    with pytest.raises(ProjectError, match="story-shorts narrate --restore N01"):
        restore_file(film, "07_edit/vo/N01.wav")


def test_restore_refuses_an_old_file_and_a_path_outside_the_film(film, tmp_path_factory):
    with pytest.raises(ProjectError, match="earlier version"):
        restore_file(film, str(film / "04_frames" / "_old" / "a-20260101-120000.png"))
    with pytest.raises(ProjectError, match="not inside"):
        restore_file(film, str(tmp_path_factory.mktemp("x") / "a.png"))


def test_restore_refuses_a_paid_video_kept_as_paid_for(film):
    for folder in ("_raw", "_groups"):
        with pytest.raises(ProjectError, match="paid video kept as paid for.*story-shorts status"):
            restore_file(film, str(film / "06_generations" / folder / "S01_T01_720p.mp4"))


# ---- what the approval of a restored file says

import hashlib
import json

from story_shorts import approvals


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _approved_frame(film, approved: bytes, now: bytes, *, status="approved", inputs=None, older=(), extra_rel=None):
    """04_frames/a.png holds `now`; frames.json approved the bytes `approved`; `older` are earlier versions."""
    (film / "04_frames" / "a.png").write_bytes(now)
    job = {"id": "S01_start", "out": "04_frames/a.png", "prompt": "x"}
    if status:
        job.update(status=status, approved_hash=_sha(approved))
    if inputs is not None:
        job["inputs"] = inputs
    (film / approvals.FRAMES).write_text(json.dumps({"jobs": [job]}), encoding="utf-8")
    old = film / "04_frames" / "_old"
    old.mkdir(exist_ok=True)
    for stamp, data in older:
        (old / f"a-{stamp}.png").write_bytes(data)


def test_restore_to_the_approved_version_says_approved_again(film, monkeypatch):
    monkeypatch.chdir(film)
    _approved_frame(film, b"good", b"bad", older=[("20260101-120000", b"good")])
    out = restore_file(film, "04_frames/a.png")
    assert "S01_start is approved again" in out
    assert approvals.frame_states(film) == ([], [])


def test_restore_to_another_version_says_changed_and_names_the_approved_one(film, monkeypatch):
    monkeypatch.chdir(film)
    _approved_frame(film, b"good", b"bad", older=[("20260101-120000", b"good"), ("20260102-120000", b"other")])
    out = restore_file(film, "04_frames/a.png")
    assert "reads as changed" in out and "story-shorts approve S01_start" in out
    assert "restore 04_frames/a.png --take 20260101-120000" in out


def test_restore_says_nothing_of_a_stamp_when_no_kept_version_is_the_approved_one(film, monkeypatch):
    monkeypatch.chdir(film)
    _approved_frame(film, b"good", b"bad", older=[("20260101-120000", b"other")])
    out = restore_file(film, "04_frames/a.png")
    assert "reads as changed" in out and "--take" not in out


def test_restore_of_an_approved_frame_with_changed_inputs_says_review(film, monkeypatch):
    monkeypatch.chdir(film)
    (film / "ref.png").write_bytes(b"ref v2")
    _approved_frame(film, b"good", b"bad", inputs={"ref.png": "0" * 64}, older=[("20260101-120000", b"good")])
    out = restore_file(film, "04_frames/a.png")
    assert "approved version, but its inputs changed" in out and "ref.png" in out
    assert "story-shorts approve S01_start" in out


def test_restore_of_a_frame_with_no_approval_says_so(film, monkeypatch):
    monkeypatch.chdir(film)
    _approved_frame(film, b"", b"bad", status=None, older=[("20260101-120000", b"good")])
    assert "has no approval yet" in restore_file(film, "04_frames/a.png")


def test_restore_of_a_file_no_approval_covers_adds_nothing(film, monkeypatch):
    monkeypatch.chdir(film)
    _approved_frame(film, b"good", b"bad")
    (film / "04_frames" / "b.png").write_bytes(b"now")
    (film / "04_frames" / "_old" / "b-20260101-120000.png").write_bytes(b"before")
    assert "\n" not in restore_file(film, "04_frames/b.png")


@pytest.mark.parametrize("text", ["{not json", None])
def test_restore_survives_unreadable_or_missing_frame_records(film, monkeypatch, text):
    monkeypatch.chdir(film)
    _approved_frame(film, b"good", b"bad", older=[("20260101-120000", b"good")])
    if text is None:
        (film / approvals.FRAMES).unlink()
    else:
        (film / approvals.FRAMES).write_text(text, encoding="utf-8")
    assert "put back" in restore_file(film, "04_frames/a.png")


def _clay_film(film, sid, mp4: bytes, record: dict):
    clay = film / "03_blender" / "shots" / sid / "clay"
    clay.mkdir(parents=True)
    (clay / f"{sid}_clay.mp4").write_bytes(mp4)
    (clay / "clay.json").write_text(json.dumps(record), encoding="utf-8")
    old = clay / "_old"
    old.mkdir()
    return clay, old


def test_restore_of_a_clay_to_the_approved_render_says_approved_again(film, monkeypatch):
    monkeypatch.chdir(film)
    clay, old = _clay_film(film, "S04", b"now", {"sha256": _sha(b"rendered"), "approved_hash": _sha(b"rendered")})
    (old / "S04_clay-20260101-120000.mp4").write_bytes(b"rendered")
    # the restore puts back the rendered version: record matches, approved
    assert "S04:clay is approved again" in restore_file(film, "03_blender/shots/S04/clay/S04_clay.mp4")


def test_restore_of_a_clay_that_is_not_the_recorded_render_says_render_again(film, monkeypatch):
    monkeypatch.chdir(film)
    clay, old = _clay_film(film, "S04", b"now", {"sha256": _sha(b"rendered"), "approved_hash": _sha(b"rendered")})
    (old / "S04_clay-20260101-120000.mp4").write_bytes(b"other")
    out = restore_file(film, "03_blender/shots/S04/clay/S04_clay.mp4")
    assert "story-shorts clay S04" in out and "cannot be approved as it is" in out
