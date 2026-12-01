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
