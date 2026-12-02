from story_shorts.props import named_props, prop_dirs, prop_display_name, prop_locked

LOCKED = "A brass pocket compass about 6 cm across with a cracked glass lid and one red needle."


def _prop(root, folder, md):
    d = root / "02_references/props" / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "prop.md").write_text(md, encoding="utf-8")
    return d


def test_prop_dirs_skips_the_template(tmp_path):
    _prop(tmp_path, "_template", "# Prop: <name>\n")
    _prop(tmp_path, "compass", "# Prop: Compass\n")
    assert [d.name for d in prop_dirs(tmp_path)] == ["compass"]
    assert prop_dirs(tmp_path / "nothing") == []


def test_display_name_drops_the_parenthesis_and_a_placeholder(tmp_path):
    a = _prop(tmp_path, "a", "# Prop: Brass compass (example)\n")
    b = _prop(tmp_path, "b", "# Prop: <name>\n")
    assert prop_display_name(a) == "Brass compass"
    assert prop_display_name(b) == ""
    assert prop_display_name(tmp_path / "missing") == ""


def test_prop_locked_is_empty_for_a_placeholder_or_a_missing_file(tmp_path):
    ok = _prop(tmp_path, "ok", f"# Prop: Ok\n\n## Locked description\n> {LOCKED}\n")
    ph = _prop(tmp_path, "ph", "# Prop: Ph\n\n## Locked description\n> <what it is>\n")
    none = tmp_path / "02_references/props/none"
    none.mkdir()
    assert prop_locked(tmp_path, ok) == LOCKED
    assert prop_locked(tmp_path, ph) == "" and prop_locked(tmp_path, none) == ""


def test_named_props_match_whole_words_by_folder_or_display_name(tmp_path):
    _prop(tmp_path, "brass-compass", "# Prop: Brass compass (example)\n")
    _prop(tmp_path, "box", "# Prop: Wooden crate\n")
    _prop(tmp_path, "_template", "# Prop: <name>\n")
    names = lambda t: [d.name for d in named_props(tmp_path, t)]
    assert names("The brass compass glows.") == ["brass-compass"]
    assert names("A wooden crate, and a Brass_Compass.") == ["box", "brass-compass"]
    assert names("A boxer and a compass.") == []


# ---- a prop is matched on the shot's action, not on its camera line (#18) ----

import json
from types import SimpleNamespace

from story_shorts.props import shot_action, shot_props


def _shots(root, **fields):
    shot = {"id": "S01", "mode": "T2V", "dur": "4s", "camera": "Close on a hand", "style": "clay",
            "lighting": "dim", "location": "an attic", "action": "Mira stands still.", "voice": "", "sound": "",
            "text": "", **fields}
    f = root / "05_prompts" / "shots.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"shots": [shot]}), encoding="utf-8")


def _camera_prop(root):
    d = _prop(root, "camera", f"# Prop: Camera\n\n## Locked description\n> {LOCKED}\n")
    (d / "hero.png").write_bytes(b"x")


def _shot_for(root, prompt):
    return SimpleNamespace(id="S01", prompt=prompt)


def test_a_word_in_the_camera_line_does_not_name_a_prop(tmp_path):
    _camera_prop(tmp_path)
    _shots(tmp_path, camera="Slow camera push-in on Mira")
    prompt = "SHOT & CAMERA: Slow camera push-in on Mira\nACTION: Mira stands still."
    assert shot_action(tmp_path, "S01") == "Mira stands still."
    assert shot_props(tmp_path, _shot_for(tmp_path, prompt)) == []


def test_an_action_that_names_the_prop_matches_it(tmp_path):
    _camera_prop(tmp_path)
    _shots(tmp_path, action="Mira lifts the camera.")
    assert [d.name for d in shot_props(tmp_path, _shot_for(tmp_path, "x"))] == ["camera"]


def test_without_a_shot_list_the_whole_prompt_still_matches(tmp_path):
    _camera_prop(tmp_path)
    assert shot_action(tmp_path, "S01") is None
    assert [d.name for d in shot_props(tmp_path, _shot_for(tmp_path, "a camera on a shelf"))] == ["camera"]
    (tmp_path / "05_prompts").mkdir()
    (tmp_path / "05_prompts" / "shots.json").write_text("{bad", encoding="utf-8")
    assert shot_action(tmp_path, "S01") is None
    _shots(tmp_path)
    assert shot_action(tmp_path, "S09") is None
