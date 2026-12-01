import hashlib
import json

import pytest
from PIL import Image

from story_shorts.approvals import FRAMES, approve, is_approved
from story_shorts.cli import main
from story_shorts.project import ProjectError


def _frames(film, *, with_image=True):
    out = film / "03_frames" / "S01_start.png"
    if with_image:
        Image.new("RGB", (90, 160), (5, 6, 7)).save(out)
    (film / FRAMES).write_text(json.dumps({"note": "café", "jobs": [
        {"id": "S01_start", "out": "03_frames/S01_start.png", "prompt": "the porch"},
        {"id": "S02_start", "out": "03_frames/S02_start.png", "prompt": "the gate"}]}), encoding="utf-8")
    return out


def test_approve_frame(film):
    img = _frames(film)
    assert "S01_start" in approve(film, "S01_start")
    raw = (film / FRAMES).read_bytes()
    data = json.loads(raw)
    job = data["jobs"][0]
    assert job["status"] == "approved"
    assert job["approved_hash"] == hashlib.sha256(img.read_bytes()).hexdigest()
    assert "status" not in data["jobs"][1] and data["note"] == "café"
    assert b"\r\n" not in raw and "café".encode("utf-8") in raw
    assert is_approved(job, film)
    Image.new("RGB", (90, 160), (9, 9, 9)).save(img)
    assert not is_approved(job, film)  # the image changed after approval


def test_approve_frame_needs_the_image(film):
    _frames(film, with_image=False)
    with pytest.raises(ProjectError, match="03_frames/S01_start.png"):
        approve(film, "S01_start")


def test_approve_unknown_id_raises(film):
    _frames(film)
    with pytest.raises(ProjectError, match="S01_start, S02_start"):
        approve(film, "P9")


def test_approve_clay_needs_a_render(film):
    with pytest.raises(ProjectError, match="S04 has no clay yet; run story-shorts clay S04"):
        approve(film, "S04:clay")


def test_approve_cli(film, monkeypatch, capsys):
    _frames(film)
    monkeypatch.chdir(film)
    assert main(["approve", "S01_start"]) == 0
    assert "approved S01_start" in capsys.readouterr().out
    assert main(["approve", "P7"]) == 2


# --- frame_problems / frame_states: are the frames a shot sends the ones the user approved? ---

def _three_frames(film):
    """S01_start approved, S02_start made but never approved, S03_start approved and then replaced."""
    for name, shade in (("S01_start", 5), ("S02_start", 6), ("S03_start", 7)):
        Image.new("RGB", (90, 160), (shade, 6, 7)).save(film / "03_frames" / f"{name}.png")
    (film / FRAMES).write_text(json.dumps({"jobs": [
        {"id": n, "out": f"03_frames/{n}.png", "prompt": "p"} for n in ("S01_start", "S02_start", "S03_start")]}),
        encoding="utf-8")
    approve(film, "S01_start")
    approve(film, "S03_start")
    Image.new("RGB", (90, 160), (200, 200, 200)).save(film / "03_frames" / "S03_start.png")


def test_frame_problems_names_unapproved_and_changed_frames(film):
    from story_shorts.approvals import frame_problems

    _three_frames(film)
    paths = [film / "03_frames" / f"{n}.png" for n in ("S01_start", "S02_start", "S03_start")]
    assert frame_problems(film, paths) == [
        ("S02_start", "03_frames/S02_start.png", "not approved"),
        ("S03_start", "03_frames/S03_start.png", "changed after it was approved")]


def test_frame_problems_does_not_judge_an_image_no_job_lists(film):
    from story_shorts.approvals import frame_problems

    _three_frames(film)
    Image.new("RGB", (90, 160)).save(film / "03_frames" / "hand_made.png")
    assert frame_problems(film, [film / "03_frames" / "hand_made.png"]) == []


def test_frame_problems_without_a_frames_file_is_empty(film):
    from story_shorts.approvals import frame_problems

    assert frame_problems(film, [film / "03_frames" / "x.png"]) == []


def test_frame_states_lists_what_status_reports(film):
    from story_shorts.approvals import frame_states

    _three_frames(film)
    assert frame_states(film) == (["S02_start"], ["S03_start"])  # unapproved, changed after approval


def test_frame_states_ignores_a_job_with_no_image_yet(film):
    from story_shorts.approvals import frame_states

    (film / FRAMES).write_text(json.dumps({"jobs": [{"id": "a", "out": "03_frames/a.png", "prompt": "p"}]}),
                               encoding="utf-8")
    assert frame_states(film) == ([], [])
