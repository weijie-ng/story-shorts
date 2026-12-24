"""The declared state either side of each join (continuity) and what `prompts` says about it."""
import pytest
from helpers import _clay_shot, _refs, _shots

from story_shorts import clip_review, continuity
from story_shorts.cli import main
from story_shorts.prompts import build_prompts


def _keys(found):
    return [d.key for d in found]


def _state(**entities):
    return {"entities": entities}


def test_a_prop_out_of_frame_then_at_rest_elsewhere_is_reported_by_prompts(project, capsys):
    _refs(project)
    _shots(project, [
        _clay_shot("S01", state_out=_state(ball={"at": "out", "motion": "moving"})),
        _clay_shot("S02", state_in=_state(ball={"at": "floor by the door", "motion": "rest"})),
    ])
    build_prompts(project)
    (line,) = [x for x in capsys.readouterr().out.splitlines() if "join S01>S02" in x]
    assert line.startswith("warn  S02: join S01>S02: ball is out of the picture at the end and "
                           "at floor by the door, at rest at the start")
    assert '"state_reason" on S02' in line


def test_state_reason_on_the_join_silences_it_and_a_keyed_reason_only_its_own(project, capsys):
    _refs(project)
    out = _state(ball={"at": "out"}, cup={"at": "table"})
    in_ = _state(ball={"at": "shelf"}, cup={"at": "floor"})
    _shots(project, [_clay_shot("S01", state_out=out),
                     _clay_shot("S02", state_in=in_, state_reason="an hour has passed")])
    build_prompts(project)
    assert "join S01>S02" not in capsys.readouterr().out

    _shots(project, [_clay_shot("S01", state_out=out),
                     _clay_shot("S02", state_in=in_, state_reason={"ball": "it rolled there"})])
    build_prompts(project)
    (line,) = [x for x in capsys.readouterr().out.splitlines() if "join S01>S02" in x]
    assert "cup" in line and "ball" not in line


def test_room_light_and_doors(project):
    found = continuity.differences({"light": "day", "doors": {"front": "open", "back": "closed"}},
                                   {"light": "night", "doors": {"front": "closed"}})
    assert _keys(found) == ["light", "front"]
    moved = continuity.differences({"room": "hall", "light": "day"}, {"room": "yard", "light": "night"})
    assert _keys(moved) == ["room"]
    assert continuity.differences({}, {"light": "night", "doors": {"front": "open"}}) == []


def test_entities_are_compared_only_when_both_sides_declare_them(project):
    assert continuity.differences(_state(ball={"at": "floor"}), {"light": "day"}) == []
    assert continuity.differences(_state(ball={"at": "floor"}), _state(ball={"at": "floor"})) == []
    assert _keys(continuity.differences(_state(), _state(ball={"at": "floor"}))) == ["ball"]
    assert continuity.differences(_state(ball={"at": "in"}), _state(ball={"at": "floor"})) == []


def _crossed(scene="hall", framing="Medium shot, static.", motion="moving", **kw):
    a = {"id": "S01", "scene": "hall", "camera": "Medium shot, static. {RESTYLE}",
         "state_out": _state(ball={"screen": "right", "motion": motion})}
    b = {"id": "S02", "scene": scene, "camera": framing,
         "state_in": _state(ball={"screen": "left", "motion": motion}), **kw}
    return any("comes in from screen left" in x for x in continuity.warnings({"shots": [a, b]}))


def test_leaving_one_side_and_entering_the_other_in_an_unchanged_setup_is_reported():
    assert _crossed()
    assert _crossed(framing="Wide shot, static.", chain=True)  # chained: the camera has not moved
    assert not _crossed(framing="Wide shot, static.")
    assert not _crossed(scene="yard")
    assert not _crossed(motion="rest")  # two things at rest on different sides are a screen difference, not a crossing


def test_a_film_without_states_has_no_join_lines(project, capsys):
    _refs(project)
    _shots(project, [_clay_shot("S01"), _clay_shot("S02")])
    build_prompts(project)
    assert "join " not in capsys.readouterr().out


@pytest.mark.parametrize("reason", [None, "it rolled"])
def test_a_join_warning_never_blocks(project, capsys, monkeypatch, reason):
    _refs(project)
    extra = {"state_reason": reason} if reason else {}
    _shots(project, [_clay_shot("S01", state_out={"light": "day"}),
                     _clay_shot("S02", state_in={"light": "night"}, **extra)])
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 0
    assert ("join S01>S02" in capsys.readouterr().out) is (reason is None)


def test_a_place_written_with_another_capital_is_the_same_place():
    assert continuity.differences(_state(ball={"at": "By the door"}), _state(ball={"at": "by the door "})) == []


def test_the_review_and_the_sheets_word_a_state_the_same_way():
    state = {"doors": {"back": "open"}, "entities": {"cup": {"at": "held:girl", "motion": "rest"}, "fox": {"at": "out"}}}
    lines = continuity.describe(state)
    assert lines == ["door back open", "cup: held by girl, at rest", "fox: out of the picture"]
    told = clip_review.plan_text({"shots": [{"id": "S01", "state_in": state}]}, "S01")
    assert "At the start: " + "; ".join(lines) in told
    moved = continuity.differences({"doors": {"back": "open"}, "entities": {"cup": {"at": "held:girl"}}},
                                   {"doors": {"back": "closed"}, "entities": {"cup": {"at": "table"}}})
    assert [d.text for d in moved] == ["door back open -> closed", "cup moved from held by girl to table"]

