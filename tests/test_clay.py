"""Clay values, the clay render (fake and live Blender), whole-second media and clay approval."""
import colorsys
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from helpers import make_clip
from PIL import Image

from story_shorts import blender as bl
from story_shorts import clay, clay_values, media
from story_shorts.approvals import approve
from story_shorts.cli import main
from story_shorts.project import ProjectError

SPEC = {"background": 0.85, "rules": [
    {"match": "hero_eye*", "role": "eyes", "grey": 0.02},
    {"match": "hero*", "role": "hero", "grey": 0.12},
    {"match": "rock*", "role": "rock", "grey": 0.45},
    {"match": "boulder*", "role": "rock", "grey": 0.45},
]}


# ---------------------------------------------------------------- clay values

def test_match_first_rule_wins():
    assert clay_values.match("Hero_Eye.L", SPEC) == 0.02  # the earlier rule beats hero*
    assert clay_values.match("HERO_Body", SPEC) == 0.12  # case-insensitive
    assert clay_values.match("Boulder.001", SPEC) == 0.45
    assert clay_values.match("Tree", SPEC) is None


def test_unmapped_names():
    assert clay_values.unmapped(["Hero_Body", "Tree", "rock_a", "Fence"], SPEC) == ["Tree", "Fence"]
    assert clay_values.unmapped([], SPEC) == []


def test_linear_grey():
    assert clay_values.linear(0.0) == 0.0 and clay_values.linear(1.0) == pytest.approx(1.0)
    assert clay_values.linear(0.5) == pytest.approx(0.214, abs=0.001)  # sRGB 0.5 is about 0.214 linear


def test_spec_rejects_close_greys():
    assert clay_values.check_spec(SPEC) == []
    close = {"background": 0.85, "rules": [{"match": "a*", "role": "hero", "grey": 0.12},
                                           {"match": "b*", "role": "chaser", "grey": 0.15}]}
    [problem] = clay_values.check_spec(close)
    assert "hero" in problem and "chaser" in problem
    assert "0.03 apart" in problem and "at least 0.05" in problem and "12 or more" not in problem
    # float noise must not flag a gap of exactly 0.05
    assert clay_values.check_spec({"background": 0.85, "rules": [
        {"match": "a*", "role": "a", "grey": 0.10}, {"match": "b*", "role": "b", "grey": 0.15}]}) == []
    # the background is a role too
    [problem] = clay_values.check_spec({"background": 0.85, "rules": [{"match": "a*", "role": "sky", "grey": 0.83}]})
    assert "background" in problem and "sky" in problem


def test_spec_other_problems():
    out_of_range = {"background": 1.2, "rules": [{"match": "a*", "role": "hero", "grey": -0.1}]}
    problems = clay_values.check_spec(out_of_range)
    assert any("background" in p and "outside 0-1" in p for p in problems)
    assert any("hero" in p and "outside 0-1" in p for p in problems)
    [two] = clay_values.check_spec({"background": 0.85, "rules": [
        {"match": "a*", "role": "hero", "grey": 0.1}, {"match": "b*", "role": "hero", "grey": 0.3}]})
    assert "hero" in two and "one grey" in two
    assert any("background" in p for p in clay_values.check_spec({"rules": []}))
    assert any("rule 1" in p for p in clay_values.check_spec({"background": 0.85, "rules": [{"match": "a*"}]}))


def test_lighting_key():
    assert clay_values.lighting(SPEC) == "studio"  # the default: lit clay
    assert clay_values.lighting({**SPEC, "lighting": "flat"}) == "flat"
    assert clay_values.check_spec({**SPEC, "lighting": "flat"}) == []
    assert clay_values.check_spec({**SPEC, "lighting": "studio"}) == []
    [problem] = clay_values.check_spec({**SPEC, "lighting": "soft"})
    assert problem.startswith("lighting:") and '"studio"' in problem and '"flat"' in problem
    [problem] = clay_values.check_spec({**SPEC, "lighting": 1})
    assert problem.startswith("lighting:")


def test_load_values(tmp_path):
    path = tmp_path / "clay-values.json"
    with pytest.raises(ProjectError, match="clay-values.json not found"):
        clay_values.load(path)
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(ProjectError, match="not valid JSON"):
        clay_values.load(path)
    path.write_text(json.dumps(SPEC), encoding="utf-8")
    assert clay_values.load(path) == SPEC


# ---------------------------------------------------------------- colour values

PAL = clay_values.PALETTE
MIXED = {"background": 0.85, "rules": [
    {"match": "mira_eye*", "role": "eyes", "grey": 0.02},
    {"match": "mira_*", "role": "mira", "colour": "red"},
]}


def test_palette_constraints():
    for name, rgb in PAL.items():
        assert name.isalpha() and name.islower() and name.isascii(), name
        assert all(0 <= c <= 1 for c in rgb) and max(rgb) <= 0.9, name
        assert colorsys.rgb_to_hsv(*rgb)[1] >= 0.5, name
    lumas = sorted(clay_values.luma(rgb) for rgb in PAL.values())
    assert lumas[0] >= 0.15 and lumas[-1] <= 0.85
    assert all(round(b - a, 6) >= 0.05 for a, b in zip(lumas, lumas[1:]))
    assert {"blue", "purple", "red", "green", "orange", "yellow"} <= set(PAL)


def test_luma_is_bt601_on_encoded_values():
    assert clay_values.luma((1, 0, 0)) == pytest.approx(0.299)
    assert clay_values.luma((0, 1, 0)) == pytest.approx(0.587)
    assert clay_values.luma((0, 0, 1)) == pytest.approx(0.114)
    assert clay_values.luma((1, 1, 1)) == pytest.approx(1)


def test_colour_rules_resolve_to_their_palette_luma():
    red = clay_values.luma(PAL["red"])
    assert clay_values.match("Mira_Body", MIXED) == red
    assert clay_values.role_of("Mira_Body", MIXED) == ("mira", red)
    assert clay_values.unmapped(["mira_a", "tree"], MIXED) == ["tree"]


def test_grey_rules_are_untouched_by_look_of():
    assert clay_values.look_of("Hero_Body", SPEC) == clay_values.Look("hero", 0.12, None, (0.12, 0.12, 0.12))
    assert clay_values.look_of("Tree", SPEC) is None
    assert clay_values.look_of("Hero_Eye.L", SPEC).role == "eyes"  # the first matching rule wins


def test_look_of_colour():
    red = clay_values.luma(PAL["red"])
    assert clay_values.look_of("Mira_Body", MIXED) == clay_values.Look("mira", red, "red", PAL["red"])


def test_linear_rgb_converts_each_channel():
    lin = clay_values.linear_rgb(PAL["red"])
    assert lin == tuple(clay_values.linear(c) for c in PAL["red"])
    assert lin != (clay_values.linear(clay_values.luma(PAL["red"])),) * 3
    assert clay_values.linear_rgb((0.3, 0.3, 0.3)) == (clay_values.linear(0.3),) * 3


def test_is_colour_film():
    assert not clay_values.is_colour_film(SPEC)
    assert not clay_values.is_colour_film({})
    assert not clay_values.is_colour_film({"rules": "x"})
    assert clay_values.is_colour_film(MIXED)
    assert clay_values.is_colour_film({"rules": [{"match": "a*", "role": "r", "colour": None}]})


def test_unknown_colour_in_a_rule_raises_project_error():
    with pytest.raises(ProjectError, match="crimson") as e:
        clay_values.match("a", {"rules": [{"match": "a*", "role": "r", "colour": "crimson"}]})
    assert "red" in str(e.value)


# ---------------------------------------------------------------- check_spec with colour rules

def above(name, d=0.01):
    return round(clay_values.luma(PAL[name]) + d, 3)


def below(name, d=0.01):
    return round(clay_values.luma(PAL[name]) - d, 3)


def _spec(*rules, background=0.95):
    return {"background": background, "rules": list(rules)}


def test_mixed_file_passes():
    """Spec 5.1's file, the layout skill's example. Red keeps its brightness of 0.41 through calibration, so Mira
    clears the colour film's 0.15 from the 0.25 walls behind her and the 0.58 floor she stands on."""
    spec = {"background": 0.70, "lighting": "studio", "rules": [
        {"match": "*_eye_*", "role": "eyes", "grey": 0.08},
        {"match": "*_mouth*", "role": "eyes", "grey": 0.08},
        {"match": "mira_*", "role": "mira", "colour": "red", "character": "mira"},
        {"match": "compass*", "role": "compass", "colour": "yellow", "prop": "compass"},
        {"match": "set_*_floor", "role": "ground", "grey": 0.58},
        {"match": "set_*", "role": "set", "grey": 0.25}]}
    assert clay_values.check_spec(spec) == []
    luma = clay_values.luma
    for colour in ("red", "yellow"):
        assert abs(luma(PAL[colour]) - 0.25) >= 0.05 and abs(luma(PAL[colour]) - 0.58) >= 0.05
    assert abs(luma(PAL["yellow"]) - 0.70) >= 0.05
    for touching in (0.25, 0.58):  # Mira against the walls behind her and the floor she stands on
        assert abs(luma(PAL["red"]) - touching) >= 0.15, touching


def test_equal_luma_colour_and_grey_fail_the_floor():
    [problem] = clay_values.check_spec(_spec(
        {"match": "a*", "role": "hero", "colour": "blue"}, {"match": "b*", "role": "wall", "grey": above("blue")}))
    assert "hero" in problem and "wall" in problem and "at least 0.05" in problem
    [problem] = clay_values.check_spec(_spec(
        {"match": "a*", "role": "hero", "colour": "red"}, {"match": "b*", "role": "set", "grey": below("red")}))
    assert "hero" in problem and "set" in problem and "at least 0.05" in problem


def test_one_colour_on_two_roles_fails():
    assert clay_values.check_spec(_spec(
        {"match": "a*", "role": "mira", "colour": "red"}, {"match": "b*", "role": "fox", "colour": "red"})) == [
        'colour red is on roles mira and fox; one colour must mean one role, so "the red figure" means one thing']


def test_one_role_with_two_colours_fails():
    assert clay_values.check_spec(_spec(
        {"match": "a*", "role": "mira", "colour": "red"}, {"match": "b*", "role": "mira", "colour": "blue"})) == [
        "role mira has two colours (red and blue); give each role one colour"]


def test_role_with_a_colour_rule_and_a_grey_rule_fails():
    assert clay_values.check_spec(_spec(
        {"match": "a*", "role": "mira", "colour": "red"}, {"match": "b*", "role": "mira", "grey": 0.3})) == [
        "role mira has two colours (red and grey 0.3); give each role one colour"]


def test_two_rules_may_share_a_role_and_a_colour():
    assert clay_values.check_spec(_spec(
        {"match": "a*", "role": "mira", "colour": "red"}, {"match": "b*", "role": "mira", "colour": "red"})) == []


@pytest.mark.parametrize("bad", ["crimson", "Red", "#ff0000", None, 3])
def test_unknown_or_miscased_colour_fails(bad):
    [problem] = clay_values.check_spec(_spec({"match": "a*", "role": "mira", "colour": bad}))
    assert problem.startswith("rule 1 (mira): unknown colour ") and repr(bad) in problem
    assert "blue" in problem and "yellow" in problem


def test_rule_with_both_grey_and_colour_fails():
    assert clay_values.check_spec(_spec({"match": "a*", "role": "mira", "colour": "red", "grey": 0.3})) == [
        "rule 1 (mira): has both grey and colour; a colour fixes its own brightness, "
        "so give a rule one or the other"]


@pytest.mark.parametrize("key", ["character", "prop"])
@pytest.mark.parametrize("fixed", [{"colour": "red"}, {"grey": 0.3}])
def test_character_and_prop_must_be_plain_folder_names(key, fixed):
    for ok in ("mira", "mira-2", "Mira_3"):
        assert clay_values.check_spec(_spec({"match": "a*", "role": "mira", key: ok, **fixed})) == []
    for bad in ("a/b", "..", "", "mira smith", "mira.png", "mira\n", 3):
        [problem] = clay_values.check_spec(_spec({"match": "a*", "role": "mira", key: bad, **fixed}))
        assert problem == (f"rule 1 (mira): {key} {bad!r} is not a plain folder name "
                           "(letters, digits, _ and -)")


def test_colour_rule_needs_match_and_role():
    [problem] = clay_values.check_spec(_spec({"colour": "red"}))
    assert problem == "rule 1: needs match (a name pattern), role and a colour name"


def test_grey_only_messages_are_unchanged():
    assert clay_values.check_spec(_spec(
        {"match": "a*", "role": "hero", "grey": 0.1}, {"match": "b*", "role": "hero", "grey": 0.3})) == [
        "role hero has two greys (0.1 and 0.3); give each role one grey"]
    assert clay_values.check_spec(_spec(
        {"match": "a*", "role": "hero", "grey": 0.12}, {"match": "b*", "role": "chaser", "grey": 0.15})) == [
        "roles hero (0.12) and chaser (0.15) are 0.03 apart; roles must differ by at least 0.05 (5 on the "
        "composition skill's 0-100 scale), or the clay cannot tell them apart. Move one, or make them one role"]
    assert clay_values.check_spec(_spec({"match": "a*", "role": "hero"})) == [
        "rule 1: needs match (a name pattern), role and grey (0-1)"]


def test_background_stays_a_number():
    [problem] = clay_values.check_spec({"background": {"colour": "red"}, "rules": []})
    assert problem == "background: {'colour': 'red'} is not a number; use a grey from 0 (black) to 1 (white)"


# ---------------------------------------------------------------- whole-second media

@pytest.mark.ffmpeg
def test_pad_to_whole_seconds(tmp_path):
    src = make_clip(tmp_path / "a.mp4", seconds=4.5, audio=False)
    out = tmp_path / "padded.mp4"
    assert media.pad_to_whole_seconds(src, out) == (4.5, 5)
    assert media.clip_frames(out) == 120
    assert media.whole_seconds(out) == 5
    # the padding repeats the last frame
    a = np.asarray(Image.open(media.frame_at(src, tmp_path / "a.png", 4.5 - 1 / 24)).convert("L"), dtype=float)
    b = np.asarray(Image.open(media.frame_at(out, tmp_path / "b.png", 4.95)).convert("L"), dtype=float)
    assert np.abs(a - b).mean() < 3
    whole = make_clip(tmp_path / "w.mp4", seconds=3.0, audio=False)
    assert media.pad_to_whole_seconds(whole, tmp_path / "w2.mp4") == (3.0, 3)
    assert media.clip_frames(tmp_path / "w2.mp4") == 72


@pytest.mark.ffmpeg
def test_whole_seconds_rejects_14_5(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=14.5, size=(64, 64), audio=False)
    with pytest.raises(ProjectError, match="14.50 s.*whole seconds"):
        media.whole_seconds(clip)
    assert media.whole_seconds(make_clip(tmp_path / "b.mp4", seconds=3.0, size=(64, 64))) == 3


@pytest.mark.ffmpeg
def test_trim(tmp_path):
    src = make_clip(tmp_path / "a.mp4", seconds=5.0)
    out = media.trim(src, tmp_path / "t.mp4", 4.5)
    assert out == tmp_path / "t.mp4"
    assert media.clip_frames(out) == 108
    assert media.has_audio(out)
    with pytest.raises(ProjectError, match="more than 0"):
        media.trim(src, tmp_path / "z.mp4", 0)


# ---------------------------------------------------------------- clay state and approval

def _fake_render(root, sid, payload: bytes):
    """What run_clay leaves behind: the mp4 and clay.json (keeping an earlier approved_hash)."""
    p = clay.clay_paths(root, sid)
    p.dir.mkdir(parents=True, exist_ok=True)
    p.mp4.write_bytes(payload)
    old = json.loads(p.json.read_text(encoding="utf-8")) if p.json.exists() else {}
    data = {"shot": sid, "real_s": 4.5, "padded_s": 5, "fps": 24, "frames": 108, "renderer": "workbench",
            "sha256": hashlib.sha256(payload).hexdigest()}
    if old.get("approved_hash"):
        data["approved_hash"] = old["approved_hash"]
        if "inputs" in old:  # as run_clay: the record goes with the approval
            data["inputs"] = old["inputs"]
    p.json.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_clay_paths(film):
    p = clay.clay_paths(film, "S04")
    shot = film / "03_blender" / "shots" / "S04"
    assert p.blend == shot / "S04.blend"
    assert p.dir == shot / "clay"
    assert p.mp4 == shot / "clay" / "S04_clay.mp4"
    assert p.json == shot / "clay" / "clay.json"
    assert p.sheet == shot / "clay" / "S04_clay_sheet.png"
    with pytest.raises(ProjectError, match="shot id"):
        clay.clay_paths(film, "../S04")


def test_clay_state_cycle(film, monkeypatch, capsys):
    assert clay.clay_state(film, "S04") == "missing"
    with pytest.raises(ProjectError, match="story-shorts clay S04"):
        approve(film, "S04:clay")
    p = _fake_render(film, "S04", b"clay one")
    assert clay.clay_state(film, "S04") == "unapproved"
    msg = approve(film, "S04:clay")
    assert "S04:clay" in msg and "S04_clay.mp4" in msg
    assert json.loads(p.json.read_text(encoding="utf-8"))["approved_hash"] == hashlib.sha256(b"clay one").hexdigest()
    assert clay.clay_state(film, "S04") == "approved"
    _fake_render(film, "S04", b"clay one")  # re-rendered to identical bytes
    assert clay.clay_state(film, "S04") == "approved"
    _fake_render(film, "S04", b"clay two")  # re-rendered and different
    assert clay.clay_state(film, "S04") == "stale"
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert "Stale clay: S04" in capsys.readouterr().out
    approve(film, "S04:clay")
    assert clay.clay_state(film, "S04") == "approved"
    assert main(["status"]) == 0
    assert "Stale clay" not in capsys.readouterr().out
    p.mp4.write_bytes(b"edited by hand")  # changed outside the clay command
    assert clay.clay_state(film, "S04") == "stale"
    with pytest.raises(ProjectError, match="changed after the clay render"):
        approve(film, "S04:clay")


def test_stale_clay_lists_shots(film):
    for sid in ("S07", "S02", "S05"):
        _fake_render(film, sid, b"a")
        clay.approve_clay(film, sid)
    _fake_render(film, "S07", b"b")
    _fake_render(film, "S02", b"b")
    assert clay.stale_clay(film) == ["S02", "S07"]


# ---------------------------------------------------------------- inputs: a changed rule marks clay for review

MD = "02_references/characters/mira/character.md"


def _approved_cast(film):
    """S04 uses mira, S05 uses pip; both have a blend, a render and an approval."""
    from cast import write_cast

    write_cast(film, {"S04": ["mira"], "S05": ["pip"]})
    for sid in ("S04", "S05"):
        blend = clay.clay_paths(film, sid).blend
        blend.parent.mkdir(parents=True, exist_ok=True)
        blend.write_bytes(b"blend " + sid.encode())
        _fake_render(film, sid, b"clay " + sid.encode())
        approve(film, f"{sid}:clay")


def _record(film, sid):
    return json.loads(clay.clay_paths(film, sid).json.read_text(encoding="utf-8"))["inputs"]


def test_approving_clay_records_its_inputs(film):
    _approved_cast(film)
    inputs = _record(film, "S04")
    sections = ("Locked description", "Proportions", "Moving", "Cannot", "User notes", "Never changes")
    assert set(inputs) >= {f"{MD}#{s}" for s in sections}
    assert "03_blender/shots/S04/S04.blend" in inputs
    assert inputs["03_blender/standins/mira.blend"] == "absent"  # no stand-in yet: recorded as absent
    assert not any("pip" in k for k in inputs)  # the shot does not use pip
    assert clay.clay_state(film, "S04") == "approved" and clay.clay_review(film, "S04") == []


def test_editing_a_rule_flags_only_the_shots_that_use_the_character(film):
    from cast import edit_rule

    _approved_cast(film)
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    assert clay.clay_state(film, "S04") == "review"
    assert clay.clay_state(film, "S05") == "approved"
    assert clay.clay_review(film, "S04") == [f"S04 clay: Moving in {MD} changed since the approval"]
    assert clay.review_clay(film) == [line + "; have the reviewer check it against the change, then, after the user's yes, approve it "
                                      "again (story-shorts approve S04:clay)" for line in clay.clay_review(film, "S04")]
    assert clay.stale_clay(film) == []  # review is not stale: the mp4 is the approved one


def test_rewrapping_a_rule_flags_nothing(film):
    from cast import edit_rule

    _approved_cast(film)
    edit_rule(film, "mira", "- the head turns at most 45 degrees from the body.",
              "-   the head turns\n  at most 45 degrees   from the body.\n")
    assert clay.clay_state(film, "S04") == "approved"


def test_a_changed_blend_or_standin_flags_the_clay(film):
    _approved_cast(film)
    clay.clay_paths(film, "S04").blend.write_bytes(b"blocking moved")
    assert "S04.blend changed since the approval" in clay.clay_review(film, "S04")[0]
    approve(film, "S04:clay")
    assert clay.clay_state(film, "S04") == "approved"  # approving again records the new inputs
    standin = film / "03_blender" / "standins" / "mira.blend"
    standin.parent.mkdir(parents=True, exist_ok=True)
    standin.write_bytes(b"new rig")
    assert "03_blender/standins/mira.blend changed" in clay.clay_review(film, "S04")[0]


def test_a_section_that_goes_missing_is_a_change(film):
    from cast import edit_rule

    _approved_cast(film)
    edit_rule(film, "mira", "## Cannot", "## Limits")
    assert f"Cannot in {MD}" in clay.clay_review(film, "S04")[0]


def test_approval_without_a_record_is_left_alone(film):
    from cast import edit_rule

    _approved_cast(film)
    p = clay.clay_paths(film, "S04")
    data = json.loads(p.json.read_text(encoding="utf-8"))
    del data["inputs"]  # approved by an older story-shorts
    p.json.write_text(json.dumps(data), encoding="utf-8")
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    assert clay.clay_state(film, "S04") == "approved" and clay.review_clay(film) == []


def test_a_re_render_keeps_the_record_with_the_approval(film):
    from cast import edit_rule

    _approved_cast(film)
    before = _record(film, "S04")
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    _fake_render(film, "S04", b"clay S04")  # identical pixels: still approved, still on the old record
    assert _record(film, "S04") == before and clay.clay_state(film, "S04") == "review"
    approve(film, "S04:clay")
    assert clay.clay_state(film, "S04") == "approved"


@pytest.mark.ffmpeg
def test_run_clay_carries_the_record_as_it_carries_the_approval(film):
    """`inputs` travels with `approved_hash` across a render, and an unapproved clay has neither."""
    from cast import edit_rule, write_cast

    write_cast(film, {"S04": ["mira"]})
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27))
    assert "inputs" not in json.loads(p.json.read_text(encoding="utf-8"))
    clay.approve_clay(film, "S04")
    before = _record(film, "S04")
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    clay.run_clay(film, "S04", runner=_fake_blender(27))  # same pixels
    assert _record(film, "S04") == before and clay.clay_state(film, "S04") == "review"
    clay.run_clay(film, "S04", runner=_fake_blender(30, ground=200))  # new pixels: stale, still the old record
    assert _record(film, "S04") == before and clay.clay_state(film, "S04") == "stale"
    clay.approve_clay(film, "S04")
    assert clay.clay_state(film, "S04") == "approved"


# ---------------------------------------------------------------- run_clay with a fake Blender

def _setup_shot(film, sid, *, aspect="9:16", letterbox=False, exe="blender-fake.exe"):
    cfg = film / "story-shorts.toml"
    text = cfg.read_text(encoding="utf-8").replace('aspect = "9:16"', f'aspect = "{aspect}"')
    if letterbox:
        text = text.replace('backend = "api"', 'backend = "api"\nletterbox = "2.39"')
    text = text.replace('path = ""', f"path = {json.dumps(str(film / exe))}")
    cfg.write_text(text, encoding="utf-8")
    (film / exe).write_bytes(b"")  # find_blender wants the configured file to exist; the runner is faked
    p = clay.clay_paths(film, sid)
    p.blend.parent.mkdir(parents=True, exist_ok=True)
    p.blend.write_bytes(b"BLENDER placeholder")
    (film / "03_blender" / "clay-values.json").write_text(json.dumps(SPEC), encoding="utf-8")
    return p


BLEND_KEY = "03_blender/shots/S04/S04.blend"


def _approved_render(film):
    """S04 rendered by a fake Blender and approved, on the record of its inputs (mira, and the .blend)."""
    from cast import write_cast

    write_cast(film, {"S04": ["mira"]})
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27))
    clay.approve_clay(film, "S04")
    return p


def test_a_changed_blend_names_the_right_action(film):
    _approved_cast(film)
    clay.clay_paths(film, "S04").blend.write_bytes(b"saved again")
    assert clay.clay_state(film, "S04") == "review"
    (line,) = clay.clay_review(film, "S04")
    assert f"{BLEND_KEY} changed since the approval; render the clay again with `story-shorts clay S04`" in line
    assert "identical render clears this" in line and "reviewer" not in line
    assert clay.blend_only_review(film, "S04")


@pytest.mark.ffmpeg
def test_a_re_render_that_matches_the_approved_clay_clears_a_changed_blend(film):
    p = _approved_render(film)
    p.blend.write_bytes(b"BLENDER saved again, other bytes")
    assert clay.clay_state(film, "S04") == "review"
    clay.run_clay(film, "S04", runner=_fake_blender(27))  # the same drawings
    assert clay.clay_state(film, "S04") == "approved" and clay.clay_review(film, "S04") == []
    assert _record(film, "S04")[BLEND_KEY] == hashlib.sha256(p.blend.read_bytes()).hexdigest()


@pytest.mark.ffmpeg
def test_a_re_render_clears_only_the_blend_not_a_changed_rule(film):
    from cast import edit_rule

    p = _approved_render(film)
    p.blend.write_bytes(b"BLENDER saved again, other bytes")
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    clay.run_clay(film, "S04", runner=_fake_blender(27))
    assert clay.clay_state(film, "S04") == "review"
    (line,) = clay.clay_review(film, "S04")
    assert f"Moving in {MD} changed" in line and not clay.blend_only_review(film, "S04")


@pytest.mark.ffmpeg
def test_a_re_render_that_differs_is_stale_and_keeps_the_blend_record(film):
    p = _approved_render(film)
    before = _record(film, "S04")
    p.blend.write_bytes(b"BLENDER saved again, other bytes")
    clay.run_clay(film, "S04", runner=_fake_blender(30, ground=200))
    assert clay.clay_state(film, "S04") == "stale" and _record(film, "S04") == before


def _tail(argv):
    tail = argv[argv.index("--") + 1:]
    return tail, lambda flag: tail[tail.index(flag) + 1]


def test_run_clay_builds_blender_call(film, monkeypatch):
    p = _setup_shot(film, "S04", aspect="16:9")
    seen = []

    def runner(argv, **kw):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(clay, "require_ffmpeg", lambda: None)
    with pytest.raises(ProjectError, match="clay render of S04 failed"):
        clay.run_clay(film, "S04", runner=runner)
    argv = seen[0]
    assert argv[0] == str(film / "blender-fake.exe")
    assert Path(argv[argv.index("-P") + 1]).name == "render_clay.py"
    assert Path(argv[argv.index("-P") + 1]).is_file()
    assert Path(argv[2]).resolve() == p.blend.resolve()
    tail, arg = _tail(argv)
    assert arg("--aspect") == "16:9" and arg("--res") == "720p"
    assert Path(arg("--values")).resolve() == (film / "03_blender" / "clay-values.json").resolve()
    assert Path(arg("--out")).is_absolute() and Path(arg("--out")).parent.resolve() == p.dir.resolve()
    assert "--ones" not in tail
    with pytest.raises(ProjectError):
        clay.run_clay(film, "S04", ones=True, runner=runner)
    assert "--ones" in seen[1]


def test_run_clay_refuses_before_blender(film, monkeypatch):
    monkeypatch.setattr(clay, "require_ffmpeg", lambda: None)
    called = []
    runner = lambda argv, **kw: called.append(argv)  # noqa: E731
    with pytest.raises(ProjectError, match="S04.blend not found"):
        clay.run_clay(film, "S04", runner=runner)
    _setup_shot(film, "S04")
    bad = {"background": 0.85, "rules": [{"match": "a*", "role": "hero", "grey": 0.12},
                                         {"match": "b*", "role": "chaser", "grey": 0.14}]}
    (film / "03_blender" / "clay-values.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ProjectError, match="hero.*chaser"):
        clay.run_clay(film, "S04", runner=runner)
    (film / "03_blender" / "clay-values.json").unlink()
    with pytest.raises(ProjectError, match="clay-values.json not found"):
        clay.run_clay(film, "S04", runner=runner)
    assert called == []


GUIDE = clay.GUIDE


def _fake_blender(frames: int, renderer="workbench", ground=217, claimed=None, measure=None, clay_kind=None):
    """A runner that does what render_clay.py does: grey PNG drawings and render.json in --out.
    `claimed` overrides the frame count written to render.json. `measure` (a dict) is written as measure.json,
    as render_clay.py does when it is given --measure-spec. `clay_kind` is written to render.json when given."""

    def runner(argv, **kw):
        tail, arg = _tail(argv)
        out = Path(arg("--out"))
        out.mkdir(parents=True, exist_ok=True)
        step = 1 if "--ones" in tail else 2
        size = media.frame_size(arg("--aspect"), arg("--res"))
        for local in range(1, frames + 1, step):
            im = Image.new("RGB", size, (ground,) * 3)
            im.paste((31, 31, 31), (size[0] // 4, size[1] // 4, size[0] // 2, size[1] // 2))
            im.save(out / f"clay_{local:04d}.png")
        info = {"renderer": renderer, "lighting": "studio", "frame_start": 1, "frame_end": frames,
                "frames": claimed or frames, "step": step}
        if clay_kind is not None:
            info["clay_kind"] = clay_kind
        (out / "render.json").write_text(json.dumps(info), encoding="utf-8")
        if measure is not None:
            (out / "measure.json").write_text(json.dumps(measure), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0)

    return runner


def _sample(h, depth=3.0):
    return {"visible": True, "behind": False, "box": [0.4, 0.2, 0.5, 0.2 + h], "h": h, "w": 0.1, "seen": 1.0,
            "depth_m": depth, "depth_near_m": depth - 0.1, "world": [0, depth, 0.5], "ext_m": [0.3, 0.3, 0.6],
            "box_source": "verts"}


def _measure(frames, mira_h=0.4, chaser_h=0.42):
    """What render_clay.py writes to measure.json for `frames` frames on twos: mira and chaser every drawing."""
    rows = [{"i": i, "frame": f, "t": (f - 1) / 24, "camera": "Camera",
             "chars": {"mira": _sample(mira_h), "chaser": _sample(chaser_h)}, "set": {}}
            for i, f in enumerate(range(1, frames + 1, 2))]
    return {"schema": 1, "frame_start": 1, "step": 2, "size": [720, 1280], "unit_scale": 1.0,
            "camera_names": ["Camera"], "drawings": rows, "set_objects": {},
            "characters": {n: {"instances": [n], "facing_source": None, "found_by": "collection",
                               "unmeasured": False} for n in ("mira", "chaser")}}


def _plan_sizes(film, ask=1.3):
    """shots.json with S04 listing mira and chaser, and a size ask between them."""
    from cast import write_cast

    write_cast(film, {"S04": ["mira", "chaser"]})
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    spec["shots"][0]["clay_checks"] = {"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": ask}]}
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")


def _guide_pixels(path):
    px = np.asarray(Image.open(path).convert("RGB"))
    return int(np.all(px == GUIDE, axis=-1).sum())


@pytest.mark.ffmpeg
def test_run_clay_records_a_colour_clay(film):
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, clay_kind="colour"))
    data = json.loads(p.json.read_text(encoding="utf-8"))
    assert data["clay_kind"] == "colour" and clay.clay_kind(data) == "colour"


def test_clay_kind_reads_old_and_odd_records_as_grey():
    for data in (None, {}, {"clay_kind": "grey"}, {"clay_kind": "plaid"}):
        assert clay.clay_kind(data) == "grey", data


@pytest.mark.ffmpeg
def test_grey_clay_approved_before_this_change_stays_approved(film):
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27))
    clay.approve_clay(film, "S04")
    record = json.loads(p.json.read_text(encoding="utf-8"))
    del record["clay_kind"]  # as a clay.json written before clay_kind existed
    p.json.write_text(json.dumps(record), encoding="utf-8")
    assert clay.clay_state(film, "S04") == "approved"
    clay.run_clay(film, "S04", runner=_fake_blender(27))  # identical pixels
    assert clay.clay_state(film, "S04") == "approved"
    assert json.loads(p.json.read_text(encoding="utf-8"))["clay_kind"] == "grey"


@pytest.mark.ffmpeg
def test_run_clay_with_fake_frames(film, monkeypatch, capsys):
    p = _setup_shot(film, "S04", aspect="16:9", letterbox=True)
    (p.dir / "frames").mkdir(parents=True)
    (p.dir / "frames" / "clay_0099.png").write_bytes(b"left from a longer render")
    mp4 = clay.run_clay(film, "S04", runner=_fake_blender(27))
    assert mp4 == p.mp4
    data = json.loads(p.json.read_text(encoding="utf-8"))
    assert data == {"shot": "S04", "real_s": 1.125, "padded_s": 2, "fps": 24, "frames": 27,
                    "renderer": "workbench", "lighting": "studio", "clay_kind": "grey",
                    "sha256": hashlib.sha256(mp4.read_bytes()).hexdigest()}
    assert media.clip_frames(mp4) == 48 and media.clip_size(mp4) == (1280, 720)
    assert media.whole_seconds(mp4) == 2
    assert not (p.dir / "frames" / "clay_0099.png").exists()
    assert len(list((p.dir / "frames").glob("clay_*.png"))) == 14
    assert sorted(f.name for f in p.dir.glob("*.mp4")) == ["S04_clay.mp4"]  # no temporary encodes left
    # letterbox guides on the sheet only, never in the mp4
    assert _guide_pixels(p.sheet) > 0
    frame = media.frame_at(mp4, film / "f.png", 0.5)
    rgb = np.asarray(Image.open(frame).convert("RGB"), dtype=int)
    assert np.abs(rgb[..., 0] - rgb[..., 1]).max() < 8 and np.abs(rgb[..., 1] - rgb[..., 2]).max() < 8
    # identical pixels re-rendered stay approved; new pixels go stale
    clay.approve_clay(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27))
    assert clay.clay_state(film, "S04") == "approved"
    clay.run_clay(film, "S04", runner=_fake_blender(30, ground=200))
    assert clay.clay_state(film, "S04") == "stale"
    assert json.loads(p.json.read_text(encoding="utf-8"))["real_s"] == 1.25


@pytest.mark.ffmpeg
def test_failed_encode_keeps_approved_clay(film, monkeypatch):
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(24))
    clay.approve_clay(film, "S04")
    before = p.mp4.read_bytes()
    with pytest.raises(ProjectError, match="encoded to 24 frames, not 48"):
        clay.run_clay(film, "S04", runner=_fake_blender(24, ground=200, claimed=48))

    def broken_pad(src, out):
        Path(out).write_bytes(b"half an mp4")
        raise ProjectError("ffmpeg failed: disk full")

    monkeypatch.setattr(clay, "pad_to_whole_seconds", broken_pad)
    with pytest.raises(ProjectError, match="disk full"):
        clay.run_clay(film, "S04", runner=_fake_blender(24, ground=200))
    assert p.mp4.read_bytes() == before and clay.clay_state(film, "S04") == "approved"
    assert sorted(f.name for f in p.dir.glob("*.mp4")) == ["S04_clay.mp4"]


@pytest.mark.ffmpeg
def test_run_clay_on_ones_without_letterbox(film):
    p = _setup_shot(film, "S02")
    clay.run_clay(film, "S02", ones=True, runner=_fake_blender(30, renderer="eevee"))
    data = json.loads(p.json.read_text(encoding="utf-8"))
    assert data["renderer"] == "eevee" and data["frames"] == 30 and data["padded_s"] == 2
    assert media.clip_size(p.mp4) == (720, 1280)
    assert len(list((p.dir / "frames").glob("clay_*.png"))) == 30
    assert _guide_pixels(p.sheet) == 0


def test_clay_cli(film, monkeypatch, capsys):
    seen = {}

    def fake(root, sid, *, ones=False, runner=None):
        seen.update(sid=sid, ones=ones)
        return _fake_render(root, sid, b"x").mp4

    monkeypatch.setattr(clay, "run_clay", fake)
    monkeypatch.chdir(film)
    assert main(["clay", "S04", "--ones"]) == 0
    out = capsys.readouterr().out
    assert seen == {"sid": "S04", "ones": True}
    assert "S04_clay.mp4" in out and "story-shorts approve S04:clay" in out


# ---------------------------------------------------------------- stills

def _fake_stills(frames=168, moves=True, code=0, write=True, first=1):
    """A runner that does what render_clay.py --stills does: two PNGs and stills.json in --out."""

    def runner(argv, **kw):
        tail, arg = _tail(argv)
        if code != 0 or not write:
            return subprocess.CompletedProcess(argv, code)
        out = Path(arg("--out"))
        out.mkdir(parents=True, exist_ok=True)
        sid = arg("--stills")
        size = media.frame_size(arg("--aspect"), arg("--res"))
        for name, grey in (("first", 200), ("last", 100)):
            Image.new("RGB", size, (grey,) * 3).save(out / f"{sid}_{name}.png")
        info = {"shot": sid, "renderer": "workbench", "lighting": "studio", "clay_kind": "grey",
                "frames": [first, frames], "camera": "Camera", "camera_moves": moves,
                "camera_at": [[0.0, -10.0, 1.6], [1.5 if moves else 0.0, -10.0, 1.6]]}
        (out / "stills.json").write_text(json.dumps(info), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0)

    return runner


def test_stills_paths(film):
    p = clay.stills_paths(film, "S05")
    shot = film / "03_blender" / "shots" / "S05"
    assert p.dir == shot / "stills"
    assert p.first == shot / "stills" / "S05_first.png"
    assert p.last == shot / "stills" / "S05_last.png"
    assert p.json == shot / "stills" / "stills.json"
    with pytest.raises(ProjectError, match="shot id"):
        clay.stills_paths(film, "../S05")


def test_run_stills_builds_blender_call(film):
    p = _setup_shot(film, "S05", aspect="16:9")
    seen = []

    def runner(argv, **kw):
        seen.append(argv)
        return _fake_stills()(argv, **kw)

    clay.run_stills(film, "S05", runner=runner)
    argv = seen[0]
    assert Path(argv[argv.index("-P") + 1]).name == "render_clay.py"
    assert Path(argv[2]).resolve() == p.blend.resolve()
    tail, arg = _tail(argv)
    assert arg("--stills") == "S05" and arg("--aspect") == "16:9" and arg("--res") == "720p"
    assert Path(arg("--values")).resolve() == (film / "03_blender" / "clay-values.json").resolve()
    out = Path(arg("--out"))
    assert out.is_absolute() and out.resolve() == (p.dir.parent / "stills").resolve()
    assert "--ones" not in tail and "--measure-spec" not in tail


def test_run_stills_refuses_before_blender(film):
    called = []
    runner = lambda argv, **kw: called.append(argv)  # noqa: E731
    with pytest.raises(ProjectError, match="S05.blend not found.*camera-only blocking"):
        clay.run_stills(film, "S05", runner=runner)
    _setup_shot(film, "S05")
    bad = {"background": 0.85, "rules": [{"match": "a*", "role": "hero", "grey": 0.12},
                                         {"match": "b*", "role": "chaser", "grey": 0.14}]}
    (film / "03_blender" / "clay-values.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ProjectError, match="hero.*chaser"):
        clay.run_stills(film, "S05", runner=runner)
    (film / "03_blender" / "clay-values.json").unlink()
    with pytest.raises(ProjectError, match="clay-values.json not found"):
        clay.run_stills(film, "S05", runner=runner)
    assert called == []


def test_run_stills_writes_two_stills_and_nothing_else(film, monkeypatch):
    def boom():
        raise AssertionError("stills never need ffmpeg")

    monkeypatch.setattr(clay, "require_ffmpeg", boom)
    p = _setup_shot(film, "S05")
    got = clay.run_stills(film, "S05", runner=_fake_stills())
    assert got.first.is_file() and got.last.is_file()
    assert json.loads(got.json.read_text(encoding="utf-8"))["shot"] == "S05"
    assert not (p.dir.parent / "clay").exists()
    assert not (film / "qc" / "clay" / "S05.json").exists()
    assert not list(film.rglob("measure-spec.json"))


@pytest.mark.ffmpeg
def test_stills_leave_an_approved_clay_alone(film):
    p = _approved_render(film)
    clay_dir = p.dir
    before = {f.relative_to(clay_dir): f.read_bytes() for f in clay_dir.rglob("*") if f.is_file()}
    clay.run_stills(film, "S04", runner=_fake_stills())
    after = {f.relative_to(clay_dir): f.read_bytes() for f in clay_dir.rglob("*") if f.is_file()}
    assert before == after and clay.clay_state(film, "S04") == "approved"


def test_stills_alone_are_never_a_clay(film):
    _setup_shot(film, "S05")
    clay.run_stills(film, "S05", runner=_fake_stills())
    assert clay.clay_state(film, "S05") == "missing"
    assert clay.stale_clay(film) == [] and clay.review_clay(film) == [] and clay._shot_dirs(film) == []
    with pytest.raises(ProjectError, match="only stills"):
        clay.approve_clay(film, "S05")
    with pytest.raises(ProjectError, match="has no clay yet"):
        clay.approve_clay(film, "S06")


def test_a_failed_stills_render_leaves_no_old_stills(film):
    _setup_shot(film, "S05")
    got = clay.run_stills(film, "S05", runner=_fake_stills())
    with pytest.raises(ProjectError, match="stills render of S05 failed"):
        clay.run_stills(film, "S05", runner=_fake_stills(code=1))
    assert not got.first.exists() and not got.last.exists() and not got.json.exists()
    clay.run_stills(film, "S05", runner=_fake_stills())
    with pytest.raises(ProjectError, match="wrote no stills"):
        clay.run_stills(film, "S05", runner=_fake_stills(write=False))
    assert not got.first.exists()


def _shots_row(film, dur):
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": [{"id": "S05", "dur": dur}]}),
                                                    encoding="utf-8")


def _stills_cli(film, monkeypatch, capsys, *, moves=True, frames=168, first=1):
    def fake(root, sid, *, runner=None):
        paths = clay.stills_paths(root, sid)
        _fake_stills(frames, moves, first=first)(["x", "--", "--out", str(paths.dir), "--aspect", "9:16", "--res", "720p",
                                     "--stills", sid])
        return paths

    monkeypatch.setattr(clay, "run_stills", fake)
    monkeypatch.chdir(film)
    assert main(["clay", "S05", "--stills"]) == 0
    return capsys.readouterr().out


def test_stills_cli_output_and_warning(film, monkeypatch, capsys):
    out = _stills_cli(film, monkeypatch, capsys)
    assert out.splitlines() == [
        "Stills S05: frame 1 and frame 168 of the shot camera, 720 x 1280 (workbench, studio lighting)",
        "  03_blender/shots/S05/stills/S05_first.png",
        "  03_blender/shots/S05/stills/S05_last.png",
        "The camera moves between the two frames: (0.0, -10.0, 1.6) at frame 1, (1.5, -10.0, 1.6) at frame 168.",
        "These are not a clay: nothing is measured or approved, and `story-shorts shot` never reads them. "
        "Attach them to the frame jobs (camera skill, \"Frames from the shot camera\")."]
    assert "story-shorts approve" not in out
    out = _stills_cli(film, monkeypatch, capsys, moves=False)
    assert ("The camera is the same at frame 1 and frame 168, so the two stills match. "
            "If the shot should move the camera, key the move in the .blend and render again.") in out.splitlines()
    assert "warn" not in out
    assert "story-shorts approve" not in out


def test_stills_cli_warns_when_the_length_is_not_the_shot(film, monkeypatch, capsys):
    _shots_row(film, "8s")
    out = _stills_cli(film, monkeypatch, capsys, frames=250)
    assert ("warn  S05: the blocking runs frames 1 to 250 (250 frames); the shot is 8 s, 192 frames; the last "
            "still is not the frame the restyle model will hold. Set frame_end to 192 and render again.") in out.splitlines()
    assert "warn" not in _stills_cli(film, monkeypatch, capsys, frames=192)
    (film / "05_prompts" / "shots.json").unlink()
    assert "warn" not in _stills_cli(film, monkeypatch, capsys, frames=250)


def test_stills_cli_length_advice_counts_from_the_first_frame(film, monkeypatch, capsys):
    _shots_row(film, "8s")
    out = _stills_cli(film, monkeypatch, capsys, frames=250, first=0)
    assert "the blocking runs frames 0 to 250 (251 frames)" in out and "Set frame_end to 191 and render again." in out
    assert "warn" not in _stills_cli(film, monkeypatch, capsys, frames=191, first=0)


def test_stills_cli_reads_a_fractional_dur_and_survives_a_bad_shots_json(film, monkeypatch, capsys):
    _shots_row(film, "5.5s")
    out = _stills_cli(film, monkeypatch, capsys, frames=250)
    assert ("warn  S05: the blocking runs frames 1 to 250 (250 frames); the shot is 5.5 s, 132 frames; the last "
            "still is not the frame the restyle model will hold. Set frame_end to 132 and render again.") in out.splitlines()
    assert "warn" not in _stills_cli(film, monkeypatch, capsys, frames=132)
    (film / "05_prompts" / "shots.json").write_text("{not json", encoding="utf-8")
    out = _stills_cli(film, monkeypatch, capsys, frames=250)
    assert out.startswith("Stills S05:") and "the shot is" not in out


def test_stills_with_ones_is_refused(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["clay", "S05", "--stills", "--ones"]) == 2
    assert "--ones" in capsys.readouterr().err


def test_clay_help_lists_stills(capsys):
    try:
        main(["clay", "--help"])
    except SystemExit:
        pass
    assert "--stills" in capsys.readouterr().out


# ---------------------------------------------------------------- live Blender

def _have_blender():
    try:
        bl.find_blender(None)
        return True
    except ProjectError:
        return False


BUILD = """
import math, sys, bpy
out, dof, stray, move = sys.argv[sys.argv.index('--') + 1:]
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
sc = bpy.context.scene
def cube(name, x):
    bpy.ops.mesh.primitive_cube_add(size=0.9, location=(x, 0, 0), rotation=(math.radians(25), 0, math.radians(35)))
    bpy.context.object.name = name
    return bpy.context.object
cube('CubeA', -0.9)
b = cube('CubeB', 0.9)
b.keyframe_insert('location', frame=1)
b.location.z = 0.5
b.keyframe_insert('location', frame=30)
if stray == '1':
    cube('Stray', 0.0)
fuzz = bpy.data.objects.new('Fuzz', bpy.data.hair_curves.new('Fuzz'))
sc.collection.objects.link(fuzz)
cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam'))
sc.collection.objects.link(cam)
cam.location = (0, -10, 0)
cam.rotation_euler = (math.radians(90), 0, 0)
cam.data.type = 'ORTHO'
cam.data.ortho_scale = 6
cam.data.dof.use_dof = dof == '1'
cam.data.dof.focus_distance = 10
sc.camera = cam
if move == '1':
    cam.keyframe_insert('location', frame=1)
    cam.location.x = 1.5
    cam.keyframe_insert('location', frame=30)
sc.frame_start, sc.frame_end = 1, 30
bpy.ops.wm.save_as_mainfile(filepath=out)
"""

LIVE_SPEC = {"background": 0.85, "rules": [{"match": "cubea*", "role": "hero", "grey": 0.12},
                                           {"match": "cubeb*", "role": "rock", "grey": 0.45}]}
FLAT_SPEC = {**LIVE_SPEC, "lighting": "flat"}


def _build_live_shot(film, sid, *, dof=False, stray=False, spec=FLAT_SPEC, move=False):
    p = clay.clay_paths(film, sid)
    p.blend.parent.mkdir(parents=True, exist_ok=True)
    script = film / "build_two_cubes.py"
    script.write_text(BUILD, encoding="utf-8")
    assert bl.run_blender(film, script, None, [p.blend, "1" if dof else "0", "1" if stray else "0", "1" if move else "0"]) == 0
    (film / "03_blender" / "clay-values.json").write_text(json.dumps(spec), encoding="utf-8")
    return p


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("dof, renderer", [(False, "workbench"), (True, "eevee")])
def test_render_clay_live(film, dof, renderer):
    """Flat lighting: the grey you set is the grey in the pixels."""
    p = _build_live_shot(film, "S01", dof=dof)
    mp4 = clay.run_clay(film, "S01")
    data = json.loads(p.json.read_text(encoding="utf-8"))
    assert data["renderer"] == renderer and data["lighting"] == "flat" and data["clay_kind"] == "grey"
    assert data["frames"] == 30 and data["real_s"] == 1.25
    assert data["padded_s"] == 2 and media.whole_seconds(mp4) == 2
    assert media.clip_frames(mp4) == 48 and media.clip_size(mp4) == (720, 1280)
    assert p.sheet.is_file()
    drawings = sorted((p.dir / "frames").glob("clay_*.png"))
    assert [d.name for d in drawings[:3]] == ["clay_0001.png", "clay_0003.png", "clay_0005.png"]
    assert len(drawings) == 15
    # the grey you set is the grey in the pixels (Standard view transform, flat lighting)
    im = Image.open(drawings[0]).convert("L")
    assert abs(im.getpixel((168, 640)) - round(0.12 * 255)) <= 2  # CubeA
    assert abs(im.getpixel((552, 640)) - round(0.45 * 255)) <= 2  # CubeB
    assert abs(im.getpixel((360, 100)) - round(0.85 * 255)) <= 2  # background


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("dof, renderer", [(False, "workbench"), (True, "eevee")])
def test_render_clay_live_studio(film, dof, renderer):
    """Studio lighting (the default) shades each element around its base grey: a darker base still renders
    darker, each element shows more than one value, and the background stays its grey."""
    p = _build_live_shot(film, "S01", dof=dof, spec=LIVE_SPEC)
    clay.run_clay(film, "S01")
    data = json.loads(p.json.read_text(encoding="utf-8"))
    assert data["renderer"] == renderer and data["lighting"] == "studio" and data["padded_s"] == 2
    px = np.asarray(Image.open(p.dir / "frames" / "clay_0001.png").convert("L"), dtype=int)
    background = round(0.85 * 255)
    assert abs(px[100, 360] - background) <= 3
    element = np.abs(px - background) > 6
    a, b = px[:, :360][element[:, :360]], px[:, 360:][element[:, 360:]]
    assert a.size > 5000 and b.size > 5000
    assert a.mean() < b.mean()  # CubeA's base (0.12) is darker than CubeB's (0.45)
    assert np.percentile(a, 95) - np.percentile(a, 5) > 8 and np.percentile(b, 95) - np.percentile(b, 5) > 15


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_render_clay_live_refuses_unmapped(film, capfd):
    p = _build_live_shot(film, "S01", stray=True)
    with pytest.raises(ProjectError, match="clay render of S01 failed"):
        clay.run_clay(film, "S01")
    err = capfd.readouterr().err
    assert "Stray" in err and "no clay rule for 1 object(s)" in err and "no clay grey" not in err
    assert not p.mp4.exists() and not list((p.dir / "frames").glob("clay_*.png"))


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("move", [True, False], ids=["moving", "static"])
def test_render_stills_live(film, move):
    """Two 720p stills in the clay look; CubeB moves in the scene, so only CubeA's side (the left) is compared."""
    p = _build_live_shot(film, "S01", spec=LIVE_SPEC, move=move)
    s = clay.run_stills(film, "S01")
    info = json.loads(s.json.read_text(encoding="utf-8"))
    assert info["shot"] == "S01" and info["frames"] == [1, 30] and info["camera_moves"] is move
    assert info["renderer"] == "workbench" and info["lighting"] == "studio"
    first, last = (np.asarray(Image.open(f).convert("L"), dtype=int) for f in (s.first, s.last))
    assert first.shape == (1280, 720) and last.shape == (1280, 720)
    if move:
        assert abs(info["camera_at"][1][0] - info["camera_at"][0][0] - 1.5) < 1e-3
        assert np.abs(first[:, :300] - last[:, :300]).sum() > 0
    else:
        assert info["camera_at"][0] == info["camera_at"][1]
        assert (first[:, :300] == last[:, :300]).all()
    assert not (p.dir).exists()


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_stills_are_the_clay_drawings(film):
    """The same look as the clay, and frame_end is the last drawn frame: pixel for pixel."""
    p = _build_live_shot(film, "S01", spec=LIVE_SPEC, move=True)
    s = clay.run_stills(film, "S01")
    clay.run_clay(film, "S01", ones=True)
    for still, drawing in ((s.first, "clay_0001.png"), (s.last, "clay_0030.png")):
        assert (np.asarray(Image.open(still).convert("RGB")) ==
                np.asarray(Image.open(p.frames / drawing).convert("RGB"))).all()


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_render_stills_live_refuses_unmapped(film, capfd):
    _build_live_shot(film, "S01", stray=True)
    with pytest.raises(ProjectError, match="stills render of S01 failed"):
        clay.run_stills(film, "S01")
    err = capfd.readouterr().err
    assert "Stray" in err and "no clay rule for 1 object(s)" in err
    assert not list(clay.stills_paths(film, "S01").dir.glob("*.png"))


BUILD_INSTANCES = """
import math, sys, bpy
out, dof, linked, mixed = sys.argv[sys.argv.index('--') + 1:]
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
sc = bpy.context.scene
props = bpy.data.collections.new('PropSet')
if linked == '1':
    sc.collection.children.link(props)
def cube(name, x, z):
    bpy.ops.mesh.primitive_cube_add(size=0.9, location=(x, 0, z), rotation=(math.radians(25), 0, math.radians(35)))
    o = bpy.context.object
    o.name = name
    for c in list(o.users_collection):
        c.objects.unlink(o)
    props.objects.link(o)
cube('prop_a', 0.0, 0.0)
if mixed == '1':
    cube('prop_b', 0.0, 1.5)
for name, x in (('inst_a', -0.9), ('inst_b', 0.9)):
    e = bpy.data.objects.new(name, None)
    e.instance_type = 'COLLECTION'
    e.instance_collection = props
    e.location = (x, 0, 0)
    sc.collection.objects.link(e)
cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam'))
sc.collection.objects.link(cam)
cam.location = (0, -10, 0)
cam.rotation_euler = (math.radians(90), 0, 0)
cam.data.type = 'ORTHO'
cam.data.ortho_scale = 6
cam.data.dof.use_dof = dof == '1'
cam.data.dof.focus_distance = 10
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 30
bpy.ops.wm.save_as_mainfile(filepath=out)
"""

INSTANCE_SPEC = {"background": 0.85, "lighting": "flat",
                 "rules": [{"match": "prop_*", "role": "prop", "grey": 0.45}]}


def _build_instance_shot(film, sid, *, dof=False, linked=False, mixed=False, spec=INSTANCE_SPEC):
    p = clay.clay_paths(film, sid)
    p.blend.parent.mkdir(parents=True, exist_ok=True)
    script = film / "build_instances.py"
    script.write_text(BUILD_INSTANCES, encoding="utf-8")
    args = [p.blend, "1" if dof else "0", "1" if linked else "0", "1" if mixed else "0"]
    assert bl.run_blender(film, script, None, args) == 0
    (film / "03_blender" / "clay-values.json").write_text(json.dumps(spec), encoding="utf-8")
    return p


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("dof", [False, True], ids=["workbench", "eevee"])
@pytest.mark.parametrize("linked", [False, True], ids=["unlinked", "linked"])
def test_render_clay_live_draws_instanced_objects_in_their_own_value(film, dof, linked):
    """An object a collection instance draws takes its own rule's value, not the instancing empty's white."""
    p = _build_instance_shot(film, "S01", dof=dof, linked=linked)
    clay.run_clay(film, "S01")
    im = Image.open(p.dir / "frames" / "clay_0001.png").convert("L")
    want = round(0.45 * 255)
    assert abs(im.getpixel((168, 640)) - want) <= 2  # inst_a
    assert abs(im.getpixel((552, 640)) - want) <= 2  # inst_b
    if linked:
        assert abs(im.getpixel((360, 640)) - want) <= 2  # the collection's own objects, drawn where they stand
    assert abs(im.getpixel((360, 100)) - round(0.85 * 255)) <= 2  # background


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_render_clay_live_refuses_a_mixed_instance(film, capfd):
    spec = {"background": 0.85, "lighting": "flat", "rules": [
        {"match": "prop_a*", "role": "a", "grey": 0.6}, {"match": "prop_b*", "role": "b", "grey": 0.2}]}
    p = _build_instance_shot(film, "S01", mixed=True, spec=spec)
    with pytest.raises(ProjectError, match="clay render of S01 failed"):
        clay.run_clay(film, "S01")
    err = capfd.readouterr().err
    assert "inst_a instances objects with different clay values" in err and "append_collection" in err
    assert "no clay rule" not in err
    assert not p.mp4.exists() and not list((p.dir / "frames").glob("clay_*.png"))


TRAPS = """
import json, math, sys, bpy
out, values, report = sys.argv[sys.argv.index('--') + 1:]
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
sc = bpy.context.scene
bpy.ops.mesh.primitive_cube_add(size=0.9, location=(-0.9, 0, 0))
furry = bpy.context.object
furry.name = 'CubeA'
furry.modifiers.new('Fur', 'PARTICLE_SYSTEM')
furry.particle_systems[0].settings.type = 'HAIR'
bpy.ops.mesh.primitive_cube_add(size=0.9, location=(0.9, 0, 0))
late = bpy.context.object
late.name = 'Late'  # hidden from render at the saved frame, keyed visible from frame 10
late.hide_render = True
late.keyframe_insert('hide_render', frame=1)
late.hide_render = False
late.keyframe_insert('hide_render', frame=10)
cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam'))
sc.collection.objects.link(cam)
cam.location, cam.rotation_euler = (0, -10, 0), (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 30
sc.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=out)
from story_shorts import clay_values
from story_shorts.blender_lib import scene as ss
missing = ss.apply_clay(sc, clay_values.load(values))
json.dump({"missing": missing, "frame": sc.frame_current, "late_grey": list(late.color)[:3],
           "furry_colour": list(furry.color)[:3], "kind": sc.get(ss.CLAY_KIND_KEY),
           "fur_renders": [m.show_render for m in furry.modifiers if m.type == 'PARTICLE_SYSTEM']},
          open(report, 'w'))
"""


def _f32(values):
    return [float(np.float32(v)) for v in values]  # Blender stores colours as float32


def _run_traps(film, spec):
    values = film / "values.json"
    values.write_text(json.dumps(spec), encoding="utf-8")
    script, report = film / "traps.py", film / "report.json"
    script.write_text(TRAPS, encoding="utf-8")
    assert bl.run_blender(film, script, None, [film / "traps.blend", values, report]) == 0
    return json.loads(report.read_text(encoding="utf-8"))


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("late_rule", [False, True])
def test_apply_clay_covers_keyed_visibility_and_particle_hair(film, late_rule):
    """An object hidden from render at the saved frame but keyed visible later is greyed (or reported), and
    particle hair is hidden from render, like hair curves."""
    rules = [{"match": "cubea*", "role": "hero", "grey": 0.12}]
    if late_rule:
        rules.append({"match": "late*", "role": "rock", "grey": 0.45})
    got = _run_traps(film, {"background": 0.85, "lighting": "flat", "rules": rules})
    assert got["frame"] == 1  # the scene is left on the frame it was on
    assert got["fur_renders"] == [False]
    assert got["kind"] == "grey"
    # the grey path sets the same float three times, as before the colour clay
    assert got["furry_colour"] == _f32([clay_values.linear(0.12)] * 3)
    if late_rule:
        assert got["missing"] == []
        assert got["late_grey"] == _f32([clay_values.linear(0.45)] * 3)
    else:
        assert got["missing"] == ["Late"]


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_apply_clay_takes_colour_rules(film):
    got = _run_traps(film, {"background": 0.70, "lighting": "flat", "rules": [
        {"match": "cubea*", "role": "hero", "colour": "red"},
        {"match": "late*", "role": "rock", "colour": "green"}]})
    assert got["missing"] == []
    assert got["late_grey"] == pytest.approx(clay_values.linear_rgb(clay_values.PALETTE["green"]), abs=1e-4)
    assert got["furry_colour"] == pytest.approx(clay_values.linear_rgb(clay_values.PALETTE["red"]), abs=1e-4)
    assert got["kind"] == "colour"


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_apply_clay_kind_is_colour_when_no_object_took_a_colour_rule(film):
    """The kind is the values file's: a colour film's set-only shot is colour clay, as the film's restyle sentence
    says, so the restyle check stays quiet on it after its render as before."""
    spec = {"background": 0.85, "lighting": "flat", "rules": [
        {"match": "cubea*", "role": "hero", "grey": 0.12},
        {"match": "late*", "role": "rock", "grey": 0.45},
        {"match": "nothing_*", "role": "x", "colour": "red"}]}
    assert clay_values.is_colour_film(spec)
    got = _run_traps(film, spec)
    assert got["missing"] == []
    assert got["furry_colour"] == _f32([clay_values.linear(0.12)] * 3)  # no object took the colour rule
    assert got["kind"] == "colour"


INSTANCES = """
import json, math, sys, bpy
out, values, report, linked, nested = sys.argv[sys.argv.index('--') + 1:]
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
sc = bpy.context.scene
def cube(name, z, coll):
    bpy.ops.mesh.primitive_cube_add(size=0.9, location=(0, 0, z))
    o = bpy.context.object
    o.name = name
    for c in list(o.users_collection):
        c.objects.unlink(o)
    coll.objects.link(o)
def empty(name, coll, target):
    e = bpy.data.objects.new(name, None)
    e.instance_type = 'COLLECTION'
    e.instance_collection = target
    coll.objects.link(e)
trees = bpy.data.collections.new('Trees')
cube('prop_tree', 0.0, trees)
cube('prop_rock', 1.5, trees)
if linked == '1':
    sc.collection.children.link(trees)
if nested == '1':
    outer = bpy.data.collections.new('Outer')
    cube('prop_bush', 3.0, outer)
    empty('inner_inst', outer, trees)
    empty('outer_inst', sc.collection, outer)
else:
    empty('inst_0', sc.collection, trees)
    empty('inst_1', sc.collection, trees)
cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam'))
sc.collection.objects.link(cam)
cam.location, cam.rotation_euler = (0, -10, 0.75), (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start = sc.frame_end = 1
bpy.ops.wm.save_as_mainfile(filepath=out)
from story_shorts import clay_values
from story_shorts.blender_lib import scene as ss
try:
    missing = ss.apply_clay(sc, clay_values.load(values))
    error = None
except ss.ClayError as e:
    missing, error = None, str(e)
json.dump({"missing": missing, "error": error,
           "colours": {o.name: list(o.color)[:3] for o in sc.objects if o.type == 'EMPTY'}},
          open(report, 'w'))
"""


def _run_instances(film, spec, *, linked=False, nested=False):
    values = film / "values.json"
    values.write_text(json.dumps(spec), encoding="utf-8")
    script, report = film / "instances.py", film / "report.json"
    script.write_text(INSTANCES, encoding="utf-8")
    args = [film / "instances.blend", values, report, "1" if linked else "0", "1" if nested else "0"]
    assert bl.run_blender(film, script, None, args) == 0
    return json.loads(report.read_text(encoding="utf-8"))


def _prop_spec(*rules):
    return {"background": 0.85, "lighting": "flat",
            "rules": [{"match": m, "role": "r%d" % i, "grey": g} for i, (m, g) in enumerate(rules)]}


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("linked", [False, True], ids=["source_unlinked", "source_linked"])
def test_apply_clay_gives_an_instancing_empty_the_value_of_what_it_draws(film, linked):
    """Workbench and EEVEE draw an instanced object in its instancer's colour, so the empty takes the value."""
    got = _run_instances(film, _prop_spec(("prop_*", 0.6)), linked=linked)
    assert got["error"] is None and got["missing"] == []
    grey = _f32([clay_values.linear(0.6)] * 3)
    assert got["colours"] == {"inst_0": grey, "inst_1": grey}


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_apply_clay_gives_an_instancing_empty_a_colour(film):
    spec = {"background": 0.70, "lighting": "flat", "rules": [{"match": "prop_*", "role": "prop", "colour": "red"}]}
    got = _run_instances(film, spec)
    assert got["error"] is None
    for name in ("inst_0", "inst_1"):
        assert got["colours"][name] == pytest.approx(clay_values.linear_rgb(clay_values.PALETTE["red"]), abs=1e-4)


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_apply_clay_refuses_an_instance_whose_objects_differ(film):
    got = _run_instances(film, _prop_spec(("prop_tree*", 0.6), ("prop_rock*", 0.2)))
    assert got["missing"] is None
    for want in ("inst_0 instances objects with different clay values", "inst_1 instances", "prop_tree grey 0.6",
                 "prop_rock grey 0.2", "append the collection (append_collection)"):
        assert want in got["error"]


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_apply_clay_reads_a_nested_instance_through_to_its_outer_empty(film):
    mixed = _run_instances(film, _prop_spec(("prop_tree*", 0.6), ("prop_bush*", 0.2), ("prop_rock*", 0.6)),
                           nested=True)
    assert "outer_inst instances objects with different clay values" in mixed["error"]
    same = _run_instances(film, _prop_spec(("prop_*", 0.6)), nested=True)
    assert same["error"] is None
    assert same["colours"]["outer_inst"] == _f32([clay_values.linear(0.6)] * 3)


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_apply_clay_reports_missing_rules_before_mixed_instances(film):
    """Guards the order of the two errors: a missing rule is reported first, and the mixed-value refusal waits
    for the next run (this holds before the fix too)."""
    got = _run_instances(film, _prop_spec(("prop_tree*", 0.6)))
    assert got["missing"] == ["prop_rock"] and got["error"] is None


LIVE_COLOUR_SPEC = {"background": 0.70, "lighting": "flat", "rules": [
    {"match": "cubea*", "role": "hero", "colour": "red"},
    {"match": "cubeb*", "role": "rock", "colour": "green"}]}


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("dof", [False, True], ids=["workbench", "eevee"])
def test_render_clay_live_colour(film, dof):
    """Flat lighting: the colour you name is the colour in the pixels, and its brightness is the rule's."""
    assert clay_values.check_spec(LIVE_COLOUR_SPEC) == []
    p = _build_live_shot(film, "S01", dof=dof, spec=LIVE_COLOUR_SPEC)
    clay.run_clay(film, "S01")
    render = json.loads((p.dir / "frames" / "render.json").read_text(encoding="utf-8"))
    assert render["clay_kind"] == "colour"
    assert json.loads(p.json.read_text(encoding="utf-8"))["clay_kind"] == "colour"
    im = Image.open(p.dir / "frames" / "clay_0001.png").convert("RGB")
    grey = im.convert("L")
    for xy, name in (((168, 640), "red"), ((552, 640), "green")):
        want = clay_values.PALETTE[name]
        assert all(abs(got - round(255 * c)) <= 3 for got, c in zip(im.getpixel(xy), want)), name
        assert abs(grey.getpixel(xy) - round(clay_values.luma(want) * 255)) <= 2, name
    assert all(abs(c - round(0.70 * 255)) <= 2 for c in im.getpixel((360, 100)))


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("dof", [False, True], ids=["workbench", "eevee"])
def test_render_clay_live_studio_colour(film, dof):
    """Studio lighting keeps the luma order of two coloured elements, and the background stays its grey."""
    spec = {"background": 0.55, "rules": [{"match": "cubea*", "role": "hero", "colour": "blue"},
                                          {"match": "cubeb*", "role": "rock", "colour": "yellow"}]}
    p = _build_live_shot(film, "S01", dof=dof, spec=spec)
    clay.run_clay(film, "S01")
    render = json.loads((p.dir / "frames" / "render.json").read_text(encoding="utf-8"))
    assert render["clay_kind"] == "colour"
    px = np.asarray(Image.open(p.dir / "frames" / "clay_0001.png").convert("L"), dtype=int)
    background = round(0.55 * 255)
    assert abs(px[100, 360] - background) <= 3
    element = np.abs(px - background) > 6
    a, b = px[:, :360][element[:, :360]], px[:, 360:][element[:, 360:]]
    assert a.size > 5000 and b.size > 5000
    assert a.mean() < b.mean()  # blue is darker than yellow


BUILD_SWATCHES = """
import math, sys, bpy
out, dof, names = sys.argv[sys.argv.index('--') + 1:]
names = names.split(',')
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
sc = bpy.context.scene
step = 1.2
for i, name in enumerate(names):
    x = (i - (len(names) - 1) / 2) * step
    bpy.ops.mesh.primitive_cube_add(size=0.9, location=(x, 0, 0), rotation=(math.radians(25), 0, math.radians(35)))
    bpy.context.object.name = 'swatch_' + name
cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam'))
sc.collection.objects.link(cam)
cam.location = (0, -10, 0)
cam.rotation_euler = (math.radians(90), 0, 0)
cam.data.type = 'ORTHO'
cam.data.ortho_scale = (len(names) * step + 0.4) * 1280 / 720  # the frame is 720 wide, ortho_scale spans its long side
cam.data.dof.use_dof = dof == '1'
cam.data.dof.focus_distance = 10
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 1
bpy.ops.wm.save_as_mainfile(filepath=out)
"""


def _build_swatch_shot(film, sid, names, dof):
    """One lit cube per palette name in a row, each ruled by its own colour, on a 0.95 background."""
    spec = {"background": 0.95, "rules": [{"match": f"swatch_{n}*", "role": n, "colour": n} for n in names]}
    assert clay_values.check_spec(spec) == []
    p = clay.clay_paths(film, sid)
    p.blend.parent.mkdir(parents=True, exist_ok=True)
    script = film / "build_swatches.py"
    script.write_text(BUILD_SWATCHES, encoding="utf-8")
    assert bl.run_blender(film, script, None, [p.blend, "1" if dof else "0", ",".join(names)]) == 0
    (film / "03_blender" / "clay-values.json").write_text(json.dumps(spec), encoding="utf-8")
    return p


@pytest.mark.blender
@pytest.mark.ffmpeg
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
@pytest.mark.parametrize("dof", [False, True], ids=["workbench", "eevee"])
def test_palette_survives_studio_lighting(film, dof, capsys):
    """Under the default studio light every palette colour keeps its brightness order and its hue, stays
    saturated and does not clip. (That each swatch reads as its plain name is judged by eye, not here.)"""
    names = list(clay_values.PALETTE)
    p = _build_swatch_shot(film, "S01", names, dof)
    clay.run_clay(film, "S01")
    rgb = np.asarray(Image.open(p.dir / "frames" / "clay_0001.png").convert("RGB"), dtype=int)
    background = round(0.95 * 255)
    region = (np.abs(rgb - background) > 6).any(axis=2)
    width = rgb.shape[1]
    ratios, lit = {}, {}
    with capsys.disabled():
        for i, name in enumerate(names):
            lo, hi = round(width * i / len(names)), round(width * (i + 1) / len(names))
            mask = np.zeros_like(region)
            mask[:, lo:hi] = region[:, lo:hi]
            pixels = rgb[mask]
            assert pixels.shape[0] > 2000, name
            assert (pixels >= 254).any(axis=1).mean() < 0.01, f"{name}: lit highlights clip"
            mean = pixels.mean(axis=0) / 255
            lit[name] = clay_values.luma(tuple(mean))
            ratios[name] = lit[name] / clay_values.luma(clay_values.PALETTE[name])
            hue, sat, _ = colorsys.rgb_to_hsv(*mean)
            want_hue = colorsys.rgb_to_hsv(*clay_values.PALETTE[name])[0]
            gap = abs(hue - want_hue)
            assert min(gap, 1 - gap) <= 0.05, f"{name}: lit hue {hue:.3f} drifted from {want_hue:.3f}"
            assert sat >= 0.4, f"{name}: lit saturation {sat:.2f} is too low"
            print(f"{'eevee' if dof else 'workbench'} {name}: lit/base luma ratio {ratios[name]:.3f}")
    by_lit = sorted(names, key=lambda n: lit[n])
    by_palette = sorted(names, key=lambda n: clay_values.luma(clay_values.PALETTE[n]))
    assert by_lit == by_palette, f"lit order {by_lit} differs from palette order {by_palette}"


# ---------------------------------------------------------------- the scripts a clay was built from

SHOT_SCRIPT = "03_blender/shots/S04/build_S04.py"
SHARED = ("03_blender/standins/build_standin.py", "03_blender/locations/build_set.py")


def _write_scripts(film):
    for rel in (SHOT_SCRIPT, "03_blender/shots/S04/helper.py", *SHARED):
        f = film / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("# v1\n", encoding="utf-8")


def test_approving_clay_records_the_shots_own_scripts_not_the_shared_ones(film):
    _approved_cast(film)
    assert not any(k.endswith(".py") for k in _record(film, "S04"))  # none yet: nothing recorded
    _write_scripts(film)
    (film / "03_blender" / "shots" / "S04" / "notes.txt").write_text("not a script", encoding="utf-8")
    approve(film, "S04:clay")
    keys = [k for k in _record(film, "S04") if k.endswith(".py")]
    assert sorted(keys) == sorted([SHOT_SCRIPT, "03_blender/shots/S04/helper.py"])  # their effect is in the .blends
    assert not any("notes.txt" in k for k in _record(film, "S04"))
    assert not any("S05" in k for k in _record(film, "S04"))


def test_a_changed_shot_script_flags_the_clay_and_says_run_it_then_render(film):
    _approved_cast(film)
    _write_scripts(film)
    approve(film, "S04:clay")
    assert clay.clay_state(film, "S04") == "approved"
    (film / SHOT_SCRIPT).write_text("# v2\n", encoding="utf-8")
    assert clay.clay_state(film, "S04") == "review"
    (line,) = clay.clay_review(film, "S04")
    assert (f"{SHOT_SCRIPT} changed since the approval; run the shot's build script again to rebuild the shot's "
            ".blend, the way layout runs it (`story-shorts blender run <the build script> -- S04`), then render "
            "the clay again with `story-shorts clay S04`; an identical render clears it, a different one needs "
            "approving again") in line
    assert "reviewer" not in line and clay.blend_only_review(film, "S04")
    assert clay.review_clay(film) == [line]  # status shows the same line, with no approve route to follow


@pytest.mark.parametrize("rel", SHARED)
def test_a_changed_shared_script_raises_nothing_for_a_clay_approved_now(film, rel):
    _approved_cast(film)
    _write_scripts(film)
    approve(film, "S04:clay")
    (film / rel).write_text("# v2\n", encoding="utf-8")
    assert clay.clay_state(film, "S04") == "approved" and clay.clay_review(film, "S04") == []
    assert clay.review_clay(film) == []


@pytest.mark.parametrize("rel", SHARED)
def test_an_old_record_that_holds_a_shared_script_key_is_not_flagged_for_it(film, rel):
    _approved_cast(film)
    _write_scripts(film)
    approve(film, "S04:clay")  # records the shot's scripts
    p = clay.clay_paths(film, "S04")
    data = json.loads(p.json.read_text(encoding="utf-8"))
    data["inputs"][rel] = hashlib.sha256((film / rel).read_bytes()).hexdigest()  # as 0.3.0-dev recorded it
    p.json.write_text(json.dumps(data), encoding="utf-8")
    (film / rel).write_text("# v2\n", encoding="utf-8")
    assert clay.clay_state(film, "S04") == "approved" and clay.clay_review(film, "S04") == []
    assert not clay.blend_only_review(film, "S04")
    (film / SHOT_SCRIPT).write_text("# v2\n", encoding="utf-8")  # a shot's own script still counts
    assert clay.clay_state(film, "S04") == "review" and len(clay.clay_review(film, "S04")) == 1


def test_a_script_changed_with_a_rule_is_not_settled_by_a_render(film):
    from cast import edit_rule

    _approved_cast(film)
    _write_scripts(film)
    approve(film, "S04:clay")
    (film / SHOT_SCRIPT).write_text("# v2\n", encoding="utf-8")
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    assert not clay.blend_only_review(film, "S04")


def test_a_clay_approved_before_scripts_were_recorded_is_not_flagged_by_them(film):
    _approved_cast(film)
    assert clay.clay_state(film, "S04") == "approved"
    _write_scripts(film)  # made after the approval: the record holds no key for them
    (film / SHOT_SCRIPT).write_text("# v2\n", encoding="utf-8")
    assert clay.clay_state(film, "S04") == "approved" and clay.clay_review(film, "S04") == []


def test_a_record_without_never_changes_is_not_flagged_when_it_changes(film):
    from cast import edit_rule

    _approved_cast(film)
    p = clay.clay_paths(film, "S04")
    data = json.loads(p.json.read_text(encoding="utf-8"))
    assert f"{MD}#Never changes" in data["inputs"]
    del data["inputs"][f"{MD}#Never changes"]  # approved before the section was recorded
    p.json.write_text(json.dumps(data), encoding="utf-8")
    edit_rule(film, "mira", "the scarf stays red", "the scarf turns blue")
    assert clay.clay_state(film, "S04") == "approved"


@pytest.mark.ffmpeg
def test_a_re_render_does_not_clear_a_changed_script_while_the_blend_is_untouched(film, capsys, monkeypatch):
    p = _approved_render(film)
    _write_scripts(film)
    clay.approve_clay(film, "S04")
    (film / SHOT_SCRIPT).write_text("# v2\n", encoding="utf-8")  # edited, but never run: the .blend is as it was
    before = _record(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27))  # the same drawings, by construction
    assert clay.clay_state(film, "S04") == "review"
    (line,) = clay.clay_review(film, "S04")
    assert SHOT_SCRIPT in line
    assert _record(film, "S04")[SHOT_SCRIPT] == before[SHOT_SCRIPT]  # the old hash is kept
    capsys.readouterr()
    real = clay.run_clay
    monkeypatch.setattr(clay, "run_clay", lambda root, sid, **kw: real(root, sid, runner=_fake_blender(27), **kw))
    monkeypatch.chdir(film)
    assert main(["clay", "S04"]) == 0
    out = capsys.readouterr().out
    assert "not rebuilt from the changed script" in out and SHOT_SCRIPT in out
    assert "reviewer" not in out.split("not rebuilt")[1]
    sentence = out[out.index("The .blend was not rebuilt"):].splitlines()[0]
    assert ("run the shot's build script again to rebuild the .blend, the way layout runs it "
            "(`story-shorts blender run <the build script> -- S04`), then render the clay again with "
            "`story-shorts clay S04`") in sentence


@pytest.mark.ffmpeg
def test_a_re_render_clears_a_changed_script_once_the_blend_was_saved_again(film):
    p = _approved_render(film)
    _write_scripts(film)
    clay.approve_clay(film, "S04")
    (film / SHOT_SCRIPT).write_text("# v2\n", encoding="utf-8")
    p.blend.write_bytes(b"BLENDER rebuilt by the script")  # the script was run
    assert len(clay.clay_review(film, "S04")) == 2
    clay.run_clay(film, "S04", runner=_fake_blender(27))  # the same drawings
    assert clay.clay_state(film, "S04") == "approved" and clay.clay_review(film, "S04") == []
    v2 = hashlib.sha256((film / SHOT_SCRIPT).read_bytes()).hexdigest()
    assert _record(film, "S04")[SHOT_SCRIPT] == v2
    (film / SHOT_SCRIPT).write_text("# v3\n", encoding="utf-8")
    p.blend.write_bytes(b"BLENDER rebuilt again")
    clay.run_clay(film, "S04", runner=_fake_blender(30, ground=200))  # different drawings: stale, record kept
    assert clay.clay_state(film, "S04") == "stale"
    assert _record(film, "S04")[SHOT_SCRIPT] == v2


def test_the_directors_needs_review_bullet_matches_the_script_rule():
    """Cut the stage 9 bullet out of the director skill: it says a script is run first, and which scripts count."""
    from conftest import PLUGIN
    text = (PLUGIN / "skills" / "director" / "SKILL.md").read_text(encoding="utf-8")
    bullet = next(l for l in text.splitlines() if l.startswith("- **Needs review:**"))
    assert "the build scripts in the shot's folder" in bullet
    assert ("running the shot's build script again to rebuild the `.blend`, the way layout runs it "
            "(`story-shorts blender run <the build script> -- <shot>`), then rendering the clay again") in bullet
    assert "it may be a helper" in bullet and "a render alone does not clear it" in bullet
    assert "after the user's yes" in bullet or "ask the user, then approve it again" in bullet


# ---------------------------------------------------------------- the measurement and the approve gate

QC = "qc/clay/S04.json"


def _report(film):
    return json.loads((film / QC).read_text(encoding="utf-8"))


@pytest.mark.ffmpeg
def test_run_clay_asks_for_a_measurement_and_stores_it_bound_to_the_clay(film):
    from story_shorts import clay_check

    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    argv_seen = []

    def spy(argv, **kw):
        argv_seen.append(argv)
        return _fake_blender(27, measure=_measure(27))(argv, **kw)

    clay.run_clay(film, "S04", runner=spy)
    _, arg = _tail(argv_seen[0])
    spec = json.loads(Path(arg("--measure-spec")).read_text(encoding="utf-8"))
    assert spec == {"characters": ["mira", "chaser"], "exclude": []}
    data = json.loads(p.json.read_text(encoding="utf-8"))
    rep = _report(film)
    assert rep["measured"] is True and rep["clay_sha256"] == data["sha256"] and rep["shot"] == "S04"
    assert len(rep["drawings"]) == 14 and (film / "qc/clay/S04.md").is_file()
    assert [f["check"] for f in rep["checks"]["flags"]] == ["size"] and rep["checks"]["flags"][0]["severity"] == "high"
    assert clay_check.state(film, "S04") == "fresh"
    assert "qc" not in json.dumps(data)  # clay.json does not name the report: writing it never touches approval


@pytest.mark.ffmpeg
def test_exclude_globs_reach_the_measure_spec(film):
    _plan_sizes(film)
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    spec["shots"][0]["clay_checks"]["exclude"] = ["mira_cup*"]
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27))
    assert json.loads((p.frames / "measure-spec.json").read_text(encoding="utf-8"))["exclude"] == ["mira_cup*"]


@pytest.mark.ffmpeg
def test_a_render_without_measure_json_writes_no_report_and_raises_nothing(film):
    _plan_sizes(film)
    _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27))
    assert not (film / QC).exists()


@pytest.mark.ffmpeg
def test_a_measurement_error_is_recorded_and_the_clay_is_still_made(film, capsys):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure={"schema": 1, "error": "RuntimeError: boom"}))
    assert p.mp4.is_file() and p.json.is_file()
    rep = _report(film)
    assert rep["measured"] is False and "boom" in rep["error"]
    assert "not measured" in capsys.readouterr().out
    with pytest.raises(ProjectError, match="declares clay_checks but its clay was not measured.*boom"):
        clay.approve_clay(film, "S04")


@pytest.mark.ffmpeg
def test_a_malformed_clay_checks_never_throws_the_render_away(film, capsys):
    _plan_sizes(film)
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    spec["shots"][0]["clay_checks"] = {"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": 0.5}]}
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27)))
    assert p.mp4.is_file() and _report(film)["measured"] is True
    assert "min_ratio" in capsys.readouterr().out
    with pytest.raises(ProjectError, match="min_ratio"):
        clay.approve_clay(film, "S04")


@pytest.mark.ffmpeg
def test_approve_refuses_must_fix_and_accepts_an_override(film):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27)))
    with pytest.raises(ProjectError, match=r"(?s)must-fix.*chaser reads.*--override"):
        clay.approve_clay(film, "S04")
    with pytest.raises(ProjectError, match="must-fix"):
        approve(film, "S04:clay")
    assert "approved_hash" not in json.loads(p.json.read_text(encoding="utf-8"))
    assert approve(film, "S04:clay", "the director accepts a smaller chaser").startswith("approved S04:clay")
    data = json.loads(p.json.read_text(encoding="utf-8"))
    assert data["approved_hash"] == data["sha256"]
    assert data["check_override"] == {"reason": "the director accepts a smaller chaser",
                                      "flags": ["S04:size:chaser>mira"]}


@pytest.mark.ffmpeg
def test_the_override_survives_an_identical_render_and_not_a_different_one(film):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27)))
    clay.approve_clay(film, "S04", "accepted")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27)))
    assert json.loads(p.json.read_text(encoding="utf-8"))["check_override"]["reason"] == "accepted"
    clay.run_clay(film, "S04", runner=_fake_blender(27, ground=200, measure=_measure(27)))
    assert "check_override" not in json.loads(p.json.read_text(encoding="utf-8"))
    assert clay.clay_state(film, "S04") == "stale"


@pytest.mark.ffmpeg
def test_approve_passes_a_clean_measurement_and_a_shot_without_intents(film):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27, chaser_h=0.6)))
    assert approve(film, "S04:clay").startswith("approved")
    assert "check_override" not in json.loads(p.json.read_text(encoding="utf-8"))
    # a shot with no clay_checks is never refused: old films approve as before
    from cast import write_cast

    write_cast(film, {"S04": ["mira", "chaser"]})
    clay.run_clay(film, "S04", runner=_fake_blender(27, ground=200, measure=_measure(27)))
    assert approve(film, "S04:clay").startswith("approved")


@pytest.mark.ffmpeg
def test_approve_refuses_intents_with_no_measurement_and_a_stale_one(film):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27))
    with pytest.raises(ProjectError, match="not measured.*story-shorts clay S04"):
        clay.approve_clay(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27, chaser_h=0.6)))
    p.mp4.write_bytes(p.mp4.read_bytes() + b"x")  # the mp4 changed under the report
    data = json.loads(p.json.read_text(encoding="utf-8"))
    data["sha256"] = hashlib.sha256(p.mp4.read_bytes()).hexdigest()
    p.json.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ProjectError, match="older render.*story-shorts clay S04"):
        clay.approve_clay(film, "S04")


def test_override_applies_only_to_a_clay(film, monkeypatch, capsys):
    from story_shorts.approvals import FRAMES

    (film / FRAMES).parent.mkdir(parents=True, exist_ok=True)
    (film / FRAMES).write_text(json.dumps({"jobs": [{"id": "S01_start", "out": "04_frames/a.png"}]}), encoding="utf-8")
    with pytest.raises(ProjectError, match="--override applies only to <shot>:clay"):
        approve(film, "S01_start", "because")
    monkeypatch.chdir(film)
    assert main(["approve", "S01_start", "--override", "because"]) != 0
    assert "--override applies only to <shot>:clay" in capsys.readouterr().err


@pytest.mark.ffmpeg
def test_check_clay_reevaluates_after_a_shots_json_edit_without_blender(film, capsys, monkeypatch):
    _plan_sizes(film)
    _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27)))
    monkeypatch.chdir(film)
    assert main(["check-clay", "S04"]) == 1
    out = capsys.readouterr().out
    assert "mira: height 0.40 of frame" in out and "1 must-fix" in out
    _plan_sizes(film, ask=1.02)  # the director settles for less: no runner, no render
    assert main(["check-clay", "S04"]) == 0
    assert "0 must-fix" in capsys.readouterr().out
    assert _report(film)["checks"]["flags"] == []
    assert approve(film, "S04:clay").startswith("approved")


@pytest.mark.ffmpeg
def test_run_prints_the_checks_and_the_fix_first_line(film, monkeypatch, capsys):
    _plan_sizes(film)
    _setup_shot(film, "S04")
    real = clay.run_clay
    monkeypatch.setattr(clay, "run_clay", lambda root, sid, *, ones=False, runner=None:
                        real(root, sid, ones=ones, runner=_fake_blender(27, measure=_measure(27))))
    monkeypatch.chdir(film)
    assert main(["clay", "S04"]) == 0
    out = capsys.readouterr().out
    assert "mira: height 0.40 of frame, depth 3.0 m" in out
    assert "Clay checks S04: 1 must-fix, 0 should-fix (qc/clay/S04.json)" in out
    assert "Fix 1 must-fix first" in out and "approve S04:clay" not in out


@pytest.mark.ffmpeg
def test_an_override_reason_is_stripped(film):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27)))
    approve(film, "S04:clay", "  the director agrees \n")
    assert json.loads(p.json.read_text(encoding="utf-8"))["check_override"]["reason"] == "the director agrees"


@pytest.mark.ffmpeg
def test_a_malformed_clay_checks_ends_the_clay_output_with_the_fix_first_line(film, monkeypatch, capsys):
    _plan_sizes(film)
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    spec["shots"][0]["clay_checks"] = {"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": 0.5}]}
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    _setup_shot(film, "S04")
    real = clay.run_clay
    monkeypatch.setattr(clay, "run_clay", lambda root, sid, *, ones=False, runner=None:
                        real(root, sid, ones=ones, runner=_fake_blender(27, measure=_measure(27))))
    monkeypatch.chdir(film)
    assert main(["clay", "S04"]) == 0
    out = capsys.readouterr().out
    last = out.strip().splitlines()[-1]
    assert last.startswith("Fix the shot's clay_checks first (") and "min_ratio" in last and "approve refuses" in last
    assert "after the user's yes" not in out


@pytest.mark.ffmpeg
def test_an_identical_render_says_when_the_approval_predates_must_fix_flags(film, monkeypatch, capsys):
    _plan_sizes(film)
    _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27, chaser_h=0.6)))
    clay.approve_clay(film, "S04")  # ratio 1.5: fine against 1.3
    _plan_sizes(film, ask=1.9)  # the plan now asks for more than the approved clay shows
    real = clay.run_clay
    monkeypatch.setattr(clay, "run_clay", lambda root, sid, *, ones=False, runner=None:
                        real(root, sid, ones=ones, runner=_fake_blender(27, measure=_measure(27, chaser_h=0.6))))
    monkeypatch.chdir(film)
    assert main(["clay", "S04"]) == 0
    out = capsys.readouterr().out
    assert "Identical to the approved clay: still approved." in out
    assert "The approval predates 1 of the must-fix flags above: it stands, but have the reviewer look at them." in out


@pytest.mark.ffmpeg
def test_an_unmeasured_render_does_not_inherit_the_old_measure_json(film):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27)))
    old = _report(film)["clay_sha256"]
    clay.run_clay(film, "S04", runner=_fake_blender(27, ground=200))
    new = json.loads(p.json.read_text(encoding="utf-8"))["sha256"]
    assert new != old and not (p.frames / "measure.json").exists()
    assert _report(film)["clay_sha256"] == old  # the old report is not bound to the new mp4


@pytest.mark.ffmpeg
def test_a_plain_approve_drops_an_old_override_record(film):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27)))
    clay.approve_clay(film, "S04", "accepted")
    assert "check_override" in json.loads(p.json.read_text(encoding="utf-8"))
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27, chaser_h=0.6)))  # same pixels, clean now
    clay.approve_clay(film, "S04")
    assert "check_override" not in json.loads(p.json.read_text(encoding="utf-8"))


@pytest.mark.ffmpeg
def test_an_override_on_a_clean_clay_writes_no_record(film):
    _plan_sizes(film)
    p = _setup_shot(film, "S04")
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=_measure(27, chaser_h=0.6)))
    clay.approve_clay(film, "S04", "just in case")
    assert "check_override" not in json.loads(p.json.read_text(encoding="utf-8"))


@pytest.mark.ffmpeg
def test_clay_prints_the_notes_of_the_checks(film, capsys):
    _plan_sizes(film)
    _setup_shot(film, "S04")
    m = _measure(27)
    for d in m["drawings"]:
        d["chars"]["chaser"]["seen"] = 0.3  # never judged: a flag and a note
    clay.run_clay(film, "S04", runner=_fake_blender(27, measure=m))
    capsys.readouterr()
    clay._print_checks(film, "S04")
    out = capsys.readouterr().out
    assert "declared but not judged" in out and "  note: size chaser over mira: not judged" in out
