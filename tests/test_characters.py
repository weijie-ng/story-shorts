from PIL import Image

import json

from story_shorts.characters import is_named, model_sheets, named_characters, shot_characters, shot_model_sheets

CHAR_MD = """# Character: Pip (example)

## Locked description
> Pip, a small round robot with a huge head, a tiny body and stub feet, painted bright orange all over.
"""


def make_character(root, folder, files=("character-sheet.png",), md=CHAR_MD):
    d = root / "02_references" / "characters" / folder
    d.mkdir(parents=True, exist_ok=True)
    for name in files:
        Image.new("RGB", (40, 40), (1, 2, 3)).save(d / name)
    if md is not None:
        (d / "character.md").write_text(md, encoding="utf-8")
    return d


def test_named_by_folder_heading_or_locked_description(project):
    d = make_character(project, "pip_robot")
    assert is_named(project, d, "The pip_robot waves.")
    assert is_named(project, d, "Pip waves.")  # the name in the character.md heading
    assert is_named(project, d, "Pip, a small round robot with a huge head, a tiny body and stub feet, painted bright orange all over. Waves.")
    assert not is_named(project, d, "A tripping hazard on the floor.")  # whole words only


def test_template_folder_and_folders_without_images_are_not_characters(project):
    make_character(project, "_template", md=None)
    make_character(project, "pip_robot", files=())
    assert named_characters(project, "_template pip_robot Pip") == []


def test_model_sheet_prefers_the_pose_sheet(project):
    d = make_character(project, "pip_robot", files=("character-sheet.png", "pose-sheet.png"))
    assert model_sheets(project, "Pip runs.") == [d / "pose-sheet.png"]


def test_model_sheet_falls_back_to_the_character_sheet(project):
    d = make_character(project, "pip_robot")
    assert model_sheets(project, "Pip runs.") == [d / "character-sheet.png"]


def test_model_sheets_skip_unnamed_characters_and_respect_the_limit(project):
    for n in ("aa", "bb", "cc", "dd"):
        make_character(project, n, md=None)
    assert [p.parent.name for p in model_sheets(project, "aa bb cc dd")] == ["aa", "bb", "cc"]
    assert [p.parent.name for p in model_sheets(project, "bb")] == ["bb"]


def _spec(*shots, **extra):
    return {"defaults": {"style": "STY"}, "shots": list(shots), **extra}


def _names(paths):
    return [p.name for p in paths]


def test_an_explicit_characters_list_is_used_as_given_in_that_order(project, capsys):
    for n in ("aa", "bb", "cc"):
        make_character(project, n, md=None)
    make_character(project, "empty", files=(), md=None)
    spec = _spec({"id": "S01", "action": "aa walks", "characters": ["cc", "empty", "ghost", "aa"]})
    assert _names(shot_characters(project, spec, "S01")) == ["cc", "aa"]
    out = capsys.readouterr().out
    assert "'empty'" in out and "'ghost'" in out  # skipped with a note, not silently


def test_characters_come_from_the_shots_own_text_in_order_of_first_mention(project):
    for n in ("aa", "bb", "cc"):
        make_character(project, n, md=None)
    spec = _spec({"id": "S01", "camera": "close on cc", "action": "bb joins cc", "state": "aa is gone"})
    assert _names(shot_characters(project, spec, "S01")) == ["cc", "bb", "aa"]


def test_the_style_lock_and_other_shots_do_not_name_anyone(project):
    for n in ("aa", "bb"):
        make_character(project, n, md=None)
    spec = _spec({"id": "S01", "action": "bb waits"}, {"id": "S02", "action": "aa waits"})
    spec["defaults"]["style"] = "aa and bb, in soft paint"  # the pasted style lock names the whole cast
    assert _names(shot_characters(project, spec, "S01")) == ["bb"]
    assert _names(shot_characters(project, spec, "S02")) == ["aa"]


def test_a_variable_that_points_into_a_character_folder_names_it(project):
    for n in ("aa", "bb"):
        make_character(project, n, md=None)
    (project / "02_references").mkdir(exist_ok=True)
    (project / "02_references" / "refs.json").write_text(json.dumps(
        {"variables": {"BB": "@02_references/characters/bb/character.md#Locked description",
                       "LOOK": "@02_references/style/style.md#Locked style"}}), encoding="utf-8")
    spec = _spec({"id": "S01", "action": "{LOOK} {BB} waits"},
                 {"id": "S02", "action": "{AA} waits"}, variables={"AA": "@02_references/characters/aa/character.md#Locked description"})
    assert _names(shot_characters(project, spec, "S01")) == ["bb"]  # the style variable names nobody
    assert _names(shot_characters(project, spec, "S02")) == ["aa"]  # a variable of the file itself


def test_a_shot_with_no_row_falls_back_to_its_expanded_prompt(project):
    make_character(project, "aa", md=None)
    make_character(project, "bb", md=None)
    assert _names(shot_characters(project, _spec(), "S09", "bb stands")) == ["bb"]


def test_the_sheet_follows_the_shot_then_the_pose_sheet_then_the_character_sheet(project, capsys):
    d = make_character(project, "aa", files=("character-sheet.png", "pose-sheet.png", "pose-sheet-bare.png"), md=None)
    make_character(project, "bb", md=None)
    spec = _spec({"id": "S01", "action": "aa and bb", "sheets": {"aa": "pose-sheet-bare.png", "bb": "missing.png"}},
                 {"id": "S02", "action": "aa and bb"})
    s1 = shot_model_sheets(project, spec, "S01")
    assert [(p.parent.name, p.name) for p in s1] == [("aa", "pose-sheet-bare.png"), ("bb", "character-sheet.png")]
    assert "'missing.png'" in capsys.readouterr().out  # a named file that is not there: a note and the fallback
    assert shot_model_sheets(project, spec, "S02")[0] == d / "pose-sheet.png"


def test_a_sheet_name_cannot_point_out_of_the_character_folder(project):
    d = make_character(project, "aa", md=None)
    (project / "outside.png").write_bytes(b"x")
    spec = _spec({"id": "S01", "action": "aa", "sheets": {"aa": "../../../outside.png"}})
    assert shot_model_sheets(project, spec, "S01") == [d / "character-sheet.png"]


def test_the_cap_never_drops_a_sheet_silently(project, capsys):
    for n in ("c1", "c2", "c3", "c4", "c5", "c6"):
        make_character(project, n, md=None)
    spec = _spec({"id": "S01", "action": "c6 c5 c4 c3 c2 c1"})
    sheets = shot_model_sheets(project, spec, "S01", limit=4)
    assert [p.parent.name for p in sheets] == ["c6", "c5", "c4", "c3"]  # in mention order, not alphabetical
    assert "left out: c2, c1" in capsys.readouterr().out


def test_a_mood_key_is_not_text_about_the_shot(project):
    make_character(project, "attic", md=None)
    spec = _spec({"id": "S01", "action": "Rain falls.", "mood": "attic"})
    assert shot_characters(project, spec, "S01") == []  # a key named like a character does not name her
