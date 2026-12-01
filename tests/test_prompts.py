import json

from story_shorts.cli import main
from story_shorts.prompts import build_prompts

TAKES = "## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"


def _shots(root, shots, **extra):
    spec = {
        "defaults": {"style": "STY", "voice": "No dialogue.", "text": "none"},
        "shots": shots,
        **extra,
    }
    (root / "04_prompts").mkdir(exist_ok=True)
    path = root / "04_prompts" / "shots.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def _shot(sid, **kw):
    """A Frames-route row; _clay_shot is a row on the default (Blender) route."""
    base = {"id": sid, "dur": "5s", "route": "frames", "mode": "ING", "camera": "Slow push in.", "lighting": "Soft.",
            "location": "A {PLACE}.", "action": "Hero walks.", "sound": "Wind."}
    return {**base, **kw}


def _clay_shot(sid, **kw):
    return {k: v for k, v in _shot(sid, **kw).items() if k not in ("route", "mode") or k in kw}


def _refs(root):
    (root / "02_references").mkdir(exist_ok=True)
    (root / "02_references" / "refs.json").write_text(
        json.dumps({"variables": {"PLACE": "mossy glade"}}), encoding="utf-8")


def test_header_and_prompt(project):
    _refs(project)
    (project / "02_references" / "a.png").write_bytes(b"x")
    _shots(project, [_shot("S01", attach=["a"], state="Night.", notes="watch hands")])
    out = build_prompts(project)
    assert [p.name for p in out] == ["S01.md"]
    text = (project / "04_prompts" / "S01.md").read_text(encoding="utf-8")
    assert text.startswith("# S01 · 5s · Ingredients→Video\n\n**Attach:** `02_references/a.png`\n"
                           "**Continuity:** Night.\n**Check:** watch hands\n\n## Prompt (")
    assert "```\nSHOT & CAMERA: Slow push in.\nSTYLE: STY\n" in text
    assert "LOCATION: A mossy glade.\n" in text
    assert text.endswith("ON-SCREEN TEXT: none\n```\n\n" + TAKES)


def test_chained_frames_line(project):
    _refs(project)
    (project / "03_frames").mkdir()
    (project / "03_frames" / "S03_end.png").write_bytes(b"x")
    _shots(project, [_shot("S02"), _shot("S03", chain=True, frames=["-", "S03_end"])])
    build_prompts(project)
    text = (project / "04_prompts" / "S03.md").read_text(encoding="utf-8")
    assert text.startswith(
        "# S03 · 5s · Frames→Video (chained)\n\n"
        "**Frames:** start = the last frame of the kept S02 take (chained) · end `03_frames/S03_end.png`\n")


def test_chain_previous_uses_file_order_not_id_sort(project):
    _refs(project)
    _shots(project, [_shot("S10"), _shot("S10a"), _shot("S09", chain=True)])
    build_prompts(project, only="S09")
    text = (project / "04_prompts" / "S09.md").read_text(encoding="utf-8")
    assert "kept S10a take" in text


def test_frames_start_and_end(project):
    _refs(project)
    for n in ("A", "B"):
        (project / "03_frames").mkdir(exist_ok=True)
        (project / "03_frames" / f"{n}.png").write_bytes(b"x")
    _shots(project, [_shot("S01", mode="F2V", frames=["A", "B"])])
    build_prompts(project)
    text = (project / "04_prompts" / "S01.md").read_text(encoding="utf-8")
    assert "# S01 · 5s · Frames→Video\n\n**Frames:** start `03_frames/A.png` · end `03_frames/B.png`\n" in text


def test_preserves_takes_block(project):
    _refs(project)
    _shots(project, [_shot("S01")])
    build_prompts(project)
    path = project / "04_prompts" / "S01.md"
    kept = TAKES + "| T01 | 360p | ✓ | good |\n"
    path.write_text(path.read_text(encoding="utf-8").replace(TAKES, kept), encoding="utf-8")
    build_prompts(project)
    assert path.read_text(encoding="utf-8").endswith(kept)


def test_missing_attachment_warns(project, capsys):
    _refs(project)
    _shots(project, [_shot("S03", mode="F2V", frames=["S03_end"], attach=["nope"])])
    build_prompts(project)
    out = capsys.readouterr().out
    assert "warn  S03: missing 02_references/nope.png" in out
    assert "warn  S03: missing 03_frames/S03_end.png" in out


def test_only(project):
    _refs(project)
    _shots(project, [_shot("S01"), _shot("S02")])
    out = build_prompts(project, only="S02")
    assert [p.name for p in out] == ["S02.md"]
    assert not (project / "04_prompts" / "S01.md").exists()


def test_missing_variable_source_warns_and_continues(project, capsys):
    _shots(project, [_shot("S01", location="A glade.")], variables={"X": "y"})
    build_prompts(project)
    out = capsys.readouterr().out
    assert "warn" in out and "02_references/refs.json" in out
    assert "LOCATION: A glade." in (project / "04_prompts" / "S01.md").read_text(encoding="utf-8")


def test_unknown_variable_writes_no_prompt_and_exits_1(project, monkeypatch, capsys):
    """A prompt that still holds a {VARIABLE} would reach Omni as written: no file is written for any shot."""
    _refs(project)
    _shots(project, [_shot("S01"), _shot("S02", action="{MIRA} walks.")])
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 1
    out = capsys.readouterr().out
    assert "error S02: unknown variable(s) {MIRA} in action" in out and "nothing written" in out
    assert not (project / "04_prompts" / "S01.md").exists() and not (project / "04_prompts" / "S02.md").exists()


def test_cli(project, monkeypatch, capsys):
    _refs(project)
    _shots(project, [_shot("S01")])
    monkeypatch.chdir(project)
    assert main(["prompts", "--only", "S01"]) == 0
    assert "built  04_prompts/S01.md" in capsys.readouterr().out


import pytest  # noqa: E402

from story_shorts.project import ProjectError  # noqa: E402


@pytest.mark.parametrize("bad, field", [
    ({"dur": 6}, '"dur"'),
    ({"dur": "6"}, '"dur"'),
    ({"dur": None}, '"dur"'),
    ({"mode": None}, '"mode"'),
    ({"id": "shot2"}, '"id"'),
    ({"id": None}, '"id"'),
    ({"camera": None}, "'camera'"),
    ({"route": "clay"}, '"route"'),
])
def test_bad_shot_is_rejected_before_any_file_is_written(project, bad, field):
    _refs(project)
    second = {k: v for k, v in _shot("S02").items() if bad.get(k, 0) is not None}
    second.update({k: v for k, v in bad.items() if v is not None})
    _shots(project, [_shot("S01"), second])
    with pytest.raises(ProjectError, match=f"shots.json.*{field}"):
        build_prompts(project)
    assert not (project / "04_prompts" / "S01.md").exists()


def test_chained_shot_needs_no_mode(project):
    _refs(project)
    chained = {k: v for k, v in _shot("S02", chain=True).items() if k != "mode"}
    _shots(project, [_shot("S01"), chained])
    assert [p.name for p in build_prompts(project)] == ["S01.md", "S02.md"]


def test_shots_file_shape_is_checked(project):
    _refs(project)
    (project / "04_prompts").mkdir(exist_ok=True)
    for bad in ('{"shots": {"S01": {}}}', "[]", '{"shots": ["S01"]}'):
        (project / "04_prompts" / "shots.json").write_text(bad, encoding="utf-8")
        with pytest.raises(ProjectError, match="shots.json"):
            build_prompts(project)


# --- the route -----------------------------------------------------------------------------------

def test_blender_route_header(project, capsys):
    """No "route" means Blender: no mode needed, a Clay→Video header and the clay that Omni restyles."""
    _refs(project)
    (project / "02_references" / "a.png").write_bytes(b"x")
    _shots(project, [_clay_shot("S04", attach=["a"], state="Night.")])
    build_prompts(project)
    text = (project / "04_prompts" / "S04.md").read_text(encoding="utf-8")
    assert text.startswith("# S04 · 5s · Clay→Video\n\n**Clay:** `03_blender/shots/S04/clay/S04_clay.mp4`\n"
                           "**Attach:** `02_references/a.png`\n**Continuity:** Night.\n\n## Prompt (")
    assert "```\nSHOT & CAMERA: Slow push in.\nSTYLE: STY\n" in text and text.endswith(TAKES)
    assert "warn  S04: missing 03_blender/shots/S04/clay/S04_clay.mp4" in capsys.readouterr().out


def test_blender_route_ignores_mode(project):
    _refs(project)
    _shots(project, [_clay_shot("S04", mode="ING"), _shot("S05", route="blender")])
    build_prompts(project)
    for sid in ("S04", "S05"):
        assert (project / "04_prompts" / f"{sid}.md").read_text(encoding="utf-8").startswith(f"# {sid} · 5s · Clay→Video\n")


def test_route_must_be_blender_or_frames(project):
    _refs(project)
    _shots(project, [_shot("S01", route="clay")])
    with pytest.raises(ProjectError, match=r'shots.json: S01 has "route" \'clay\'; expected "blender" or "frames"'):
        build_prompts(project)


@pytest.mark.parametrize("extra", [{"frames": ["A"]}, {"chain": True}])
def test_blender_shot_takes_no_frames_or_chain(project, extra):
    """The clay is what a Blender shot sends; start frames on one would be silently ignored, so they are refused."""
    _refs(project)
    _shots(project, [_shot("S01"), _clay_shot("S02", **extra)])
    with pytest.raises(ProjectError, match=r'S02 is a Blender shot.*"route": "frames"'):
        build_prompts(project)
    assert not (project / "04_prompts" / "S01.md").exists()


def test_route_in_defaults(project):
    """An older shot list moves to the Frames route with one line in "defaults"."""
    _refs(project)
    defaults = {"style": "STY", "voice": "No dialogue.", "text": "none", "route": "frames"}
    _shots(project, [_clay_shot("S01", mode="F2V")], defaults=defaults)
    build_prompts(project)
    assert (project / "04_prompts" / "S01.md").read_text(encoding="utf-8").startswith("# S01 · 5s · Frames→Video\n")


def test_characters_and_sheets_are_valid_shot_keys(project):
    """check-clip reads these two keys; the prompts command must accept them and leave them out of the prompt."""
    _refs(project)
    _shots(project, [_shot("S01", characters=["hero"], sheets={"hero": "pose-sheet-bare.png"})])
    assert [p.name for p in build_prompts(project)] == ["S01.md"]
    text = (project / "04_prompts" / "S01.md").read_text(encoding="utf-8")
    assert "pose-sheet-bare" not in text and "characters" not in text.split("## Prompt")[0]
