"""The pilot and animatic gates (gates)."""
import pytest

from helpers import _shot, _shots
from story_shorts import approvals, gates
from story_shorts.approvals import approve
from story_shorts.cli import main
from story_shorts.project import ProjectError


def clip(film, name, content=b"take"):
    p = film / "06_generations" / name
    p.write_bytes(content)
    return p


def takes(film, sid, *rows):
    text = "## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"
    (film / "05_prompts" / f"{sid}.md").write_text(text + "".join(rows), encoding="utf-8")


def test_register_approve_and_stale(film):
    f = clip(film, "a.mp4")
    assert gates.gate_state(film, "animatic") == "missing" and gates.entry(film, "animatic") is None
    record = gates.register(film, "animatic", [f])
    assert list(record["files"]) == ["06_generations/a.mp4"] and record["ts"]
    assert gates.gate_state(film, "animatic") == "unapproved"
    assert gates.approve_gate(film, "animatic") == "approved animatic: 06_generations/a.mp4"
    assert gates.gate_state(film, "animatic") == "approved" and gates.gate_state(film, "pilot") == "missing"
    gates.register(film, "animatic", ["06_generations/a.mp4"])  # the same bytes stay approved
    assert gates.gate_state(film, "animatic") == "approved"
    f.write_bytes(b"new")
    assert gates.gate_state(film, "animatic") == "stale"
    f.write_bytes(b"take")
    gates.register(film, "animatic", [f, clip(film, "b.mp4")])
    assert gates.gate_state(film, "animatic") == "stale"
    (film / "06_generations" / "b.mp4").unlink()
    with pytest.raises(ProjectError, match="b.mp4 is missing"):
        gates.approve_gate(film, "animatic")


def test_refusals(film, tmp_path):
    with pytest.raises(ProjectError, match="not a gate"):
        gates.gate_state(film, "other")
    with pytest.raises(ProjectError, match="story-shorts animatic"):
        approve(film, "animatic")
    with pytest.raises(ProjectError, match="approve pilot --shots"):
        approve(film, "pilot")
    with pytest.raises(ProjectError, match="does not exist"):
        gates.register(film, "pilot", ["06_generations/no.mp4"])
    with pytest.raises(ProjectError, match="at least one file"):
        gates.register(film, "pilot", [])
    outside = tmp_path / "out.mp4"
    outside.write_bytes(b"x")
    with pytest.raises(ProjectError, match="outside the film"):
        gates.register(film, "pilot", [outside])
    with pytest.raises(ProjectError, match="--override applies only"):
        approve(film, "pilot", override="why")
    (film / gates.FILE).write_text("{", encoding="utf-8")
    with pytest.raises(ProjectError, match="not valid JSON"):
        gates.register(film, "animatic", [outside])
    assert (film / gates.FILE).read_text(encoding="utf-8") == "{"


def test_approve_pilot_takes_the_kept_take_else_the_newest(film, monkeypatch, capsys):
    takes(film, "S01", "| T01 | 360p | ✓ | |\n", "| T02 | 360p |  | |\n")
    takes(film, "S04", "| T01 | 360p |  | |\n", "| T02 | 360p |  | |\n")
    for name in ("S01_T01_360p.mp4", "S01_T02_360p.mp4", "S04_T01_360p.mp4", "S04_T02_360p.mp4"):
        clip(film, name, name.encode())
    monkeypatch.chdir(film)
    assert main(["approve", "pilot", "--shots", "S01, S04"]) == 0
    assert "approved pilot: 06_generations/S01_T01_360p.mp4, 06_generations/S04_T02_360p.mp4" in capsys.readouterr().out
    assert gates.gate_state(film, "pilot") == "approved"
    assert main(["approve", "pilot"]) == 0
    with pytest.raises(ProjectError, match="S09 has no take"):
        gates.pilot_files(film, ["S09"])


def test_file_state_judges_each_file(film):
    a, b = clip(film, "a.mp4"), clip(film, "b.mp4")
    gates.register(film, "pilot", [a, b])
    assert approvals.file_state(film, "06_generations/a.mp4").state == "unapproved"
    approve(film, "pilot")
    b.write_bytes(b"other")
    ok, changed = (approvals.file_state(film, f"06_generations/{n}.mp4") for n in "ab")
    assert (ok.kind, ok.state, ok.command) == ("pilot", "ok", "story-shorts approve pilot")
    assert changed.state == "changed" and changed.approved_hash == ok.approved_hash


def test_lines(film):
    assert gates.lines(film) == [] and not gates.gate_needed(film)
    gates.register(film, "animatic", [clip(film, "a.mp4")])
    assert gates.lines(film) == [
        "Animatic gate: unapproved (look at it and, after the user's yes, story-shorts approve animatic)"]
    approve(film, "animatic")
    assert gates.lines(film) == ["Animatic gate: approved"]
    _shots(film, [_shot("S01", route="driver")])
    assert gates.gate_needed(film)
    assert gates.lines(film)[0] == ("Pilot gate: missing (not registered yet: look at the pilot takes and, after the "
                                    "user's yes, story-shorts approve pilot --shots <the pilot's shots>)")
    (film / gates.FILE).write_text("{", encoding="utf-8")
    assert gates.lines(film)[0].startswith("warn  gates: ")


def test_every_hint_that_approves_the_pilot_waits_for_the_users_yes(film):
    waits = "after the user's yes, `story-shorts approve pilot --shots <"
    with pytest.raises(ProjectError, match=waits):
        approve(film, "pilot")
    f = clip(film, "a.mp4")
    gates.register(film, "pilot", [f])
    f.unlink()
    with pytest.raises(ProjectError, match=waits):
        gates.approve_gate(film, "pilot")


def test_status_prints_the_gates(film, monkeypatch, capsys):
    gates.register(film, "animatic", [clip(film, "a.mp4")])
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert "Animatic gate: unapproved" in capsys.readouterr().out
