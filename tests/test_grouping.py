"""Grouped takes: the hard limits (E1-E6), the advice (W1-W12), the group prompt and the entry points."""
import dataclasses
import json
from pathlib import Path

import pytest

from helpers import _shot, _shots
from helpers_look import colour_script
from story_shorts import grouping, prompts, video_models
from story_shorts.project import ProjectError

HW = video_models.HAPPYWAN
OTHER = dataclasses.replace(HW, family="Other")


def _toml(root, model="alibaba/happywan"):
    (root / "story-shorts.toml").write_text(f'title = "T"\n[models]\nvideo = "{model}"\n', encoding="utf-8")


def _refs(root, extra=None):
    (root / "02_references").mkdir(exist_ok=True)
    (root / "02_references/refs.json").write_text(
        json.dumps({"variables": {"PLACE": "mossy glade", **(extra or {})}}), encoding="utf-8")


def _g(sid, **kw):
    """A reference-group member (no frames)."""
    base = {"group": "G01", "mode": "ING", "attach": ["characters/mira/character-sheet"],
            "action": "Mira walks.", "scene": "glade"}
    return _shot(sid, **{**base, **kw})


def _char(root, name, shown=None):
    d = root / "02_references/characters" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "character-sheet.png").write_bytes(b"x")
    (d / "character.md").write_text(f"# Character: {shown or name.title()} (test)\n", encoding="utf-8")


def _spec(root, shots, **extra):
    _shots(root, shots, **extra)
    return grouping.load_spec(root)


MAP = "Image 1 is Mira: her face and costume only."


def _clean(root):
    _toml(root)
    _refs(root)
    _char(root, "mira")
    return _spec(root, [_g("S01"), _g("S02", dur="4s"), _g("S03")],
                 groups={"G01": {"map": MAP, "attach": ["characters/mira/character-sheet"]}})


def _warns(root, spec, caps=HW):
    return grouping.soft_warnings(root, spec, caps)


# --- hard limits ---

def test_e1_a_model_that_cannot_cut(project):
    spec = _clean(project)
    with pytest.raises(ProjectError) as e:
        grouping.check_structure(spec, video_models.OMNI)
    assert str(e.value) == ('G01: Omni cannot cut within a take, so its shots cannot share a call. Take "group" out of '
                            '05_prompts/shots.json (one take per shot), then run story-shorts prompts')


def test_e2_members_not_consecutive(project):
    _toml(project)
    spec = _spec(project, [_g("S02"), _shot("S03"), _g("S04")])
    with pytest.raises(ProjectError, match=r"G01: S02 and S04 share a group but S03 sits between them; a group is a run "
                                           "of consecutive shots"):
        grouping.check_structure(spec, HW)


def test_e3_a_blender_member(project):
    _toml(project)
    blender = {k: v for k, v in _g("S03").items() if k not in ("route", "mode")}
    spec = _spec(project, [_g("S02"), blender])
    with pytest.raises(ProjectError, match=r'G01: S03 is a Blender shot; only "frames" shots can share a call'):
        grouping.check_structure(spec, HW)


def test_e4_over_the_models_length(project):
    _toml(project)
    spec = _spec(project, [_g("S01", dur="30s"), _g("S02", dur="21s")])
    with pytest.raises(ProjectError, match=r"G01 runs 51 s, but a take runs at most 45 s: split the group"):
        grouping.check_structure(spec, HW)


def test_e4_start_and_end_frame_uses_the_two_frame_length(project):
    _toml(project)
    caps = dataclasses.replace(HW, max_s=45, max_two_frames_s=20, family="Other")
    first = {"frames": ["a"], "mode": "F2V", "attach": []}
    spec = _spec(project, [_g("S01", dur="12s", **first), _g("S02", dur="12s", frames=["-", "end"])])
    with pytest.raises(ProjectError) as e:
        grouping.check_structure(spec, caps)
    assert str(e.value) == ("G01 runs 24 s, but a take with a start and an end frame runs at most 20 s: split the group")
    spec = _spec(project, [_g("S01", dur="12s", **first), _g("S02", dur="12s")])  # no end frame: the longer limit
    grouping.check_structure(spec, caps)


def test_e5_a_group_of_one(project):
    _toml(project)
    spec = _spec(project, [_g("S01"), _shot("S02")])
    with pytest.raises(ProjectError, match=r"G01 has one shot; a group needs two or more"):
        grouping.check_structure(spec, HW)


def test_e6_a_groups_key_no_shot_uses(project):
    spec = _clean(project)
    spec["groups"]["G03"] = {"map": "x"}
    with pytest.raises(ProjectError, match=r"groups.G03 in shots.json names a group no shot is in"):
        grouping.check_structure(spec, HW)


def test_a_clean_group_passes_and_an_ungrouped_film_is_quiet(project):
    spec = _clean(project)
    grouping.check_structure(spec, HW)
    assert _warns(project, spec) == []
    _shots(project, [_shot("S01")])
    plain = grouping.load_spec(project)
    grouping.check_structure(plain, video_models.OMNI)
    assert grouping.group_ids(plain) == [] and _warns(project, plain) == []


def test_no_model_name_in_the_logic(project):
    """A made-up record with the capability works, and its family is the word in the messages."""
    spec = _clean(project)
    grouping.check_structure(spec, OTHER)
    assert "G01: Other cannot cut" in _msg(lambda: grouping.check_structure(spec, dataclasses.replace(OTHER, cuts_in_take=False)))
    long = _spec(project, [_g("S01", dur="30s"), _g("S02", dur="21s")])
    assert "a take runs at most 45 s" in _msg(lambda: grouping.check_structure(long, OTHER))


def _msg(call):
    with pytest.raises(ProjectError) as e:
        call()
    return str(e.value)


# --- advice ---

def test_w1_more_than_the_shot_cap(project):
    _toml(project)
    _refs(project)
    _char(project, "mira")
    spec = _spec(project, [_g(f"S0{i}") for i in range(1, 6)],
                 groups={"G01": {"map": MAP}})
    out = _warns(project, spec)
    assert ("warn  G01: 5 shots in one call; this model's record caps a group at 4 shots, and the cap is "
            "provisional (until the live test in tests/live/test_group_takes.py sets it)") in out
    assert not any("consistency" in w for w in out)


def test_w2_a_short_shot(project):
    spec = _clean(project)
    spec["shots"][1]["dur"] = "2s"
    assert ("warn  S02: 2s is under 3s, the shortest shot to put in a group; a cut up to 0.5s off its plan is a large "
            "part of it") in _warns(project, spec)


def _two_scenes(root):
    _toml(root)
    _refs(root)
    _char(root, "mira")
    return _spec(root, [_g("S01", scene="attic"), _g("S02", scene="garden")], groups={"G01": {"map": MAP}})


def test_w3_different_scenes_with_no_change_planned(project):
    spec = _two_scenes(project)
    line = ("warn  G01: S01 (attic) and S02 (garden) are different scenes with no change of place planned between them; "
            "keep a group in one scene, or plan the change in the colour script")
    assert line in _warns(project, spec)
    colour_script(project, [("S01", "a", "start", ""), ("S02", "b", "change", "time")], {"a": "x", "b": "y"})
    assert line in _warns(project, spec)  # another reason is not a change of place
    assert grouping.planned_place_change(project, spec, "S01", "S02") is False


def test_w3_quiet_when_the_colour_script_plans_a_change_of_place(project):
    spec = _two_scenes(project)
    colour_script(project, [("S01", "a", "start", ""), ("S02", "b", "change", "place")], {"a": "x", "b": "y"})
    assert grouping.planned_place_change(project, spec, "S01", "S02") is True
    assert not [w for w in _warns(project, spec) if "different scenes" in w]


def test_w4_a_character_the_text_does_not_name(project):
    spec = _clean(project)
    _char(project, "ben")
    spec["shots"][2]["characters"] = ["mira", "ben"]
    spec["shots"][2]["action"] = "Mira waits."
    out = _warns(project, spec)
    assert ("warn  S03: its text does not name Ben, who appears in it; name each character in each shot of a group (a face "
            "drifts after a cut when the shot does not restate who is in it)") in out


def test_w5_a_character_with_no_reference(project):
    spec = _clean(project)
    _char(project, "ben")
    spec["shots"][2]["characters"] = ["mira", "ben"]
    spec["shots"][2]["action"] = "Mira and Ben wait."
    assert ("warn  G01: no reference image for Ben, who appears in S03; only the first shot can take a start frame, so a "
            "group relies on references for the cast") in _warns(project, spec)


def test_w5_a_frame_group_sends_no_references(project):
    spec = _clean(project)
    spec["shots"][0]["frames"] = ["start"]
    spec["shots"][0]["mode"] = "F2V"
    assert ("warn  G01: starts from a frame, so it sends no references (the model takes frames or references, not both); "
            "S02 and S03 rest on the words alone") in _warns(project, spec)


def test_w6_the_map_is_missing_or_incomplete(project):
    spec = _clean(project)
    spec["groups"]["G01"]["map"] = ""
    spec["groups"]["G01"]["attach"] = ["characters/mira/character-sheet", "characters/ben/character-sheet"]
    assert ('warn  G01: 2 reference images but groups.G01.map is empty; write one sentence per image ("Image 1 is Mira: '
            'her face and costume only"), in attach order') in _warns(project, spec)
    spec["groups"]["G01"]["map"] = MAP
    assert any("writes 'Image N' for 1 of 2 attached images (not for 2)" in w for w in _warns(project, spec))
    spec["groups"]["G01"]["map"] = MAP + " Image 4 is a hat."
    assert any("names Image 4 but only 2 are attached" in w for w in _warns(project, spec))


def test_w7_a_solo_member(project):
    spec = _clean(project)
    spec["shots"][1]["solo"] = True
    assert ('warn  S02: marked "solo" but in group G01; shoot a hero beat, a hard effect or a likely retake alone'
            in _warns(project, spec))


def test_w8_no_cuts_contradicts_the_group(project):
    spec = _clean(project)
    spec["shots"][1]["camera"] = "One continuous shot, slow push in."
    assert ('warn  S02: says "one continuous shot" or "no cuts", which contradicts the cuts of group G01; leave it out of a '
            "shot in a group") in _warns(project, spec)


def test_w9_a_member_with_a_kept_take(project):
    spec = _clean(project)
    (project / "05_prompts/S02.md").write_text("# S02 · 4s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"
                                               "| T01 | 480p | ✓ | ok |\n", encoding="utf-8")
    assert ("warn  S02: already has a kept take; a group call makes new takes of all its shots (the kept take stays until "
            "you pick another)") in _warns(project, spec)


def test_w10_a_reference_map_in_an_action(project):
    spec = _clean(project)
    spec["shots"][1]["action"] = "Image 1 is Mira. She walks."
    assert ("warn  S02: its action holds a reference map; put it in groups.G01.map, where the group prompt writes it once"
            in _warns(project, spec))


def _w11(project, spec):
    return [w for w in _warns(project, spec) if "not used" in w]


def test_w11_a_frame_group_names_each_frame_it_does_not_send(project):
    spec = _clean(project)
    spec["shots"][0].update(frames=["a"], mode="F2V")
    spec["shots"][1].update(frames=["c", "d"], mode="F2V")
    spec["shots"][2].update(frames=["e", "f"], mode="F2V")
    got = _w11(project, spec)
    assert any(w.startswith("warn  S02: its start frame (c) and its end frame (d) are not used") for w in got)
    assert any(w.startswith("warn  S03: its start frame (e) is not used") for w in got)
    assert not any("(f)" in w or "S01" in w for w in got)


def test_w11_a_reference_group_sends_no_frame(project):
    spec = _clean(project)
    spec["shots"][1]["frames"] = ["c", "d"]
    got = _w11(project, spec)
    assert got == ["warn  S02: its start frame (c) and its end frame (d) are not used; a group of references sends no frame"]


def test_w12_a_group_file_no_shot_names(project):
    spec = _clean(project)
    (project / "05_prompts/G02.md").write_text("# G02\n", encoding="utf-8")
    assert "warn  05_prompts/G02.md is a group no shot names any more" in _warns(project, spec)


# --- the group prompt ---

def test_prompt_writes_a_shared_field_once_and_a_differing_one_in_its_range(project):
    spec = _clean(project)
    spec["shots"][1]["lighting"] = "Dusk."
    text = grouping.build_prompt(project, spec, "G01")
    lines = text.splitlines()
    assert lines[0] == ("ONE TAKE: 14 s, 3 shots, with hard cuts at 5 s and 9 s and at no other time. Each shot below is a "
                        "time range.")
    assert lines.count("STYLE: STY") == 1 and "LIGHTING: Soft." not in text.split("0-5s")[0]
    assert "LOCATION: A mossy glade." in lines
    assert f"REFERENCES: {MAP}" in lines
    assert "VOICE: No dialogue." in lines and "SOUND: Wind." in lines and "ON-SCREEN TEXT: none" in lines
    assert lines[-3].startswith("0-5s: SHOT & CAMERA: Slow push in. LIGHTING: Soft. ACTION: Mira walks.")
    assert lines[-2].startswith("5-9s: SHOT & CAMERA: Slow push in. LIGHTING: Dusk. ACTION")
    assert lines[-1].startswith("9-14s: ")


def test_prompt_ranges_are_contiguous_and_follow_dur(project):
    spec = _clean(project)
    assert [(w.id, w.start, w.end) for w in grouping.plan(spec, "G01")] == [("S01", 0, 5), ("S02", 5, 9), ("S03", 9, 14)]


def test_prompt_of_one_shot_and_unknown_variable(project):
    spec = _clean(project)
    one = grouping.build_prompt(project, spec, "G01", members=[grouping.members_of(spec, "G01")[1]])
    assert one.splitlines()[0] == "ONE TAKE: 4 s, one shot." and "\n0-4s: " in one
    spec["shots"][0]["action"] = "Mira meets {NOBODY}."
    with pytest.raises(ProjectError, match=r"G01: unknown variable\(s\) \{NOBODY\} in S01"):
        grouping.build_prompt(project, spec, "G01")


def test_a_frame_group_writes_no_references_line(project):
    spec = _clean(project)
    spec["shots"][0].update(frames=["start"], mode="F2V")
    assert "REFERENCES" not in grouping.build_prompt(project, spec, "G01")


def test_setup_line_comes_after_the_map(project):
    spec = _clean(project)
    spec["groups"]["G01"]["setup"] = "Ban {PLACE} fog."
    lines = grouping.build_prompt(project, spec, "G01").splitlines()
    assert lines.index("SETUP: Ban mossy glade fog.") == lines.index(f"REFERENCES: {MAP}") + 1


def test_single_in_group_leaves_set_references_out(project):
    _clean(project)
    _shots(project, [_g("S01", attach=["characters/mira/character-sheet", "locations/attic/view"]), _g("S02", dur="4s"), _g("S03")],
           groups={"G01": {"map": MAP}})
    prompt, attach = grouping.single_in_group(project, "G01", "S02")
    assert attach == ["02_references/characters/mira/character-sheet.png"]
    assert prompt.startswith("ONE TAKE: 4 s, one shot.")


def test_single_in_group_leaves_review_only_images_out(project):
    _clean(project)
    _shots(project, [_g("S01", attach=["characters/mira/character-sheet", "style/colour-script/k", "locations/a/color-keys",
                                       "../qc/x"]), _g("S02", dur="4s"), _g("S03")], groups={"G01": {"map": MAP}})
    _, attach = grouping.single_in_group(project, "G01", "S02")
    assert attach == ["02_references/characters/mira/character-sheet.png"]
    assert grouping.group_attach(grouping.load_spec(project), "G01")[0:1] == ["characters/mira/character-sheet"]  # the read stays whole


def test_group_of(project):
    _clean(project)
    assert grouping.group_of(project, "S02") == "G01"
    assert grouping.group_of(project, "S99") is None
    (project / "05_prompts/shots.json").write_text("not json", encoding="utf-8")
    assert grouping.group_of(project, "S02") is None


def test_check_group_now_says_out_of_date(project):
    spec = _clean(project)
    prompts.build_prompts(project)
    grouping.check_group_now(project, "G01", HW)
    spec["shots"][1]["dur"] = "6s"
    (project / "05_prompts/shots.json").write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ProjectError, match=r"05_prompts/G01\.md is out of date"):
        grouping.check_group_now(project, "G01", HW)


def test_check_group_now_says_out_of_date_when_only_the_attach_list_changed(project):
    spec = _clean(project)
    prompts.build_prompts(project)
    spec["groups"]["G01"]["attach"] = ["characters/mira/character-sheet", "props/lamp"]
    (project / "05_prompts/shots.json").write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ProjectError, match=r"05_prompts/G01\.md is out of date"):
        grouping.check_group_now(project, "G01", HW)


def test_check_group_now_says_out_of_date_when_the_shot_a_chained_group_starts_from_changes(project):
    _clean(project)
    _shots(project, [_shot("S00", mode="F2V", frames=["a", "b"]),
                     _shot("S01", group="G01", mode="F2V", chain=True, scene="glade"),
                     _shot("S02", group="G01", mode="F2V", dur="4s", scene="glade"),
                     _shot("S03", group="G01", mode="F2V", scene="glade")],
           groups={"G01": {"map": MAP}})
    prompts.build_prompts(project)
    grouping.check_group_now(project, "G01", HW)
    spec = grouping.load_spec(project)
    spec["shots"].insert(1, _shot("S00b", mode="F2V", frames=["c", "d"]))  # a new shot between S00 and the group
    (project / "05_prompts/shots.json").write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ProjectError, match=r"05_prompts/G01\.md is out of date"):
        grouping.check_group_now(project, "G01", HW)


def test_check_group_now_without_the_file(project):
    _clean(project)
    with pytest.raises(ProjectError, match=r"05_prompts/G01\.md not found: run story-shorts prompts"):
        grouping.check_group_now(project, "G01", HW)


def test_w11_a_reference_group_names_a_member_reference_its_attach_list_leaves_out(project):
    spec = _clean(project)
    spec["shots"][1]["attach"] = ["characters/mira/character-sheet", "lantern"]
    got = _w11(project, spec)
    assert got == ["warn  S02: its reference lantern is not used; a group of references sends only the references in "
                   "its attach list"]
    spec["shots"][1]["frames"] = ["c"]
    got = _w11(project, spec)
    assert got == ["warn  S02: its start frame (c) and its reference lantern are not used; a group of references "
                   "sends no frame; a group of references sends only the references in its attach list"]


def test_w11_says_nothing_when_the_group_sends_every_reference_a_member_names(project):
    spec = _clean(project)
    spec["shots"][1]["attach"] = ["characters/mira/character-sheet", "lantern"]
    del spec["groups"]["G01"]["attach"]  # no explicit list: the group sends the union
    assert _w11(project, spec) == []


def test_w1b_a_group_longer_than_the_records_group_length_warns_and_a_record_without_one_does_not(project):
    import dataclasses
    spec = _clean(project)
    total = sum(m.dur for m in grouping.plan(spec, "G01"))
    assert not any("s in one call" in w for w in _warns(project, spec))
    assert HW.group_max_s == 0
    capped = dataclasses.replace(HW, group_max_s=total - 1)
    got = [w for w in _warns(project, spec, capped) if "s in one call" in w]
    assert len(got) == 1 and got[0].startswith(f"warn  G01: {total} s in one call") and f"up to {total - 1} s" in got[0]
    assert not any("s in one call" in w for w in _warns(project, spec, dataclasses.replace(HW, group_max_s=total)))
