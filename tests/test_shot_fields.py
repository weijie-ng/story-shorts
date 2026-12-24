"""The optional per-shot keys of shots.json (shot_fields) and their readers."""
import json

import pytest

from helpers import _clay_shot, _refs, _shot, _shots
from story_shorts import shot_fields as sf
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts

STATE = {"room": "room 1", "light": "day", "doors": {"door 1": "ajar"},
         "entities": {"a": {"at": "held:b", "screen": "left", "facing": "camera", "motion": "rest"}, "b": {}}}


def test_parse_state_returns_a_copy_of_what_is_declared():
    got = sf.parse_state(STATE, "S01")
    assert got == STATE and got["entities"]["a"] is not STATE["entities"]["a"]
    assert sf.parse_state(None, "S01") == {} and sf.parse_state({}, "S01") == {}


@pytest.mark.parametrize("raw, message", [
    ([], "S01 must be an object"),
    ({"weather": "rain"}, "unknown key.*'weather'.*room, light, doors, entities"),
    ({"room": ""}, "S01.room must be text"),
    ({"doors": {"d": "wide"}}, 'S01.doors.d is \'wide\'; expected "open", "closed" or "ajar"'),
    ({"entities": []}, "S01.entities must be an object"),
    ({"entities": {"a": "in"}}, "S01.entities.a must be an object"),
    ({"entities": {"a": {"at": "held:"}}}, "S01.entities.a.at"),
    ({"entities": {"a": {"at": 3}}}, "S01.entities.a.at"),
    ({"entities": {"a": {"screen": "middle"}}}, 'screen is \'middle\'; expected "left", "centre" or "right"'),
    ({"entities": {"a": {"pose": "sit"}}}, "unknown key.*'pose'"),
])
def test_parse_state_refuses_a_bad_shape_by_name(raw, message):
    with pytest.raises(ProjectError, match=message):
        sf.parse_state(raw, "S01")


def test_check_shot_accepts_every_key():
    sf.check_shot({"route_reason": "r", "eyeline": "at the cup", "to_camera": ["a"], "state_in": STATE, "state_out": {},
                   "state_reason": {"a": "walked out"}, "beats": {"door": 2.5, "start": 0}, "motion_checks": {}}, "S01")
    sf.check_shot({"to_camera": True, "state_reason": "a jump in time"}, "S01")
    sf.check_shot({}, "S01")


@pytest.mark.parametrize("shot, message", [
    ({"route_reason": " "}, '"route_reason" must be text'),
    ({"eyeline": ["a"]}, '"eyeline" must be text'),
    ({"to_camera": "a"}, '"to_camera" must be true or a list'),
    ({"state_out": {"doors": {"d": "x"}}}, '"state_out".doors.d'),
    ({"state_reason": {}}, '"state_reason" must be text'),
    ({"state_reason": {"a": 1}}, '"state_reason" must be text'),
    ({"beats": {"door": "2"}}, '"beats" must be an object of seconds'),
    ({"beats": {"door": -1}}, '"beats"'),
    ({"motion_checks": []}, '"motion_checks" must be an object'),
])
def test_check_shot_refuses_a_bad_value(shot, message):
    with pytest.raises(ProjectError, match=f"S01: {message}" if not message.startswith('"state_out"') else message):
        sf.check_shot(shot, "S01")


def test_prompts_validates_the_keys_before_it_writes_anything(project):
    _refs(project)
    _shots(project, [_shot("S01"), _shot("S02", state_in={"doors": {"d": "x"}})])
    with pytest.raises(ProjectError, match='S02: "state_in".doors.d'):
        build_prompts(project)
    assert not (project / "05_prompts" / "S01.md").exists()


def test_readers():
    assert sf.is_edit_only({"edit": {"from": {"shot": "S01"}}})
    assert not sf.is_edit_only({"edit": {"reframe": {"zoom": 1.1}}}) and not sf.is_edit_only({})
    assert sf.to_camera_ids({"to_camera": True}) is True and sf.to_camera_ids({}) is False
    assert sf.to_camera_ids({"to_camera": ["a", "b"]}) == {"a", "b"}
    assert sf.beats({"beats": {"door": 2, "bad": "x"}}) == {"door": 2.0} and sf.beats({}) == {}


def test_shot_entry_merges_the_defaults_and_is_empty_when_unreadable(project):
    assert sf.shot_entry(project, "S01") == {} and not sf.has_driver_shot(project)
    _shots(project, [_clay_shot("S01", eyeline="at the cup"), _clay_shot("S02", route="driver")])
    assert sf.shot_entry(project, "S01")["eyeline"] == "at the cup"
    assert sf.shot_entry(project, "S01")["style"] == "STY" and sf.shot_entry(project, "S09") == {}
    assert sf.has_driver_shot(project)
    (project / "05_prompts" / "shots.json").write_text("{", encoding="utf-8")
    assert sf.shot_entry(project, "S01") == {}


def _edit_only(sid="S02", **kw):
    return {"id": sid, "edit": {"from": {"shot": "S01", "start_s": 1, "end_s": 3}}, **kw}


def test_prompts_skips_an_edit_only_shot_with_one_line(project, capsys):
    _refs(project)
    _shots(project, [_shot("S01"), _edit_only()])
    assert [p.name for p in build_prompts(project)] == ["S01.md"]
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "S02" in ln]
    assert lines == ['skip  S02: edit-only shot (its "edit" has "from"): no prompt file']


@pytest.mark.parametrize("shots, message", [
    ([_shot("S01"), _edit_only(chain=True)], 'S02 is edit-only .* takes no "chain"'),
    ([_shot("S01"), _edit_only(dur="soon")], 'S02 has "dur"'),
    ([_shot("S01"), _edit_only(), _shot("S03", chain=True)], "S03 is chained to S02, an edit-only shot"),
])
def test_prompts_refuses_what_an_edit_only_shot_cannot_take(project, shots, message):
    _refs(project)
    _shots(project, shots)
    with pytest.raises(ProjectError, match=message):
        build_prompts(project)


def test_an_edit_only_shot_in_the_shot_list_is_no_mismatch(project, capsys):
    _refs(project)
    _shots(project, [_shot("S01"), _edit_only()])
    (project / "01_story").mkdir()
    (project / "01_story" / "shot-list.md").write_text(
        "| Shot | Dur | Route |\n|---|---|---|\n| S01 | 5s | frames |\n| S02 | 2s | frames |\n", encoding="utf-8")
    build_prompts(project)
    assert "shot list" not in capsys.readouterr().out


def test_an_edit_only_shot_is_no_driver_shot(project):
    _shots(project, [_edit_only(route="driver")])
    assert not sf.has_driver_shot(project)
