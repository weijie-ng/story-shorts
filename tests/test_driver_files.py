"""The driver's folder, record, states and approval (driver_files)."""
import json
import sys
import types

import pytest

from story_shorts import approvals, driver_files as df
from story_shorts.approvals import approve
from story_shorts.cli import main
from story_shorts.project import ProjectError


def render(film, content=b"driver-1", sources=(), **data):
    p = df.driver_paths(film, "S04")
    p.dir.mkdir(parents=True, exist_ok=True)
    p.mp4.write_bytes(content)
    return df.record_render(film, "S04", {"fps": 24, "duration_s": 5.0, **data}, sources)


@pytest.fixture(autouse=True)
def _no_motion_checks(monkeypatch):
    """Approval as on a film with no motion checks, whether or not motion_check is installed."""
    monkeypatch.setattr(df, "_gate", lambda *a: None)


def test_paths(film):
    p = df.driver_paths(film, "S04")
    assert p.dir == film / "03_blender" / "shots" / "S04" / "driver"
    assert (p.mp4.name, p.json.name, p.sheet.name) == ("S04_driver.mp4", "driver.json", "S04_driver_sheet.png")
    assert [x.name for x in (p.beauty, p.masks, p.props_rgba, p.preview_top, p.preview_side, p.progress, p.measure)] == [
        "beauty", "masks", "props_rgba", "preview_top.png", "preview_side.png", "progress.json", "measure.json"]
    with pytest.raises(ProjectError, match="not a shot id"):
        df.driver_paths(film, "../x")


def test_record_render_fills_in_the_record(film):
    assert df.load(film, "S04") is None and df.seconds(film, "S04") is None
    with pytest.raises(ProjectError, match="no driver render to record"):
        df.record_render(film, "S04", {})
    data = render(film, sources=["03_blender\\library\\room.blend"], approved_hash="forged")
    assert data == df.load(film, "S04")
    assert (data["schema"], data["shot"], data["sources"]) == (1, "S04", ["03_blender/library/room.blend"])
    assert "approved_hash" not in data and df.seconds(film, "S04") == 5.0


def test_states(film):
    lib = film / "03_blender" / "library.blend"
    lib.write_bytes(b"lib")
    assert df.driver_state(film, "S04") == "missing"
    render(film, sources=["03_blender/library.blend"])
    assert df.driver_state(film, "S04") == "unapproved"
    assert approve(film, "S04:driver") == "approved S04:driver: 03_blender/shots/S04/driver/S04_driver.mp4"
    assert df.driver_state(film, "S04") == "approved"
    lib.write_bytes(b"changed")
    assert df.driver_state(film, "S04") == "review"
    approve(film, "S04:driver")
    assert df.driver_state(film, "S04") == "approved"
    render(film, b"driver-2")
    assert df.driver_state(film, "S04") == "stale"
    render(film, b"driver-1", sources=["03_blender/library.blend"])  # the approved bytes again
    assert df.driver_state(film, "S04") == "approved"


def test_approve_needs_a_render_that_matches_its_record(film):
    with pytest.raises(ProjectError, match="run story-shorts driver S04"):
        approve(film, "S04:driver")
    render(film)
    df.driver_paths(film, "S04").mp4.write_bytes(b"other")
    with pytest.raises(ProjectError, match="changed after the driver render"):
        approve(film, "S04:driver")


def test_face_free_holds_only_for_the_confirmed_file(film):
    render(film)
    assert not df.is_face_free(film, "S04")
    approve(film, "S04:driver")
    assert not df.is_face_free(film, "S04")
    assert df.approve_driver(film, "S04", face_free=True).endswith("(face-free)")
    assert df.is_face_free(film, "S04")
    assert df.load(film, "S04")["face_free"]["by"] == "user"
    assert "face-free confirmation is dropped" in approve(film, "S04:driver")  # the user can take the word back
    assert not df.is_face_free(film, "S04") and "face_free" not in df.load(film, "S04")
    assert "dropped" not in approve(film, "S04:driver")  # nothing left to drop
    approve(film, "S04:driver", face_free=True)
    render(film, b"driver-2")
    assert not df.is_face_free(film, "S04")


def test_face_free_and_shots_apply_to_their_own_kind(film):
    with pytest.raises(ProjectError, match="--face-free applies only to <shot>:driver"):
        approve(film, "S04:clay", face_free=True)
    with pytest.raises(ProjectError, match="--shots applies only to approve pilot"):
        approve(film, "S04:driver", shots=["S04"])


def test_approve_cli(film, monkeypatch, capsys):
    render(film)
    monkeypatch.chdir(film)
    assert main(["approve", "S04:driver", "--face-free"]) == 0
    assert "approved S04:driver" in capsys.readouterr().out and df.is_face_free(film, "S04")


def test_file_state_of_a_driver(film):
    rel = "03_blender/shots/S04/driver/S04_driver.mp4"
    assert approvals.file_state(film, rel) is None
    render(film)
    assert approvals.file_state(film, rel).state == "unapproved"
    approve(film, "S04:driver")
    fs = approvals.file_state(film, rel)
    assert (fs.kind, fs.id, fs.state) == ("driver", "S04:driver", "ok")
    df.driver_paths(film, "S04").mp4.write_bytes(b"other")
    fs = approvals.file_state(film, rel)
    assert (fs.state, fs.command) == ("rerender", "story-shorts driver S04")


def _fake_gate(monkeypatch, **result):
    """The motion checks' verdict, through the real lazy import."""
    monkeypatch.undo()
    seen = []
    base = {"refuse": False, "message": "", "warnings": [], "overridden": []}
    module = types.ModuleType("story_shorts.motion_check")
    module.gate = lambda root, sid, override: (seen.append((sid, override))
                                               or types.SimpleNamespace(**{**base, **result}))
    monkeypatch.setitem(sys.modules, "story_shorts.motion_check", module)
    return seen


def test_must_fix_motion_flags_refuse_and_an_override_is_recorded(film, monkeypatch, capsys):
    render(film)
    _fake_gate(monkeypatch, refuse=True, message="S04: must-fix")
    with pytest.raises(ProjectError, match="S04: must-fix"):
        approve(film, "S04:driver")
    seen = _fake_gate(monkeypatch, overridden=["off_lens:a"], warnings=["S04: should-fix"])
    approve(film, "S04:driver", override=" the user's words ")
    assert seen == [("S04", "the user's words")] and "warn  S04: should-fix" in capsys.readouterr().out
    assert df.load(film, "S04")["check_override"] == {"reason": "the user's words", "flags": ["off_lens:a"]}


def test_an_absent_motion_check_module_is_no_gate(film, monkeypatch):
    monkeypatch.undo()
    import importlib

    def absent(name):
        raise ModuleNotFoundError(name=name)

    monkeypatch.setattr(importlib, "import_module", absent)
    assert df._gate(film, "S04", None) is None

    def broken(name):
        raise ModuleNotFoundError(name="numpy")

    monkeypatch.setattr(importlib, "import_module", broken)
    with pytest.raises(ModuleNotFoundError):
        df._gate(film, "S04", None)


def test_approval_records_the_characters_rules(film):
    d = film / "02_references" / "characters" / "mira"
    d.mkdir(parents=True)
    (d / "character.md").write_text("# Character: Mira\n\n## Moving\nSlow.\n", encoding="utf-8")
    (d / "portrait.png").write_bytes(b"x")
    (film / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [{"id": "S04", "characters": ["mira"]}]}), encoding="utf-8")
    render(film)
    approve(film, "S04:driver")
    assert "02_references/characters/mira/character.md#Moving" in df.load(film, "S04")["inputs"]
    (d / "character.md").write_text("# Character: Mira\n\n## Moving\nFast.\n", encoding="utf-8")
    assert df.driver_state(film, "S04") == "review"


def test_sources_given_as_absolute_paths_are_kept_as_paths_in_the_film(film):
    data = render(film, sources=[film / "03_blender" / "library.blend"])
    assert data["sources"] == ["03_blender/library.blend"]
