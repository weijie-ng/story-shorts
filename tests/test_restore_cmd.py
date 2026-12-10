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
