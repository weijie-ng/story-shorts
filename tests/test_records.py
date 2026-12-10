import json

import pytest

from story_shorts import records


def test_write_json_is_atomic_utf8_with_a_newline(tmp_path):
    p = tmp_path / "a" / "r.json"
    records.write_json(p, {"x": "é"})
    assert p.read_text(encoding="utf-8") == '{\n  "x": "é"\n}\n'
    assert not list(p.parent.glob("*.part"))


def test_write_json_tries_again_then_raises(tmp_path, monkeypatch):
    p = tmp_path / "r.json"
    calls = []
    real = records.os.replace

    def flaky(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("locked")
        return real(a, b)

    monkeypatch.setattr(records.os, "replace", flaky)
    monkeypatch.setattr(records.time, "sleep", lambda s: None)
    records.write_json(p, [1])
    assert json.loads(p.read_text()) == [1] and len(calls) == 3
    monkeypatch.setattr(records.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("locked")))
    with pytest.raises(OSError):
        records.write_json(p, [2], tries=2)


def test_update_json_applies_the_change_to_the_file_as_it_is_now(tmp_path):
    p = tmp_path / "r.json"
    p.write_text('{"N01": 1}')
    p.write_text('{"N01": 1, "N02": 2}')  # another run finished meanwhile
    out = records.update_json(p, lambda d: d.update(N03=3), default={}, kind=dict)
    assert out == {"N01": 1, "N02": 2, "N03": 3} and json.loads(p.read_text()) == out


def test_update_json_starts_from_the_default_when_missing_or_wrong_kind(tmp_path):
    p = tmp_path / "r.json"
    assert records.update_json(p, lambda d: d.append(1), default=[], kind=list) == [1]
    p.write_text('{"a": 1}')
    assert records.update_json(p, lambda d: d.append(2), default=[], kind=list) == [2]
    p.write_text("not json")
    assert records.update_json(p, lambda d: {**d, "k": 1}, default={}, kind=dict) == {"k": 1}


def test_a_writer_inside_update_json_takes_no_second_lock(tmp_path):
    p = tmp_path / "r.json"
    other = tmp_path / "o.json"

    def change(d):
        records.write_json(other, {"seen": True})
        d["x"] = 1

    records.update_json(p, change, default={}, kind=dict)
    assert json.loads(p.read_text()) == {"x": 1} and json.loads(other.read_text()) == {"seen": True}


def test_a_failing_change_leaves_the_file_alone_and_frees_the_lock(tmp_path):
    p = tmp_path / "r.json"
    p.write_text('{"a": 1}')

    def boom(d):
        d["a"] = 2
        raise RuntimeError("no")

    with pytest.raises(RuntimeError):
        records.update_json(p, boom, default={}, kind=dict)
    assert json.loads(p.read_text()) == {"a": 1}
    assert records.update_json(p, lambda d: d.update(b=1), default={}, kind=dict) == {"a": 1, "b": 1}
