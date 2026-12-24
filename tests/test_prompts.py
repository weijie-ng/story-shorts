import json

from helpers import _clay_shot, _prop, _refs, _shot, _shots
from story_shorts.cli import main
from story_shorts.frame_sentence import PORTRAIT
from story_shorts.prompts import build_prompts

TAKES = "## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"


def test_header_and_prompt(project):
    _refs(project)
    (project / "02_references" / "a.png").write_bytes(b"x")
    _shots(project, [_shot("S01", attach=["a"], state="Night.", notes="watch hands")])
    out = build_prompts(project)
    assert [p.name for p in out] == ["S01.md"]
    text = (project / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert text.startswith("# S01 · 5s · Ingredients→Video\n\n**Attach:** `02_references/a.png`\n"
                           "**Continuity:** Night.\n**Check:** watch hands\n\n## Prompt (")
    assert "```\nSHOT & CAMERA: Slow push in.\nSTYLE: STY\n" in text
    assert "LOCATION: A mossy glade.\n" in text
    assert text.endswith("ON-SCREEN TEXT: none\n```\n\n" + TAKES)


def test_chained_frames_line(project):
    _refs(project)
    (project / "04_frames").mkdir()
    (project / "04_frames" / "S03_end.png").write_bytes(b"x")
    _shots(project, [_shot("S02"), _shot("S03", chain=True, frames=["-", "S03_end"])])
    build_prompts(project)
    text = (project / "05_prompts" / "S03.md").read_text(encoding="utf-8")
    assert text.startswith(
        "# S03 · 5s · Frames→Video (chained)\n\n"
        "**Frames:** start = the last frame of the kept S02 take (chained) · end `04_frames/S03_end.png`\n")


def test_chain_previous_uses_file_order_not_id_sort(project):
    _refs(project)
    _shots(project, [_shot("S10"), _shot("S10a"), _shot("S09", chain=True)])
    build_prompts(project, only="S09")
    text = (project / "05_prompts" / "S09.md").read_text(encoding="utf-8")
    assert "kept S10a take" in text


def test_frames_start_and_end(project):
    _refs(project)
    for n in ("A", "B"):
        (project / "04_frames").mkdir(exist_ok=True)
        (project / "04_frames" / f"{n}.png").write_bytes(b"x")
    _shots(project, [_shot("S01", mode="F2V", frames=["A", "B"])])
    build_prompts(project)
    text = (project / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert "# S01 · 5s · Frames→Video\n\n**Frames:** start `04_frames/A.png` · end `04_frames/B.png`\n" in text


def test_preserves_takes_block(project):
    _refs(project)
    _shots(project, [_shot("S01")])
    build_prompts(project)
    path = project / "05_prompts" / "S01.md"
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
    assert "warn  S03: missing 04_frames/S03_end.png" in out


def test_only(project):
    _refs(project)
    _shots(project, [_shot("S01"), _shot("S02")])
    out = build_prompts(project, only="S02")
    assert [p.name for p in out] == ["S02.md"]
    assert not (project / "05_prompts" / "S01.md").exists()


def test_missing_variable_source_warns_and_continues(project, capsys):
    _shots(project, [_shot("S01", location="A glade.")], variables={"X": "y"})
    build_prompts(project)
    out = capsys.readouterr().out
    assert "warn" in out and "02_references/refs.json" in out
    assert "LOCATION: A glade." in (project / "05_prompts" / "S01.md").read_text(encoding="utf-8")


def test_unknown_variable_writes_no_prompt_and_exits_1(project, monkeypatch, capsys):
    """A prompt that still holds a {VARIABLE} would reach Omni as written: no file is written for any shot."""
    _refs(project)
    _shots(project, [_shot("S01"), _shot("S02", action="{MIRA} walks.")])
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 1
    out = capsys.readouterr().out
    assert "error S02: unknown variable(s) {MIRA} in action" in out and "nothing written" in out
    assert not (project / "05_prompts" / "S01.md").exists() and not (project / "05_prompts" / "S02.md").exists()


def test_cli(project, monkeypatch, capsys):
    _refs(project)
    _shots(project, [_shot("S01")])
    monkeypatch.chdir(project)
    assert main(["prompts", "--only", "S01"]) == 0
    assert "built  05_prompts/S01.md" in capsys.readouterr().out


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
    assert not (project / "05_prompts" / "S01.md").exists()


def test_chained_shot_needs_no_mode(project):
    _refs(project)
    chained = {k: v for k, v in _shot("S02", chain=True).items() if k != "mode"}
    _shots(project, [_shot("S01"), chained])
    assert [p.name for p in build_prompts(project)] == ["S01.md", "S02.md"]


def test_shots_file_shape_is_checked(project):
    _refs(project)
    (project / "05_prompts").mkdir(exist_ok=True)
    for bad in ('{"shots": {"S01": {}}}', "[]", '{"shots": ["S01"]}'):
        (project / "05_prompts" / "shots.json").write_text(bad, encoding="utf-8")
        with pytest.raises(ProjectError, match="shots.json"):
            build_prompts(project)


# --- the route -----------------------------------------------------------------------------------

def test_blender_route_header(project, capsys):
    """No "route" means Blender: no mode needed, a Clay→Video header and the clay that Omni restyles."""
    _refs(project)
    (project / "02_references" / "a.png").write_bytes(b"x")
    _shots(project, [_clay_shot("S04", attach=["a"], state="Night.")])
    build_prompts(project)
    text = (project / "05_prompts" / "S04.md").read_text(encoding="utf-8")
    assert text.startswith("# S04 · 5s · Clay→Video\n\n**Clay:** `03_blender/shots/S04/clay/S04_clay.mp4`\n"
                           "**Attach:** `02_references/a.png`\n**Continuity:** Night.\n\n## Prompt (")
    assert f"```\nSHOT & CAMERA: Slow push in. {PORTRAIT}\nSTYLE: STY\n" in text and text.endswith(TAKES)
    assert "warn  S04: missing 03_blender/shots/S04/clay/S04_clay.mp4" in capsys.readouterr().out


def test_blender_route_ignores_mode(project):
    _refs(project)
    _shots(project, [_clay_shot("S04", mode="ING"), _shot("S05", route="blender")])
    build_prompts(project)
    for sid in ("S04", "S05"):
        assert (project / "05_prompts" / f"{sid}.md").read_text(encoding="utf-8").startswith(f"# {sid} · 5s · Clay→Video\n")


def test_route_must_be_blender_or_frames(project):
    _refs(project)
    _shots(project, [_shot("S01", route="clay")])
    with pytest.raises(ProjectError, match=r'shots.json: S01 has "route" \'clay\'; expected "blender", "frames" or "driver"'):
        build_prompts(project)


@pytest.mark.parametrize("extra", [{"frames": ["A"]}, {"chain": True}])
def test_blender_shot_takes_no_frames_or_chain(project, extra):
    """The clay is what a Blender shot sends; start frames on one would be silently ignored, so they are refused."""
    _refs(project)
    _shots(project, [_shot("S01"), _clay_shot("S02", **extra)])
    with pytest.raises(ProjectError, match=r'S02 is a Blender shot.*"route": "frames"'):
        build_prompts(project)
    assert not (project / "05_prompts" / "S01.md").exists()


def test_the_blender_refusal_names_the_restyle_models_family(project, monkeypatch):
    import dataclasses

    from story_shorts import model_table

    _refs(project)
    _shots(project, [_clay_shot("S01", chain=True)])
    with pytest.raises(ProjectError, match="S01 is a Blender shot .*: Omni restyles its clay"):
        build_prompts(project)
    zed = dataclasses.replace(model_table.OMNI, family="Zed")
    monkeypatch.setitem(model_table.VIDEO_MODELS, "gemini-omni-1.2-flash", zed)
    with pytest.raises(ProjectError, match="Zed restyles its clay"):
        build_prompts(project)


def test_route_in_defaults(project):
    """An older shot list moves to the Frames route with one line in "defaults"."""
    _refs(project)
    defaults = {"style": "STY", "voice": "No dialogue.", "text": "none", "route": "frames"}
    _shots(project, [_clay_shot("S01", mode="F2V")], defaults=defaults)
    build_prompts(project)
    assert (project / "05_prompts" / "S01.md").read_text(encoding="utf-8").startswith("# S01 · 5s · Frames→Video\n")


def test_characters_and_sheets_are_valid_shot_keys(project):
    """check-clip reads these two keys; the prompts command must accept them and leave them out of the prompt."""
    _refs(project)
    _shots(project, [_shot("S01", characters=["hero"], sheets={"hero": "pose-sheet-bare.png"})])
    assert [p.name for p in build_prompts(project)] == ["S01.md"]
    text = (project / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert "pose-sheet-bare" not in text and "characters" not in text.split("## Prompt")[0]


# --- the shot list is checked against shots.json (#4) ---

LIST = "01_story/shot-list.md"


def _shot_list(root, rows, header="| Shot | Dur | Route | Location | Action |"):
    lines = ["# Shot List", "", "Text before the table.", "", header, "|---|---|---|---|---|"]
    lines += [("| " + " | ".join(r) + " |") for r in rows]
    (root / "01_story").mkdir(exist_ok=True)
    (root / LIST).write_text("\n".join(lines) + "\n\n## Notes\nx\n", encoding="utf-8")


def _two_shots(root):
    _refs(root)
    _shots(root, [_clay_shot("S01", scene="attic", dur="5s"), _shot("S02", scene="hall", dur="6s")])


def _list_warnings(capsys):
    return [l for l in capsys.readouterr().out.splitlines() if l.startswith("warn  shot list")]


def test_a_matching_shot_list_is_silent(project, capsys):
    _two_shots(project)
    _shot_list(project, [["S01", "5", "blender", "Attic", "x"], ["S02", "6 s", "frames", "hall", "y"]])
    build_prompts(project)
    assert _list_warnings(capsys) == []


@pytest.mark.parametrize("write", [
    lambda r: None,  # no shot list at all
    lambda r: (r / LIST).write_text("# Shot List\n\nNo table yet.\n", encoding="utf-8"),
    lambda r: (r / LIST).write_bytes(b"\xff\xfe\x00 not text | at | all"),
])
def test_a_missing_or_unreadable_shot_list_is_no_error(project, capsys, write):
    _two_shots(project)
    (project / "01_story").mkdir(exist_ok=True)
    write(project)
    assert len(build_prompts(project)) == 2
    assert _list_warnings(capsys) == []


def test_the_templates_empty_row_says_nothing_to_compare(project, capsys):
    _refs(project)
    _shots(project, [_clay_shot("S01", dur="5s")])
    _shot_list(project, [["S01", "", "blender", "", ""]])
    build_prompts(project)
    assert _list_warnings(capsys) == []


def test_a_shot_only_in_one_of_the_two_is_named(project, capsys):
    _two_shots(project)
    _shot_list(project, [["S01", "5", "blender", "attic", ""], ["S03", "4", "frames", "", ""]])
    build_prompts(project)
    out = "\n".join(_list_warnings(capsys))
    assert "S03 is in the shot list but not in shots.json" in out
    assert "S02 is in shots.json but not in the shot list" in out


def test_a_different_order_is_named(project, capsys):
    _two_shots(project)
    _shot_list(project, [["S02", "6", "frames", "hall", ""], ["S01", "5", "blender", "attic", ""]])
    build_prompts(project)
    (line,) = _list_warnings(capsys)
    assert "order" in line and "S02, S01" in line and "S01, S02" in line


def test_a_different_length_route_and_location_are_each_named(project, capsys):
    _two_shots(project)
    _shot_list(project, [["S01", "7", "blender", "attic", ""], ["S02", "6", "blender", "cellar", ""]])
    build_prompts(project)
    out = _list_warnings(capsys)
    assert any("S01" in l and "7" in l and "5s" in l and "length" in l for l in out)
    assert any("S02" in l and "route" in l and "frames" in l for l in out)
    assert any("S02" in l and "location" in l and "cellar" in l and "hall" in l for l in out)
    assert len(out) == 3


def test_the_warnings_do_not_stop_the_build(project, capsys):
    _two_shots(project)
    _shot_list(project, [["S09", "1", "frames", "x", ""]])
    assert len(build_prompts(project)) == 2


# --- a character's rule pasted into a shot is flagged (#4) ---

LOCKED = "A tall, thin girl of nine with short red hair, round glasses and a green coat with brass buttons."
MOVING = "Her arms swing no further than the hip and her head stays level with the shoulders at all times."
CANNOT = "She cannot fly and never lifts more than a small bucket with both hands."
PLACEHOLDER = "<e.g. a placeholder line that is long enough to match>"


def _mira(root):
    d = root / "02_references/characters/mira"
    d.mkdir(parents=True)
    (d / "character.md").write_text(
        f"# Character: Mira\n\n## Locked description\n> {LOCKED}\n\n## Moving\n- {MOVING}\n- {PLACEHOLDER}\n\n"
        f"## Cannot\n- {CANNOT}\n\n## Voice\n- x\n", encoding="utf-8")
    (root / "02_references/refs.json").write_text(
        json.dumps({"variables": {"MIRA": "@02_references/characters/mira/character.md#Locked description",
                                  "PLACE": "mossy glade"}}), encoding="utf-8")


def _pasted(capsys):
    return [l for l in capsys.readouterr().out.splitlines() if "pastes" in l]


@pytest.mark.parametrize("text, section", [(LOCKED, "Locked description"), (MOVING, "Moving"), (CANNOT, "Cannot")])
def test_a_long_run_of_a_character_section_in_a_shot_is_flagged(project, capsys, text, section):
    _mira(project)
    _shots(project, [_shot("S01", action=f"Mira walks. {text} Then she stops."), _shot("S02")])
    assert len(build_prompts(project)) == 2  # a warning, never an error
    (line,) = _pasted(capsys)
    assert "S01" in line and "mira" in line.lower() and section in line


def test_the_flag_names_the_variable_to_use(project, capsys):
    _mira(project)
    _shots(project, [_shot("S01", action=f"Mira stands. {LOCKED}")])
    build_prompts(project)
    (line,) = _pasted(capsys)
    assert "{MIRA}" in line


def test_a_shot_that_uses_the_variable_or_a_short_phrase_is_not_flagged(project, capsys):
    _mira(project)
    _shots(project, [_shot("S01", action="{MIRA} walks to the door."),
                     _shot("S02", action="Mira has short red hair and round glasses."),
                     _shot("S03", action="She cannot fly.")])
    build_prompts(project)
    assert _pasted(capsys) == []


def test_a_placeholder_line_in_the_template_is_never_matched(project, capsys):
    _mira(project)
    _shots(project, [_shot("S01", action=PLACEHOLDER)])
    build_prompts(project)
    assert _pasted(capsys) == []


def test_a_rule_pasted_through_defaults_is_said_once_and_names_each_shot(project, capsys):
    _mira(project)
    shots = [{k: v for k, v in _shot(sid).items() if k != "sound"} for sid in ("S01", "S02")]
    path = _shots(project, shots)
    spec = json.loads(path.read_text(encoding="utf-8"))
    spec["defaults"]["sound"] = MOVING
    path.write_text(json.dumps(spec), encoding="utf-8")
    build_prompts(project)
    (line,) = _pasted(capsys)
    assert line.startswith("warn  S01, S02: sound pastes")


def test_no_character_folders_means_no_check(project, capsys):
    _refs(project)
    _shots(project, [_shot("S01", action=LOCKED)])
    build_prompts(project)
    assert _pasted(capsys) == []


# --- an action that names a prop must carry its locked description (#18) ---

COMPASS = "A brass pocket compass about 6 cm across with a cracked glass lid and one red needle."
BOX = "A small wooden box with a brass clasp, holding a brass compass about 6 cm across inside."
UNFILLED = "<what it is, its parts, colours and size, long enough to match>"


def _props_film(root, variables=None):
    _prop(root, "brass-compass", "Brass compass (example)", COMPASS)
    _prop(root, "box", "Wooden box", BOX)
    (root / "02_references/refs.json").write_text(json.dumps({"variables": {
        "PLACE": "mossy glade",
        "BOX": "@02_references/props/box/prop.md#Locked description", **(variables or {})}}), encoding="utf-8")


def _unpasted(capsys):
    return [l for l in capsys.readouterr().out.splitlines() if "Locked description is not in the prompt" in l]


def test_an_action_naming_a_prop_without_its_description_is_warned(project, capsys):
    _props_film(project)
    _shots(project, [_shot("S01", action="The brass compass glows for 1 s.")])
    assert len(build_prompts(project)) == 1  # a warning, never an error
    (line,) = _unpasted(capsys)
    assert line.startswith("warn  S01:") and "brass-compass" in line and "{BRASS_COMPASS}" in line
    assert "02_references/props/brass-compass/prop.md#Locked description" in line


def test_the_prop_warning_never_changes_the_exit_code(project, monkeypatch, capsys):
    _props_film(project)
    _shots(project, [_shot("S01", action="The brass compass glows.")])
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 0
    assert _unpasted(capsys)


def test_a_prop_whose_description_is_pasted_by_variable_is_not_warned(project, capsys):
    _props_film(project, {"BRASS_COMPASS": "@02_references/props/brass-compass/prop.md#Locked description"})
    _shots(project, [_shot("S01", action="The brass compass glows. {BRASS_COMPASS}")])
    build_prompts(project)
    assert _unpasted(capsys) == []


def test_the_warning_names_an_existing_variable(project, capsys):
    _props_film(project, {"COMPASS_LOOK": "@02_references/props/brass-compass/prop.md#Locked description"})
    _shots(project, [_shot("S01", action="The brass compass glows.")])
    build_prompts(project)
    (line,) = _unpasted(capsys)
    assert "{COMPASS_LOOK}" in line and "define" not in line


def test_a_description_pasted_in_another_field_counts(project, capsys):
    _props_film(project, {"BRASS_COMPASS": "@02_references/props/brass-compass/prop.md#Locked description"})
    _shots(project, [_shot("S01", action="The brass compass glows.", location="A shelf. {BRASS_COMPASS}")])
    build_prompts(project)
    assert _unpasted(capsys) == []


def test_an_action_that_does_not_name_the_prop_or_a_placeholder_is_not_warned(project, capsys):
    _props_film(project)
    _prop(project, "lamp", "Lamp", UNFILLED)
    _shots(project, [_shot("S01", action="Hero walks."), _shot("S02", action="The lamp glows.")])
    build_prompts(project)
    assert _unpasted(capsys) == []


def test_a_prop_named_only_inside_another_props_pasted_text_is_warned(project, capsys):
    _props_film(project)
    _shots(project, [_shot("S01", action="{BOX} sits on the table. Its contents glow for 1 s.")])
    build_prompts(project)
    (line,) = _unpasted(capsys)
    assert "S01" in line and "names the brass-compass" in line


def test_the_advised_variable_name_is_one_word_for_a_folder_with_a_space(project, capsys):
    _prop(project, "old trunk", "Old trunk", "A steamer trunk with brass corners and a leather strap.")
    (project / "02_references/refs.json").write_text(json.dumps({"variables": {}}), encoding="utf-8")
    _shots(project, [_shot("S01", action="Mira opens the old trunk.")])
    build_prompts(project)
    (line,) = _unpasted(capsys)
    assert "{OLD_TRUNK}" in line and "{OLD TRUNK}" not in line


# ---------------------------------------------------------------- clay_checks

def _checked(project, clay_checks, **kw):
    from cast import write_character

    _refs(project)
    write_character(project, "mira")
    write_character(project, "chaser")
    _shots(project, [_clay_shot("S01", characters=["mira", "chaser"], clay_checks=clay_checks, **kw)])


SIZES = {"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": 1.3}]}


def test_clay_checks_never_reaches_the_prompt_or_the_paste_scan(project, capsys):
    _checked(project, {**SIZES, "exclude": ["mira_cup*"]})
    assert len(build_prompts(project)) == 1
    text = (project / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert "min_ratio" not in text and "mira_cup" not in text and "sizes" not in text
    assert "clay_checks" not in capsys.readouterr().out


def test_a_string_clay_checks_is_not_text_about_the_shot(project):
    from story_shorts import characters
    from story_shorts.check_clip import _spec

    _checked(project, "the chaser is bigger than mira")
    spec = _spec(project)
    del spec["shots"][0]["characters"]
    assert [d.name for d in characters.shot_characters(project, spec, "S01")] == []  # not read as the shot's text


def test_a_bad_clay_checks_shape_is_an_error_before_any_file_is_written(project):
    import pytest
    from story_shorts.project import ProjectError

    for bad in ({"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": 1}]}, {"colours": 1}, []):
        _checked(project, bad)
        with pytest.raises(ProjectError, match=r"shots.json: S01: clay_checks"):
            build_prompts(project)
        assert not (project / "05_prompts" / "S01.md").exists()


def test_a_clay_checks_character_outside_the_shot_is_warned(project, capsys):
    _checked(project, {"sizes": [{"bigger": "ghost", "than": "mira", "min_ratio": 1.3}]})
    assert len(build_prompts(project)) == 1  # a warning, never an error
    out = capsys.readouterr().out
    assert "warn  S01: clay_checks names ghost, which is not one of the shot's characters" in out


def test_a_contact_mode_naming_a_character_outside_the_shot_warns_and_a_glob_does_not(project, capsys):
    _checked(project, {"glide": ["nobody", "chaser_foot_*"], "float": ["spook"]})
    build_prompts(project)
    out = capsys.readouterr().out
    assert "clay_checks names nobody, which is not one of the shot's characters" in out
    assert "clay_checks names spook," in out and "chaser_foot" not in out


def test_a_frames_route_shot_with_clay_checks_is_warned(project, capsys):
    from cast import write_character

    _refs(project)
    write_character(project, "mira")
    _shots(project, [_shot("S01", clay_checks=SIZES)])
    build_prompts(project)
    assert "warn  S01: clay_checks ignored: frames route" in capsys.readouterr().out


# ---------------------------------------------------------------- stage-5 size feasibility

def _lineup(root, **heights):
    """A refs.json line-up whose items are known by image folder only (no `name`), like a real cast."""
    items = [{"image": f"02_references/{n}/front.png", **({"height_cm": h} if h else {})}
             for n, h in heights.items()]
    (root / "02_references").mkdir(exist_ok=True)
    (root / "02_references" / "refs.json").write_text(
        json.dumps({"variables": {"PLACE": "mossy glade"}, "jobs": [{"id": "lineup", "lineup": {"items": items}}]}), encoding="utf-8")


def _sized(project, ask, nearer=None, **heights):
    from cast import write_character

    _lineup(project, **heights)
    write_character(project, "mira")
    write_character(project, "chaser")
    entry = {"bigger": "chaser", "than": "mira", "min_ratio": ask}
    if nearer is not None:
        entry["nearer"] = nearer
    _shots(project, [_clay_shot("S01", characters=["mira", "chaser"], clay_checks={"sizes": [entry]})])


def test_an_ask_above_the_true_ratio_is_warned_as_impossible(project, capsys):
    _sized(project, 1.7, chaser=90, mira=60)
    assert len(build_prompts(project)) == 1
    out = capsys.readouterr().out
    assert "warn  S01: the plan asks chaser to read at least 1.7 times mira" in out
    assert "(90 cm and 60 cm) give 1.50" in out and "cannot be met at equal distance" in out
    assert "at most 0.88 times mira's distance" in out and '"nearer": true' in out


def test_an_ask_close_to_the_true_ratio_is_warned_as_tight(project, capsys):
    _sized(project, 1.4, chaser=90, mira=60)
    build_prompts(project)
    out = capsys.readouterr().out
    assert "against a true 1.50" in out and "little room for a pose" in out and "%" not in out


def test_a_roomy_ask_is_not_warned(project, capsys):
    _sized(project, 1.1, chaser=90, mira=60)
    build_prompts(project)
    assert "the plan asks" not in capsys.readouterr().out


def test_nearer_true_silences_the_feasibility_warning(project, capsys):
    _sized(project, 1.7, nearer=True, chaser=90, mira=60)
    build_prompts(project)
    out = capsys.readouterr().out
    assert "the plan asks" not in out and "not checked" not in out


def test_a_missing_height_is_said_not_guessed(project, capsys):
    _sized(project, 1.7, chaser=90, mira=None)
    assert len(build_prompts(project)) == 1
    out = capsys.readouterr().out
    assert "warn  S01: not checked: no height_cm for mira in refs.json." in out
    assert "the plan asks" not in out


def test_the_feasibility_warning_never_changes_the_exit_code(project, monkeypatch, capsys):
    _sized(project, 1.7, chaser=90, mira=60)
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 0


def test_a_frames_route_shot_gets_the_ignored_warning_and_no_size_advice(project, capsys):
    from cast import write_character

    _lineup(project, chaser=90, mira=60)
    write_character(project, "mira")
    write_character(project, "chaser")
    entry = {"bigger": "chaser", "than": "mira", "min_ratio": 1.7}
    _shots(project, [_shot("S01", characters=["mira", "chaser"], clay_checks={"sizes": [entry]})])
    build_prompts(project)
    out = capsys.readouterr().out
    assert "clay_checks ignored: frames route" in out and "the plan asks" not in out and "not checked" not in out


# --- the portrait-frame sentence of a 9:16 restyle prompt (#40) -------------------------------------------

def _camera_line(project, sid="S04"):
    text = (project / "05_prompts" / f"{sid}.md").read_text(encoding="utf-8")
    return next(ln for ln in text.splitlines() if ln.startswith("SHOT & CAMERA:")), text


def test_blender_shot_in_a_9x16_film_ends_its_camera_field_with_the_portrait_sentence(project):
    _refs(project)
    _shots(project, [_clay_shot("S04")])
    build_prompts(project)
    camera, text = _camera_line(project)
    assert camera == f"SHOT & CAMERA: Slow push in. {PORTRAIT}"
    body = text.split("```\n")[1]
    assert f"## Prompt ({len(body.split())} words)" in text  # the count holds the sentence


def test_blender_shot_in_a_16x9_film_gets_no_sentence(project):
    (project / "story-shorts.toml").write_text('title = "T"\naspect = "16:9"\n', encoding="utf-8")
    _refs(project)
    _shots(project, [_clay_shot("S04")])
    build_prompts(project)
    camera, _ = _camera_line(project)
    assert camera == "SHOT & CAMERA: Slow push in."


def test_frames_shot_gets_no_sentence(project):
    _refs(project)
    _shots(project, [_shot("S01")])
    build_prompts(project)
    camera, _ = _camera_line(project, "S01")
    assert PORTRAIT not in camera


def test_built_prompt_without_the_sentence_still_passes_camera_move_gap(project):
    from story_shorts import omni_checks

    _refs(project)
    _shots(project, [_clay_shot("S04")])
    build_prompts(project)
    camera, _ = _camera_line(project)
    built = camera.removeprefix("SHOT & CAMERA: ")
    assert PORTRAIT in built
    assert omni_checks.camera_move_gap(built.replace(PORTRAIT, "").strip()) == omni_checks.camera_move_gap("Slow push in.")


def test_rebuilding_does_not_double_the_sentence(project):
    _refs(project)
    _shots(project, [_clay_shot("S04", camera=f"Slow push in. {PORTRAIT}")])
    build_prompts(project)
    build_prompts(project)
    camera, _ = _camera_line(project)
    assert camera.count(PORTRAIT) == 1


def test_build_prompts_works_without_a_config(project):
    (project / "story-shorts.toml").unlink()
    _refs(project)
    _shots(project, [_clay_shot("S04")])
    build_prompts(project)
    camera, _ = _camera_line(project)
    assert camera == "SHOT & CAMERA: Slow push in."


def test_the_word_count_is_reported_twice_and_agrees(project, capsys):
    _refs(project)
    _shots(project, [_shot("S01")])
    (built,) = build_prompts(project)
    text = built.read_text(encoding="utf-8")
    prompt = text.split("```")[1].strip()
    words = len(prompt.split())  # the labels count
    assert f"## Prompt ({words} words)" in text
    assert f"built  05_prompts/S01.md ({words} words)" in capsys.readouterr().out


# --- a shot's colour-script key, "mood" (#78) ---

def test_a_bad_mood_raises_naming_the_shot_and_writes_nothing(project):
    import pytest

    from story_shorts.project import ProjectError

    _refs(project)
    for bad in (7, "Warm Attic", "", None, ["a"]):
        _shots(project, [_shot("S01"), _shot("S02", mood=bad)])
        with pytest.raises(ProjectError, match=r'S02 has "mood" .*colour-script key such as "warm-attic"'):
            build_prompts(project)
        assert not (project / "05_prompts" / "S01.md").exists()


def test_a_shot_with_mood_gets_a_mood_line_and_still_parses(project):
    from story_shorts import shotfile

    _refs(project)
    (project / "04_frames").mkdir()
    (project / "04_frames" / "S02_end.png").write_bytes(b"x")
    _shots(project, [_shot("S01", mood="cold-night"), _shot("S02", chain=True, frames=["-", "S02_end"]),
                     _shot("S03", state="Night.", mood="cold-night")])
    build_prompts(project)
    one = (project / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert "**Mood:** cold-night\n" in one
    two = (project / "05_prompts" / "S02.md").read_text(encoding="utf-8")
    assert "**Mood:**" not in two
    three = (project / "05_prompts" / "S03.md").read_text(encoding="utf-8")
    assert three.index("**Continuity:** Night.") < three.index("**Mood:** cold-night") < three.index("## Prompt")
    parsed = shotfile.parse_shot(project, "S02")
    assert parsed is not None


def test_a_default_mood_is_applied_to_every_shot(project):
    _refs(project)
    _shots(project, [_shot("S01"), _shot("S02")])
    path = project / "05_prompts" / "shots.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    spec["defaults"]["mood"] = "warm-attic"
    path.write_text(json.dumps(spec), encoding="utf-8")
    build_prompts(project)
    for sid in ("S01", "S02"):
        assert "**Mood:** warm-attic\n" in (project / "05_prompts" / f"{sid}.md").read_text(encoding="utf-8")


# --- grouped takes ---

import pytest  # noqa: E402

from story_shorts.project import ProjectError  # noqa: E402

RUNS = "## Runs\n\n| Run | Res | Pieces | Notes |\n|---|---|---|---|\n"


def _hw_film(root, shots, **extra):
    (root / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "alibaba/happywan"\n', encoding="utf-8")
    _refs(root)
    (root / "02_references/characters/mira").mkdir(parents=True, exist_ok=True)
    (root / "02_references/characters/mira/character-sheet.png").write_bytes(b"x")
    _shots(root, shots, **extra)


def _member(sid, **kw):
    base = {"group": "G01", "attach": ["characters/mira/character-sheet"], "action": "Mira walks."}
    return _shot(sid, **{**base, **kw})


def _group_film(root):
    _hw_film(root, [_member("S02"), _member("S03", dur="4s"), _member("S04")],
             groups={"G01": {"map": "Image 1 is Mira: her face and costume only."}})


def test_a_grouped_film_writes_the_group_file_and_the_member_lines(project):
    _group_film(project)
    out = build_prompts(project)
    assert [p.name for p in out] == ["S02.md", "S03.md", "S04.md", "G01.md"]
    g = (project / "05_prompts/G01.md").read_text(encoding="utf-8")
    assert g.startswith("# G01 · 14s · Ingredients→Video (group of 3: S02, S03, S04)\n\n"
                        "**Group:** S02 0-5s · S03 5-9s · S04 9-14s\n"
                        "**Attach:** `02_references/characters/mira/character-sheet.png`\n\n## Prompt (")
    assert "ONE TAKE: 14 s, 3 shots, with hard cuts at 5 s and 9 s" in g and g.endswith(RUNS)
    s3 = (project / "05_prompts/S03.md").read_text(encoding="utf-8")
    assert "**Attach:** `02_references/characters/mira/character-sheet.png`\n**Group:** G01 · shot 2 of 3 · 5-9s\n" in s3


def test_a_frame_group_file_has_frames_and_no_attach(project):
    _hw_film(project, [_member("S02", frames=["S02_start"], mode="F2V"), _member("S03", frames=["-", "S03_end"], chain=True)])
    build_prompts(project)
    g = (project / "05_prompts/G01.md").read_text(encoding="utf-8")
    assert "**Frames:** start `04_frames/S02_start.png` · end `04_frames/S03_end.png`\n" in g
    assert "**Attach:**" not in g and "Frames→Video (group of 2: S02, S03)" in g


def test_a_rebuild_keeps_the_runs(project):
    _group_film(project)
    build_prompts(project)
    path = project / "05_prompts/G01.md"
    kept = RUNS + "| R01 | 480p | S02 T01, S03 T01, S04 T01 | api US$0.70 |\n"
    path.write_text(path.read_text(encoding="utf-8").replace(RUNS, kept), encoding="utf-8")
    build_prompts(project)
    assert path.read_text(encoding="utf-8").endswith(kept)


def test_only_a_member_rebuilds_the_group(project):
    _group_film(project)
    out = build_prompts(project, only="S03")
    assert [p.name for p in out] == ["S03.md", "G01.md"]
    assert [p.name for p in build_prompts(project, only="G01")] == ["G01.md"]


def test_a_model_that_cannot_cut_refuses_a_group_and_writes_nothing(project):
    _group_film(project)
    (project / "story-shorts.toml").write_text('title = "T"\n', encoding="utf-8")
    with pytest.raises(ProjectError, match=r"G01: Omni cannot cut within a take"):
        build_prompts(project)
    assert not list((project / "05_prompts").glob("*.md"))


def test_group_warnings_print_with_the_others(project, capsys):
    _group_film(project)
    shots = json.loads((project / "05_prompts/shots.json").read_text(encoding="utf-8"))
    shots["shots"][1]["solo"] = True
    (project / "05_prompts/shots.json").write_text(json.dumps(shots), encoding="utf-8")
    build_prompts(project)
    assert 'warn  S03: marked "solo" but in group G01' in capsys.readouterr().out


def test_a_bad_group_id_or_solo_is_refused(project):
    _hw_film(project, [_member("S02", group=7)])
    with pytest.raises(ProjectError, match=r'S02 has "group" 7; expected a group id like G01'):
        build_prompts(project)
    _hw_film(project, [_member("S02", solo="yes")])
    with pytest.raises(ProjectError, match=r'S02 has "solo" \'yes\'; expected true or false'):
        build_prompts(project)
    _hw_film(project, [_member("S02")], groups=["G01"])
    with pytest.raises(ProjectError, match=r'"groups" must be an object of objects'):
        build_prompts(project)


def test_an_unknown_variable_in_the_group_map_writes_nothing(project, capsys):
    _hw_film(project, [_member("S02"), _member("S03")], groups={"G01": {"map": "Image 1 is {NOBODY}."}})
    assert build_prompts(project) == []
    out = capsys.readouterr().out
    assert "error G01: unknown variable(s) {NOBODY} in groups.G01.map" in out
    assert not list((project / "05_prompts").glob("*.md"))


def test_shot_list_group_column(project, capsys):
    _group_film(project)
    (project / "01_story").mkdir(exist_ok=True)
    (project / "01_story/shot-list.md").write_text(
        "| Shot | Dur | Group |\n|---|---|---|\n| S02 | 5s | G01 |\n| S03 | 4s | - |\n| S04 | 5s | G02 |\n", encoding="utf-8")
    build_prompts(project)
    out = capsys.readouterr().out
    assert 'warn  shot list: S03 has group none in the shot list but "group" G01 in shots.json' in out
    assert 'warn  shot list: S04 has group G02 in the shot list but "group" G01 in shots.json' in out
    assert "S02 has group" not in out


def test_an_ungrouped_film_is_unchanged_by_the_group_code(project):
    _refs(project)
    _shots(project, [_shot("S01"), _shot("S02", chain=True)])
    build_prompts(project)
    texts = {p.name: p.read_bytes() for p in (project / "05_prompts").glob("S*.md")}
    assert set(texts) == {"S01.md", "S02.md"} and not (project / "05_prompts/G01.md").exists()
    assert all(b"**Group:**" not in t for t in texts.values())


def test_a_contact_mode_naming_one_exact_part_of_a_shot_character_is_not_warned(project, capsys):
    _checked(project, {"glide": ["chaser_foot_L"]})
    build_prompts(project)
    assert "clay_checks names" not in capsys.readouterr().out
