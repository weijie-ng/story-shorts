"""Look and light across shots (story_shorts.look_light): the colour script, light states, the cut comparison and
the common prompt rules."""
import json
import shutil
from pathlib import Path

import pytest

from helpers import _refs, _shot, _shots, make_color_clip
from helpers_look import DUSK, NIGHT, colour_script, image_film as _image_film, location, refs, style_md
from story_shorts import look_light as ll, prompt_checks, prompts
from story_shorts.project import ProjectError

PLUGIN_TEMPLATE = Path(__file__).resolve().parents[1] / "plugins/story-shorts/src/story_shorts/templates/project"
TEMPLATE = PLUGIN_TEMPLATE / "02_references/style/_template/colour-script.md"
WARM = "Warm amber grade, lifted blacks, soft grain."
COLD = "Cold blue grade, deep blacks, fine grain."
ROWS = [("S01", "warm-attic", "start", ""), ("S03", "cold-night", "change", "turn")]
KEYS = {"warm-attic": WARM, "cold-night": COLD}
IDS = ["S01", "S02", "S03", "S04"]


def _spec(root, shots, **extra):
    _shots(root, shots, **extra)
    return ll.read_spec(root)


def _four(root, **kw):
    return _spec(root, [_shot(s, **kw) for s in IDS])


# --- the colour script file ---

def test_load_is_none_with_no_file(project):
    assert ll.load(project) is None


def test_load_reads_rows_and_keys(project):
    colour_script(project, [("S01", "warm-attic", "START", ""), ("S03", "cold-night", "Change", "TURN"),
                            ("S0_", "x", "start", "")], KEYS)
    cs = ll.load(project)
    assert cs.path == "02_references/style/colour-script.md"
    assert cs.rows == (ll.Row("S01", "warm-attic", "start", ""), ll.Row("S03", "cold-night", "change", "turn"))
    assert cs.keys == ("warm-attic", "cold-night")


def test_load_skips_a_row_with_too_few_cells_and_strips_marks(project):
    colour_script(project, [("S01", "`warm-attic`", "**start**", "")], KEYS)
    path = project / ll.COLOUR_SCRIPT
    path.write_text(path.read_text(encoding="utf-8").replace("## Keys", "| S02 |\n\n## Keys"), encoding="utf-8")
    assert ll.load(project).rows == (ll.Row("S01", "warm-attic", "start", ""),)


def test_load_of_the_shipped_template_has_no_rows(project):
    path = project / ll.COLOUR_SCRIPT
    path.parent.mkdir(parents=True)
    shutil.copy(TEMPLATE, path)
    cs = ll.load(project)
    assert cs.rows == () and cs.keys == ()


def test_key_text(project):
    colour_script(project, ROWS, {**KEYS, "empty": "", "todo": "<the grade>"})
    assert ll.key_text(project, "warm-attic") == WARM
    assert ll.key_text(project, "missing") == ll.key_text(project, "empty") == ll.key_text(project, "todo") == ""


def test_key_text_with_no_file_is_empty(project):
    assert ll.key_text(project, "warm-attic") == ""


def test_mood_variable():
    assert ll.mood_variable("cold-night") == "MOOD_COLD_NIGHT"


def test_key_image(project):
    assert ll.key_image(project, "cold-night") is None
    d = project / "02_references/style/colour-script"
    d.mkdir(parents=True)
    (d / "cold-night.png").write_bytes(b"x")
    assert ll.key_image(project, "cold-night") == d / "cold-night.png"


# --- the shot list ---

def test_read_spec_never_raises(project):
    assert ll.read_spec(project) == {"shots": []}
    (project / "05_prompts").mkdir()
    (project / "05_prompts/shots.json").write_text("{not json", encoding="utf-8")
    assert ll.read_spec(project) == {"shots": []}
    (project / "05_prompts/shots.json").write_text('{"shots": 3}', encoding="utf-8")
    assert ll.read_spec(project) == {"shots": []}


def test_merged_and_order(project):
    spec = _spec(project, [_shot("S02", mood="a-b"), _shot("S01")], defaults={"style": "X", "mood": "dd"})
    assert ll.order(spec) == ["S02", "S01"]
    assert ll.merged(spec, "S02")["mood"] == "a-b" and ll.merged(spec, "S01")["mood"] == "dd"
    assert ll.merged(spec, "S09") == {}


def test_planned_row_by_shot_order_not_by_sorting(project):
    spec = _spec(project, [_shot(s) for s in ("S01", "S03", "S02a")])
    cs = ll.ColourScript("p", (ll.Row("S01", "a", "start", ""), ll.Row("S02a", "b", "change", "turn")), ())
    assert ll.planned_row(cs, spec, "S01").key == "a"
    assert ll.planned_row(cs, spec, "S03").key == "a"  # S03 comes before S02a in the file
    assert ll.planned_row(cs, spec, "S02a").key == "b"
    assert ll.planned_row(cs, spec, "S09") is None


def test_planned_row_before_the_first_row_and_unknown_shot_row(project):
    spec = _four(project)
    cs = ll.ColourScript("p", (ll.Row("S02", "a", "start", ""), ll.Row("S77", "z", "change", "turn")), ())
    assert ll.planned_row(cs, spec, "S01") is None
    assert ll.planned_row(cs, spec, "S04").key == "a"


def test_colour_change(project):
    spec = _four(project)
    colour_script(project, [("S01", "warm-attic", "start", ""), ("S03", "cold-night", "change", "turn"),
                            ("S04", "cold-night", "hold", "")], KEYS)
    assert ll.colour_change(project, spec, "S02", "S03").reason == "turn"
    assert ll.colour_change(project, spec, "S01", "S04").from_shot == "S03"  # not neighbours
    assert ll.colour_change(project, spec, "S03", "S04") is None  # the change starts at a itself; S04 only holds
    assert ll.colour_change(project, spec, "S01", "S02") is None
    assert ll.colour_change(project, spec, "S03", "S01").from_shot == "S03"  # a pair given in reverse order
    assert ll.colour_change(project, spec, "S04", "S03") is None
    assert ll.colour_change(project, spec, "S01", "S99") is None


def test_colour_change_with_no_colour_script(project):
    assert ll.colour_change(project, _four(project), "S01", "S04") is None


# --- locations and light states ---

def _folders(root, *names):
    for n in names:
        (root / "02_references/locations" / n).mkdir(parents=True, exist_ok=True)


def test_location_dir_by_name_then_loosely(project):
    _folders(project, "attic", "Old Barn", "red-kitchen")
    base = project / "02_references/locations"
    assert ll.location_dir(project, "attic") == base / "attic"
    assert ll.location_dir(project, "old_barn") == base / "Old Barn"
    assert ll.location_dir(project, "kitchen") == base / "red-kitchen"  # a name inside another
    assert ll.location_dir(project, "the attic floor") == base / "attic"  # a folder name inside the scene
    assert ll.location_dir(project, "nowhere") is None and ll.location_dir(project, None) is None


def test_location_dir_two_fits_none_and_template_never(project):
    _folders(project, "red-kitchen", "blue-kitchen", "_template")
    assert ll.location_dir(project, "kitchen") is None
    assert ll.location_dir(project, "_template") is None
    assert ll.location_dir(project, "template") is None


def test_location_dir_need_filters(project):
    _folders(project, "red-attic", "blue-attic")
    (project / "02_references/locations/blue-attic/establishing.png").write_bytes(b"x")
    assert ll.location_dir(project, "attic") is None  # two fit
    assert ll.location_dir(project, "attic", need="establishing.png").name == "blue-attic"


def test_states_of_skips_placeholders_and_empty_headings():
    md = ("## Lighting states used\ntext\n\n### <State>\n> <where the light comes from>\n\n### Dusk\n> Orange.\n\n"
          "### Empty\n\n### Night\n> Blue light.\n> More.\n\n## Other\n### Nope\n> x\n")
    assert ll.states_of(md) == ["Dusk", "Night"]


def _states_project(root):
    location(root, "attic", {"Dusk": "Orange light from the window.", "Night": "Blue moonlight."})
    refs(root, {"PLACE": "mossy glade", "DUSK": "@02_references/locations/attic/location.md#Dusk",
                "NIGHT": "@02_references/locations/attic/location.md#Night",
                "ELSEWHERE": "@02_references/locations/barn/location.md#Dusk".replace("barn/location.md#Dusk", "x.md#H")})


def test_light_states_from_refs_and_own_variables(project):
    _states_project(project)
    spec = _spec(project, [_shot("S01", lighting="{DUSK} From 3.0 s, {NIGHT}"), _shot("S02", lighting="{ELSEWHERE} Plain."),
                           _shot("S03", lighting="{OWN}"), _shot("S04", lighting="{NIGHT} {DUSK} {NIGHT}")],
                 variables={"OWN": "@02_references/locations/attic/location.md#Dusk"})
    assert ll.light_states(project, spec, "S01") == ["Dusk", "Night"]
    assert ll.light_states(project, spec, "S02") == []
    assert ll.light_states(project, spec, "S03") == ["Dusk"]
    assert ll.light_states(project, spec, "S04") == ["Night", "Dusk", "Night"]


def test_light_states_with_a_resolved_spec(project):
    location(project, "attic", {"Dusk": "Orange light from the window."})
    refs(project, {"DUSK": "@02_references/locations/attic/location.md#Dusk"})
    _shots(project, [_shot("S01", lighting="{DUSK}")])
    spec = prompts._load(project, Path(prompts.SHOTS_FILE))
    assert ll.light_states(project, spec, "S01") == ["Dusk"]


def test_change_planned_by_colour_script(project):
    spec = _four(project)
    colour_script(project, ROWS, KEYS)
    assert ll.change_planned(project, spec, "S02", "S03") == "colour script: turn change at S03"
    assert ll.change_planned(project, spec, "S01", "S02") is None


def test_change_planned_by_light_state(project):
    _states_project(project)
    spec = _spec(project, [_shot("S01", lighting="{DUSK}"), _shot("S02", lighting="{NIGHT}"),
                           _shot("S03", lighting="{NIGHT}"), _shot("S04", lighting="Plain.")])
    assert ll.change_planned(project, spec, "S01", "S02") == "light: Dusk to Night"
    assert ll.change_planned(project, spec, "S02", "S03") is None
    assert ll.change_planned(project, spec, "S03", "S04") is None


def test_change_planned_compares_without_case(project):
    refs(project, {"A": "@02_references/locations/attic/location.md#Dusk",
                   "B": "@02_references/locations/attic/location.md#dusk"})
    spec = _spec(project, [_shot("S01", lighting="{A}"), _shot("S02", lighting="{B}")])
    assert ll.change_planned(project, spec, "S01", "S02") is None


def test_shot_look(project):
    _states_project(project)
    colour_script(project, ROWS, KEYS)
    style_md(project)
    (project / ll.STYLE_FRAME).write_bytes(b"x")
    (project / "02_references/locations/attic/color-keys.png").write_bytes(b"x")
    spec = _spec(project, [_shot("S01", scene="attic", mood="warm-attic", lighting="{DUSK}"),
                           _shot("S03", scene="attic", lighting="{NIGHT}")])
    look = ll.shot_look(project, spec, "S01")
    assert (look.mood, look.planned, look.mood_text, look.mood_image) == ("warm-attic", "warm-attic", WARM, None)
    assert look.style_image == project / ll.STYLE_FRAME
    assert look.location == project / "02_references/locations/attic"
    assert look.states == ["Dusk"] and look.state_order == ["Dusk", "Night"]
    assert look.colour_key == look.location / "color-keys.png"
    other = ll.shot_look(project, spec, "S03")
    assert other.mood is None and other.mood_text == "" and other.planned == "cold-night"


def test_shot_look_never_raises(project):
    look = ll.shot_look(project, {"shots": []}, "S01")
    assert look.mood is None and look.location is None and look.states == [] and look.style_image is None


def test_prompt_line():
    prompt = "STYLE: soft\nLIGHTING: warm lamp\nACTION: walks"
    assert ll.prompt_line(prompt, "LIGHTING") == "warm lamp" and ll.prompt_line(prompt, "VOICE") == ""


# --- comparing two frames ---

def _flat(bgr):
    import numpy as np

    return np.full((8, 8, 3), bgr, np.uint8)


def test_tone_shift_of_flat_frames():
    dark, bright = _flat((40, 40, 40)), _flat((200, 200, 200))
    up = ll.tone_shift(dark, bright)
    assert set(up) == {"dL", "da", "db", "chroma", "dp95"}
    assert up["dp95"] == up["dL"]  # a flat frame's highlights move as its mean does
    assert 55 < up["dL"] < 70 and abs(up["da"]) < 1 and abs(up["db"]) < 1
    assert ll.tone_shift(bright, dark)["dL"] == -up["dL"]
    assert ll.tone_shift(dark, dark) == {"dL": 0.0, "da": 0.0, "db": 0.0, "chroma": 0.0, "dp95": 0.0}
    warm = ll.tone_shift(_flat((120, 120, 120)), _flat((60, 120, 200)))
    assert warm["db"] > 20 and warm["chroma"] > 20 and warm["da"] == round(warm["da"], 1)


def test_flags_below_the_limits_and_at_them():
    assert ll.look_light_flags({"dL": 3.9, "da": 0, "db": 0}, planned=None, where="x") == []
    light = ll.look_light_flags({"dL": -4.0, "da": 0, "db": 0}, planned=None, where="at the cut S04>S05", at=2.5)
    assert [(f.category, f.severity, f.at) for f in light] == [("light", "medium", 2.5)]
    assert "-4.0 L* at the cut S04>S05" in light[0].text and "limit 4 L*, high from 8" in light[0].text
    jump = ll.look_light_flags({"dL": 8.6, "da": 0, "db": 0}, planned=None, where="x", hint="match it")
    assert [(f.category, f.severity) for f in jump] == [("light", "high")] and "match it; or plan" in jump[0].text
    own = {"light_step_medium": 10, "light_step_high": 20}  # the film's [checks]
    assert ll.look_light_flags({"dL": 8.6, "da": 0, "db": 0}, planned=None, where="x", checks=own) == []
    (flag,) = ll.look_light_flags({"dL": 12, "da": 0, "db": 0, "dp95": 0}, planned=None, where="x", checks=own)
    assert flag.severity == "medium"
    assert ll.look_light_flags({"dL": 0, "da": 0, "db": 0, "dp95": 30}, planned=None, where="x") == []  # p95 never flags
    look = ll.look_light_flags({"dL": 0, "da": 6.0, "db": 8.0}, planned=None, where="x")
    assert [f.category for f in look] == ["look"] and "provisional limit 10" in look[0].text
    both = ll.look_light_flags({"dL": 20, "da": 20, "db": 0, "chroma": 20}, planned=None, where="x")
    assert [f.category for f in both] == ["light", "look"]


def test_no_flags_when_planned():
    assert ll.look_light_flags({"dL": 50, "da": 50, "db": 50}, planned="light: A to B", where="x") == []


@pytest.mark.ffmpeg
def test_compare_and_compare_takes(project):
    spec = _four(project)
    warm = make_color_clip(project / "w.mp4", "orange")
    cold = make_color_clip(project / "c.mp4", "blue")
    result = ll.compare_takes(project, spec, "S01", warm, "S02", cold, at=1.0)
    assert result.planned is None and "look" in {f.category for f in result.flags}
    assert result.flags[0].at == 1.0 and "between S01 and S02" in result.flags[0].text
    colour_script(project, [("S01", "warm-attic", "start", ""), ("S02", "cold-night", "change", "time")], KEYS)
    planned = ll.compare_takes(project, spec, "S01", warm, "S02", cold)
    assert planned.flags == [] and planned.planned == "colour script: time change at S02"
    assert planned.shift == result.shift


@pytest.mark.ffmpeg
def test_compare_takes_raises_on_a_bad_clip(project):
    bad = project / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(ProjectError):
        ll.compare_takes(project, _four(project), "S01", bad, "S02", bad)


# --- the common prompt rules ---

def _warn(root, shots, **extra):
    _shots(root, shots, **extra)
    spec = prompts._load(root, Path(prompts.SHOTS_FILE))
    return _look_lines(prompt_checks.warnings(root, spec))  # the common rules only: Omni's own lines are not under test


def _look_lines(lines):
    return [line for line in lines if "colour script" in line or "mood" in line or "LIGHTING pastes" in line
            or "look and light" in line or "no \"mood\"" in line]


def _mood_project(root, rows=ROWS, keys=KEYS):
    style_md(root)
    colour_script(root, rows, keys)
    refs(root, {"PLACE": "mossy glade", "STYLE": "Soft clay.",
                "MOOD_WARM_ATTIC": "@02_references/style/colour-script.md#warm-attic",
                "MOOD_COLD_NIGHT": "@02_references/style/colour-script.md#cold-night"})


def _moods(**by_id):
    ok = {"S01": "warm-attic", "S02": "warm-attic", "S03": "cold-night", "S04": "cold-night"}
    return [_shot(s, mood=by_id.get(s, ok[s]), style="{STYLE} {MOOD_%s}" % (by_id.get(s, ok[s]).upper().replace("-", "_")),
                  scene=f"sc{s}") for s in IDS]


def test_a_filled_in_film_is_quiet(project):
    _mood_project(project)
    assert _look_lines(_warn(project, _moods())) == []


def test_no_colour_script_with_style_md(project):
    style_md(project)
    out = _look_lines(_warn(project, [_shot("S01"), _shot("S02")]))
    assert out == ["warn  S01: no colour script (02_references/style/colour-script.md): the film's grade across shots "
                   "is not planned; the director plans it at stage 5 and the art designer words it "
                   "(copy 02_references/style/_template/colour-script.md)"]  # once, on the first shot


def test_no_line_without_style_md(project):
    _refs(project)
    assert _look_lines(_warn(project, [_shot("S01")])) == []


def test_a_colour_script_with_no_rows(project):
    colour_script(project, [], {})
    out = _look_lines(_warn(project, [_shot("S01"), _shot("S02")]))
    assert out == ["warn  S01: colour script has no plan rows: fill in its ## Plan table"]


def test_a_plan_row_whose_from_is_not_a_shot_id_is_named(project):
    _mood_project(project, rows=ROWS + [("Shot 2", "warm-attic", "change", "turn")])
    assert "warn  S01: colour script row Shot 2: From is not a shot id such as S06" in _warn(project, _moods())
    cs = ll.load(project)
    assert cs.unread == ("Shot 2",) and len(cs.rows) == len(ROWS)


def test_a_plan_with_only_unreadable_rows_is_not_called_empty(project):
    colour_script(project, [("s01", "a", "start", "")], {"a": "Warm."})
    out = _look_lines(_warn(project, [_shot("S01")]))
    assert out == ["warn  S01: colour script row s01: From is not a shot id such as S06"]


def test_a_plan_row_with_a_shot_id_and_too_few_cells_says_so(project):
    _mood_project(project, rows=ROWS + [("S02", "", "", "")])
    path = project / ll.COLOUR_SCRIPT
    path.write_text(path.read_text(encoding="utf-8").replace("| S02 |  |  |  |", "| S02 |"), encoding="utf-8")
    out = _warn(project, _moods())
    assert "warn  S01: colour script row S02: the row needs From, Key and Move cells" in out
    assert not any("From is not a shot id" in m for m in out)
    assert ll.load(project).short == ("S02",)


def test_a_plan_row_with_a_blank_key_says_so_and_no_empty_key_is_named(project):
    _mood_project(project, rows=ROWS + [("S02", "", "change", "turn")])
    out = _warn(project, _moods())
    assert "warn  S01: colour script row S02: the Key cell is blank" in out
    assert not any('""' in m for m in out)


def test_a_plan_key_that_is_not_a_key_name_is_named(project):
    _mood_project(project, rows=[("S01", "Cold Night", "start", "")] + ROWS[1:])
    out = _warn(project, _moods())
    assert any(m.startswith('warn  S01: colour script row S01: key "Cold Night" is not a key name') for m in out)


def test_a_row_naming_no_shot(project):
    _mood_project(project, rows=ROWS + [("S77", "warm-attic", "change", "turn")])
    assert "warn  S01: colour script row S77: S77 is not a shot in shots.json" in _warn(project, _moods())


def test_bad_move(project):
    _mood_project(project, rows=[("S01", "warm-attic", "start", ""), ("S03", "cold-night", "switch", "turn")])
    assert 'warn  S01: colour script row S03: Move "switch" is not start, hold or change' in _warn(project, _moods())


def test_change_without_a_reason(project):
    _mood_project(project, rows=[("S01", "warm-attic", "start", ""), ("S03", "cold-night", "change", "")])
    assert ("warn  S01: colour script row S03: a change needs a reason, one of place, time, weather, turn, reality, "
            "inner") in _warn(project, _moods())


def test_change_with_the_same_key(project):
    _mood_project(project, rows=[("S01", "warm-attic", "start", ""), ("S03", "warm-attic", "change", "turn")])
    assert ("warn  S01: colour script row S03: marked change but its key is the same as the row before"
            in _warn(project, _moods(S03="warm-attic", S04="warm-attic")))


def test_hold_with_a_different_key(project):
    _mood_project(project, rows=[("S01", "warm-attic", "start", ""), ("S03", "cold-night", "hold", "")])
    assert ("warn  S01: colour script row S03: marked hold but its key differs from the row before"
            in _warn(project, _moods()))


def test_rows_out_of_order(project):
    _mood_project(project, rows=[("S03", "cold-night", "start", ""), ("S01", "warm-attic", "change", "turn")])
    assert "warn  S01: colour script rows are not in film order: S01 comes before S03" in _warn(project, _moods())


def test_a_change_of_place_inside_a_scene(project):
    _mood_project(project, rows=[("S01", "warm-attic", "start", ""), ("S02", "cold-night", "change", "place")])
    shots = [{**s, "scene": "attic"} for s in _moods(S02="cold-night")]
    out = _warn(project, shots)
    assert ("warn  S01: colour script row S02: a place change starts inside scene attic; a change of place or time "
            "falls at a scene boundary") in out
    _mood_project(project, rows=[("S01", "warm-attic", "start", ""), ("S02", "cold-night", "change", "turn")])
    assert not [m for m in _warn(project, shots) if "starts inside scene" in m]


def test_the_common_rules_still_run_for_a_member_of_a_group(project):
    _mood_project(project)
    shots = _moods()
    del shots[1]["mood"]
    for shot in shots[:2]:
        shot["group"] = "G01"
    assert 'warn  S02: no "mood" key; name one from the colour script (warm-attic, cold-night)' in _warn(project, shots)


def test_a_key_with_no_paragraph(project):
    _mood_project(project, keys={"warm-attic": WARM, "cold-night": ""})
    refs(project, {"STYLE": "Soft clay.", "MOOD_WARM_ATTIC": "@02_references/style/colour-script.md#warm-attic"})
    out = _warn(project, [{**s, "style": "{STYLE}"} for s in _moods()])
    assert out.count('warn  S01: colour script key "cold-night" has no filled paragraph under ## Keys') == 1


def test_no_mood(project):
    _mood_project(project)
    shots = _moods()
    del shots[1]["mood"]
    assert 'warn  S02: no "mood" key; name one from the colour script (warm-attic, cold-night)' in _warn(project, shots)


def test_unknown_mood_and_mood_against_the_plan(project):
    _mood_project(project)
    out = _warn(project, [{**_moods()[0], "mood": "pink"}, _moods()[1], {**_moods()[2], "mood": "warm-attic"},
                          _moods()[3]])
    assert 'warn  S01: mood "pink" is not a key of the colour script (warm-attic, cold-night)' in out
    assert 'warn  S03: mood "warm-attic" but the colour script plans "cold-night" here (row from S03)' in out


def test_key_not_in_style(project):
    _mood_project(project)
    shots = _moods()
    shots[2]["style"] = "{STYLE}"
    out = [m for m in _warn(project, shots) if m.startswith("warn  S03:")]
    assert out == ['warn  S03: mood "cold-night" is not in STYLE; write {MOOD_COLD_NIGHT} after {STYLE} (the art '
                   'designer defines it in refs.json as "@02_references/style/colour-script.md#cold-night")']


def test_same_scene_change_unplanned_and_planned(project):
    _mood_project(project, rows=[("S01", "warm-attic", "start", ""), ("S02", "cold-night", "change", "turn")])
    shots = [{**s, "scene": "attic"} for s in _moods(S02="cold-night")]
    # S02 changes at a planned row: quiet. S03 stays cold-night. S01 and S02 differ, but a change is planned at S02.
    assert not [m for m in _warn(project, shots) if "in the same scene" in m]
    _mood_project(project)  # now the change is planned at S03 only
    out = _warn(project, [{**s, "scene": "attic"} for s in _moods(S02="cold-night")])
    assert ('warn  S02: mood "cold-night" but the colour script plans "warm-attic" here (row from S01)') in out
    assert not [m for m in out if "in the same scene" in m]  # one message for one cause


def _lighting_project(root, with_variables=True):
    location(root, "attic", {"Dusk": "Orange light.", "Night": "Blue light."})
    variables = {"PLACE": "x"}
    if with_variables:
        variables |= {"DUSK": "@02_references/locations/attic/location.md#Dusk",
                      "NIGHT": "@02_references/locations/attic/location.md#Night"}
    refs(root, variables)


def test_lighting_pastes_none_of_the_states_with_variables(project):
    _lighting_project(project)
    out = _warn(project, [_shot("S01", scene="attic", lighting="Soft.")])
    assert out == ["warn  S01: LIGHTING pastes none of attic's light states (Dusk, Night); write one of {DUSK}, "
                   "{NIGHT}"]


def test_lighting_pastes_none_of_the_states_with_no_variables(project):
    _lighting_project(project, with_variables=False)
    out = _warn(project, [_shot("S01", scene="attic", lighting="Soft.")])
    assert out == ["warn  S01: LIGHTING pastes none of attic's light states (Dusk, Night); no variable in refs.json "
                   "points at them yet: ask the art designer to add one for each state"]


def test_lighting_pastes_one_state_is_quiet(project):
    _lighting_project(project)
    assert _warn(project, [_shot("S01", scene="attic", lighting="{NIGHT}")]) == []


def test_a_location_with_no_states_or_no_folder_is_quiet(project):
    location(project, "attic", {"<State>": "<where the light comes from>"})
    refs(project, {"PLACE": "x"})
    assert _warn(project, [_shot("S01", scene="attic"), _shot("S02", scene="nowhere")]) == []


def test_film_wide_lines_come_once_on_the_first_shot(project):
    style_md(project)
    out = _warn(project, [_shot("S01"), _shot("S02"), _shot("S03")])
    assert [line.split(":")[0] for line in _look_lines(out)] == ["warn  S01"]


def test_a_read_error_is_one_message_never_a_crash(project, monkeypatch):
    style_md(project)
    colour_script(project, ROWS, KEYS)

    def boom(root):
        raise ProjectError("unreadable")

    monkeypatch.setattr(ll, "load", boom)
    out = _look_lines(_warn(project, [_shot("S01"), _shot("S02")]))
    assert out == ["warn  S01: look and light checks skipped: unreadable"]


def test_an_old_project_gets_what_it_got_before(project, monkeypatch):
    _refs(project)
    shots = [_shot("S01", action="She never opens the door."), _shot("S02")]
    _shots(project, shots)
    spec = prompts._load(project, Path(prompts.SHOTS_FILE))
    after = prompt_checks.warnings(project, spec)
    monkeypatch.setattr(prompt_checks, "COMMON", lambda root, spec: type("S", (), {"shot": lambda *a: []})())
    assert after == prompt_checks.warnings(project, spec) and any("has a negative" in line for line in after)


# --- plan coverage, key-name moods, one message per cause ---

def test_plan_starting_after_the_first_shot_is_named(project):
    _mood_project(project, rows=[("S02", "warm-attic", "start", ""), ("S03", "cold-night", "change", "turn")])
    out = _warn(project, _moods())
    assert ("warn  S01: colour script plan starts at S02; the shots before it (S01 on) have no planned key") in out


def test_first_row_that_is_not_start_and_a_later_start_are_named(project):
    _mood_project(project, rows=[("S01", "warm-attic", "hold", ""), ("S03", "cold-night", "start", "")])
    out = _warn(project, _moods())
    assert 'warn  S01: colour script first row S01 is marked "hold"; the first row is start' in out
    assert any("row S03: marked start but it is not the first row" in line for line in out)


def test_a_covering_plan_is_quiet_about_coverage(project):
    _mood_project(project)
    assert not any("plan starts at" in line or "first row" in line or "marked start" in line
                   for line in _warn(project, _moods()))


def test_a_mood_that_is_not_a_key_name_is_no_mood(project):
    style_md(project)
    colour_script(project, ROWS, KEYS)
    outside = project / "02_references/style/x.png"
    outside.write_bytes(b"x")
    spec = _spec(project, [_shot("S01", mood="../../x")])
    look = ll.shot_look(project, spec, "S01")
    assert look.mood is None and look.mood_image is None and look.mood_text == ""
    assert any("not a key name" in n for n in look.notes)


def test_a_mood_off_the_plan_in_one_scene_gives_one_line(project):
    _mood_project(project)
    shots = [_shot("S01", mood="warm-attic", style="{STYLE} {MOOD_WARM_ATTIC}", scene="a"),
             _shot("S02", mood="cold-night", style="{STYLE} {MOOD_COLD_NIGHT}", scene="a")]
    out = [line for line in _warn(project, shots) if line.startswith("warn  S02") and "cold-night" in line]
    assert len(out) == 1 and "plans" in out[0]


def test_a_shot_that_returns_to_an_earlier_state_keeps_it_in_order(project):
    _states_project(project)
    spec = _spec(project, [_shot("S01", lighting="{DUSK} From 2.0 s, {NIGHT} From 4.0 s, {DUSK}"),
                           _shot("S02", lighting="{DUSK}"), _shot("S03", lighting="{NIGHT}")])
    assert ll.light_states(project, spec, "S01") == ["Dusk", "Night", "Dusk"]
    assert ll.change_planned(project, spec, "S01", "S02") is None  # it ends in Dusk, and S02 starts in Dusk
    assert ll.change_planned(project, spec, "S01", "S03") == "light: Dusk to Night"


def test_the_review_text_names_a_return_to_a_state():
    from story_shorts.check_clip import _states_sentence

    assert '"Dusk", then "Night", then "Dusk"' in _states_sentence(["Dusk", "Night", "Dusk"])


# --- the same rule for every image job built for a shot ---

def _job(jid, prompt="A quiet attic.", **kw):
    return {"id": jid, "out": f"04_frames/{jid}.png", "prompt": prompt, **kw}


def _frames(project, spec, command="frames"):
    return prompt_checks.image_warnings(project, spec, spec["jobs"], "gemini-3-pro-image-preview", command=command)


def _keyed(sid="S01", **kw):
    fields = {"mood": "warm-attic", "lighting": "{DUSK} From 3.0 s, {NIGHT}", "scene": "attic",
              "frames": [f"{sid}_start", f"{sid}_end"], **kw}
    return _shot(sid, **fields)


def test_frame_job_shots_by_frames_list_edits_and_prefix(project):
    spec = _spec(project, [_keyed("S01"), _shot("S02", frames=["-", "S02_b"])])
    jobs = [_job("S01_start"), _job("S01_end"), _job("S02_b"),
            _job("a", out="04_frames/S01_end2.png", refs=["04_frames/S01_start.png"], prompt="Edit of the first: x."),
            _job("b", refs=["04_frames/a.png"], prompt="Edit of the first: y."),
            _job("c", refs=["02_references/x.png", "04_frames/S01_start.png"], prompt="Edit of the first: z."),
            _job("S02-extra"), _job("hero_sheet"), _job("S99_start")]
    jobs[3]["out"] = "04_frames/a.png"
    found = ll.frame_job_shots(project, spec, jobs)
    assert found["S01_start"] == ("S01", "start") and found["S01_end"] == ("S01", "end")
    assert found["S02_b"] == ("S02", "end")
    assert found["a"] == ("S01", "start") and found["b"] == ("S01", "start")  # an edit of an edit
    assert "c" not in found  # the source is not its first ref
    assert found["S02-extra"] == ("S02", None)
    assert "hero_sheet" not in found and "S99_start" not in found


def test_frame_job_shots_never_raises_on_odd_input(project):
    assert ll.frame_job_shots(project, {"shots": []}, [{"id": 3}, "x", {"id": "S01_a"}]) == {}


def test_image_job_without_the_key_or_the_state_warns(project):
    spec = _image_film(project, [_keyed()], [_job("S01_start"), _job("S01_end")])
    out = _frames(project, spec)
    assert len(out) == 4
    assert any("S01_start" in m and 'mood "warm-attic"' in m and "{MOOD_WARM_ATTIC}" in m for m in out)
    assert any("S01_start" in m and '"Dusk"' in m and "{DUSK}" in m for m in out)
    assert any("S01_end" in m and '"Night"' in m and "{NIGHT}" in m for m in out)


def test_a_frame_made_before_the_key_or_state_still_warns_and_says_to_remake_it(project):
    spec = _image_film(project, [_keyed()], [_job("S01_start", prompt="Room. {DUSK}"), _job("S01_end")])
    for name in ("S01_start", "S01_end"):
        (project / "04_frames" / f"{name}.png").write_bytes(b"png")
    out = _frames(project, spec)
    assert len(out) == 3
    assert all("remake it with `frames --only" in m and "--force" in m for m in out)
    assert any("S01_start" in m and 'mood "warm-attic"' in m for m in out)
    # the wording rules still skip a made image: a capitals warning is not printed for it
    spec["jobs"][0]["prompt"] = "FRONT VIEW labels. {DUSK} {MOOD_WARM_ATTIC}"
    assert _frames(project, spec) == [m for m in out if "S01_end" in m]


def test_only_reads_the_same_shot_and_role_for_an_edit_as_a_full_run(project):
    edit = _job("fix-lamp", out="04_frames/fix-lamp.png", refs=["04_frames/S01_end.png"],
                prompt="Edit of the first attached image: change only the lamp. Keep everything else the same. {DUSK}")
    spec = _image_film(project, [_keyed()], [_job("S01_start"), _job("S01_end"), edit])
    full = [m for m in _frames(project, spec) if m.startswith("warn  fix-lamp")]
    only = prompt_checks.image_warnings(project, spec, [edit], "gemini-3-pro-image-preview", command="frames")
    assert any("ends in" in m for m in full)
    assert only == full


def test_image_job_with_the_key_and_the_state_is_quiet(project):
    spec = _image_film(project, [_keyed()], [_job("S01_start", prompt="Room. {DUSK} {MOOD_WARM_ATTIC}"),
                                              _job("S01_end", prompt="Room. {NIGHT} {MOOD_WARM_ATTIC}")])
    assert _frames(project, spec) == []


def test_the_end_frame_needs_the_last_state_not_the_first(project):
    spec = _image_film(project, [_keyed()], [_job("S01_end", prompt="Room. {DUSK} {MOOD_WARM_ATTIC}")])
    out = _frames(project, spec)
    assert len(out) == 1 and "ends in" in out[0] and '"Night"' in out[0]


def test_an_end_frame_is_the_one_the_take_ends_on_and_the_remakes_name_one_command(project):
    from story_shorts.prompt_check_types import said_once

    spec = _image_film(project, [_keyed("S01"), _keyed("S02")],
                       [_job("S01_start"), _job("S01_end"), _job("S02_start"), _job("S02_end")])
    for job in spec["jobs"]:
        (project / "04_frames" / f"{job['id']}.png").write_bytes(b"png")
    out = _frames(project, spec)
    assert all("ends on this frame" in m for m in out if "_end:" in m)
    once = said_once(out)
    assert len(once) == 4 and any(m.startswith("warn  S01_end, S02_end: ") and
                                  "`frames --only S01_end,S02_end --force`" in m for m in once)

def test_a_shot_that_returns_to_a_state_needs_it_at_both_ends(project):
    shot = _keyed(lighting="{DUSK} From 2.0 s, {NIGHT} From 4.0 s, {DUSK}")
    spec = _image_film(project, [shot], [_job("S01_start", prompt="{DUSK} {MOOD_WARM_ATTIC}"),
                                          _job("S01_end", prompt="{DUSK} {MOOD_WARM_ATTIC}")])
    assert _frames(project, spec) == []
    spec = _image_film(project, [shot], [_job("S01_end", prompt="{NIGHT} {MOOD_WARM_ATTIC}")])
    assert len(_frames(project, spec)) == 1


def test_a_job_tied_to_a_shot_but_not_a_frame_accepts_any_state(project):
    spec = _image_film(project, [_keyed()], [_job("S01-plate", prompt="{NIGHT} {MOOD_WARM_ATTIC}")])
    assert _frames(project, spec) == []


def test_an_edit_of_a_frame_is_read_and_use_style_does_not_hide_a_missing_key(project):
    spec = _image_film(project, [_keyed()],
                       [_job("S01_start", prompt="{DUSK} {MOOD_WARM_ATTIC}"),
                        _job("S01_end", prompt="Edit of the first attached image: change only the lamp. Keep everything else the same.",
                             refs=["04_frames/S01_start.png"])])
    out = _frames(project, spec)
    assert any("S01_end" in m and '"use_style": true' in m for m in out)


def test_whitespace_in_the_pasted_paragraph_does_not_matter(project):
    spec = _image_film(project, [_keyed()],
                       [_job("S01_start", prompt=f"{{DUSK}}\n{WARM.replace(' ', '  ')}")], style_suffix="")
    assert _frames(project, spec) == []


def test_a_shot_with_no_mood_and_no_lighting_variable_gets_nothing(project):
    spec = _image_film(project, [_shot("S01", frames=["S01_start"], lighting="Soft.")], [_job("S01_start")])
    assert _frames(project, spec) == []


def test_the_key_in_the_locked_style_suffix_counts(project):
    spec = _image_film(project, [_keyed()], [_job("S01_start", prompt="{DUSK}")])
    spec["style_suffix"] = WARM
    assert _frames(project, spec) == []


def test_refs_jobs_are_not_read_for_a_shot(project):
    spec = _image_film(project, [_keyed()], [_job("S01_start")])
    assert _frames(project, spec, command="refs") == []


def test_state_variables_names_the_variables_of_a_state():
    refs_ = {"A": "@02_references/locations/attic/location.md#Dusk", "B": "@02_references/locations/barn/location.md#Dusk",
             "C": "@02_references/locations/attic/location.md#Night"}
    assert ll.state_variables(refs_, "attic", ["dusk"]) == ["A"]
    assert ll.state_variables(refs_, "attic", ["Dusk", "Night"]) == ["A", "C"]


def test_an_edit_only_shot_has_the_light_of_the_take_it_shows(project):
    refs = {"DUSK": "@02_references/locations/den/location.md#Dusk",
            "NIGHT": "@02_references/locations/den/location.md#Night"}
    spec = {"variables": refs, "shots": [
        {"id": "S01", "lighting": "{DUSK}"},
        {"id": "S02", "edit": {"from": {"shot": "S01", "start_s": 0, "end_s": 1}}},
        {"id": "S03", "lighting": "{NIGHT}"},
        {"id": "S04", "lighting": "{DUSK} then {NIGHT}", "edit": {"reverse": True}},
    ]}
    assert ll.light_states(project, spec, "S02") == ["Dusk"]
    assert ll.change_planned(project, spec, "S02", "S03") == "light: Dusk to Night"
    assert ll.light_states(project, spec, "S04") == ["Dusk", "Night"]  # the take's own order, for its review
    assert ll.change_planned(project, spec, "S01", "S04") == "light: Dusk to Night"  # the cut shows its end first
