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


def test_restore_swaps_the_newest_earlier_version_back_and_keeps_the_current(tmp_path, monkeypatch):
    out = tmp_path / "a.png"
    for stamp, data in (("20260101-120000", b"one"), ("20260101-120000-2", b"two"), ("20260102-090000", b"three")):
        (tmp_path / "_old").mkdir(exist_ok=True)
        (tmp_path / "_old" / f"a-{stamp}.png").write_bytes(data)
    (tmp_path / "_old" / "a-b-20260103-000000.png").write_bytes(b"other file")
    out.write_bytes(b"now")
    assert [s for s, _ in versions.earlier(out)] == ["20260101-120000", "20260101-120000-2", "20260102-090000"]
    back, aside = versions.restore(out)
    assert out.read_bytes() == b"three" and aside.read_bytes() == b"now" and back.name == "a-20260102-090000.png"
    back, aside = versions.restore(out, "20260101-120000-2")
    assert out.read_bytes() == b"two" and aside.read_bytes() == b"three"


def test_restore_without_such_a_version_says_what_exists(tmp_path):
    import pytest
    out = tmp_path / "a.png"
    out.write_bytes(b"now")
    with pytest.raises(LookupError, match="no earlier version of a.png"):
        versions.restore(out)
    (tmp_path / "_old").mkdir()
    (tmp_path / "_old" / "a-20260101-120000.png").write_bytes(b"x")
    with pytest.raises(LookupError, match="20260101-120000"):
        versions.restore(out, "nope")


def test_place_puts_the_old_file_aside_and_returns_it_when_the_swap_fails(tmp_path, monkeypatch):
    import pytest
    out, part = tmp_path / "a.wav", tmp_path / "a.part.wav"
    out.write_bytes(b"old")
    part.write_bytes(b"new")
    real = versions.os.replace
    monkeypatch.setattr(versions.os, "replace",
                        lambda a, b: (_ for _ in ()).throw(PermissionError("locked")) if a == part else real(a, b))
    with pytest.raises(PermissionError):
        versions.place(part, out)
    assert out.read_bytes() == b"old" and part.exists()
    monkeypatch.setattr(versions.os, "replace", real)
    aside = versions.place(part, out)
    assert out.read_bytes() == b"new" and aside.read_bytes() == b"old"
