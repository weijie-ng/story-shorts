import time

from story_shorts import versions


def test_old_name_has_a_stamp_and_counts_up_when_taken(tmp_path, monkeypatch):
    monkeypatch.setattr(time, "strftime", lambda fmt: "20260101-120000")
    out = tmp_path / "a.wav"
    first = versions.old_name(out)
    assert first == tmp_path / "_old" / "a-20260101-120000.wav"
    first.parent.mkdir()
    first.write_bytes(b"x")
    second = versions.old_name(out)
    assert second == tmp_path / "_old" / "a-20260101-120000-2.wav"
    second.write_bytes(b"x")
    assert versions.old_name(out) == tmp_path / "_old" / "a-20260101-120000-3.wav"


def test_move_aside_moves_the_file_and_makes_the_folder(tmp_path):
    out = tmp_path / "a.wav"
    out.write_bytes(b"take")
    moved = versions.move_aside(out)
    assert not out.exists()
    assert moved.parent == tmp_path / "_old" and moved.read_bytes() == b"take"
