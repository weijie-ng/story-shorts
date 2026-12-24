"""The order in which a paid shot, edit or group refuses: route reasons, the stop after rejected results, the command's
approvals, then the prompt and reference gate. A dry run says every one of them."""
import json

import pytest
from conftest import spend_lines
from fakes import FakeVideo
from helpers import _refs, _shots
from helpers_group import build_group_film
from test_shot import _blender_film, _fake_clay, _list_frames, _shot, build_film, keep

from story_shorts import group_take, outcomes, spend, take_cmd
from story_shorts.edit import run_edit
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts
from story_shorts.shot import run_shot

ROUTE = "warn  01_story/brief.md says"
STOP = "warn  {} has 2 rejected paid results"
GATE = "a real run would be refused: the prompt has blocking finding"


def _rejected(root, sid):
    """Two paid results of `sid` recorded as rejected."""
    for n in (8, 9):
        item = f"{sid}_T0{n}_360p"
        spend.record(root, "shot", item, 0.1, "openrouter")
        outcomes.record_outcome(root, item, "rejected", "anatomy", "six fingers")


def _photoreal(root):
    (root / "01_story" / "brief.md").write_text("- **Film kind:** photoreal\n", encoding="utf-8")


def _give_reasons(root):
    path = root / "05_prompts" / "shots.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    for shot in spec["shots"]:
        shot.setdefault("route", "blender")
        shot["route_reason"] = "nothing to block"
    path.write_text(json.dumps(spec), encoding="utf-8")


def _in_order(out, *parts):
    places = [out.index(p) for p in parts]
    assert places == sorted(places), out


def test_a_frames_shot_refuses_in_one_order_and_a_dry_run_says_all(film, capsys):
    build_film(film, [_shot("S02", mode="F2V", frames=["S02_start", "S02_end"], action="Hero never smiles.")])
    _list_frames(film)
    _rejected(film, "S02")
    _photoreal(film)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="not approved"):
        run_shot(film, "S02", video=fake, dry_run=True)
    _in_order(capsys.readouterr().out, ROUTE, STOP.format("S02"), GATE)
    for match, settle in (("route_reason", lambda: _give_reasons(film)),
                          ("2 rejected paid results", lambda: take_cmd.add_cause(film, "S02", "a", "prompt")),
                          ("frames that are not approved", lambda: _list_frames(film, approve_names=["S02_start",
                                                                                                    "S02_end"])),
                          ("blocking finding", lambda: None)):
        with pytest.raises(ProjectError, match=match):
            run_shot(film, "S02", video=fake)
        settle()
    assert fake.calls == [] and len(spend_lines(film)) == 2


def test_a_clay_shot_refuses_in_one_order_and_a_dry_run_says_all(film, capsys):
    _blender_film(film, attach=["characters/hero/character-sheet"], action="Hero never hops.")
    _fake_clay(film, approved=False, clip=False)
    _rejected(film, "S04")
    _photoreal(film)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="clay is not approved"):
        run_shot(film, "S04", video=fake, dry_run=True)
    _in_order(capsys.readouterr().out, ROUTE, STOP.format("S04"), GATE)
    _give_reasons(film)
    with pytest.raises(ProjectError, match="2 rejected paid results"):
        run_shot(film, "S04", video=fake)
    take_cmd.add_cause(film, "S04", "a", "blocking")
    with pytest.raises(ProjectError, match="clay is not approved"):
        run_shot(film, "S04", video=fake)
    _fake_clay(film, clip=False)
    with pytest.raises(ProjectError, match="blocking finding"):
        run_shot(film, "S04", video=fake)
    assert fake.calls == []


def test_a_group_refuses_in_one_order_and_a_dry_run_says_all(film, capsys):
    build_group_film(film, mode="F2V")
    _list_frames(film, names=["S01_start"])
    _rejected(film, "S02")
    _photoreal(film)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="not approved"):
        group_take.run_group(film, "G01", video=fake, dry_run=True)
    out = capsys.readouterr().out
    _in_order(out, ROUTE, STOP.format("S02"), "note: G01 sends its frames only", "animatic gate")
    with pytest.raises(ProjectError, match="route_reason"):
        group_take.run_group(film, "G01", video=fake)
    _give_reasons(film)
    with pytest.raises(ProjectError, match="2 rejected paid results"):
        group_take.run_group(film, "G01", video=fake)
    take_cmd.add_cause(film, "S02", "a", "prompt")
    with pytest.raises(ProjectError, match="frames that are not approved"):
        group_take.run_group(film, "G01", video=fake)
    assert fake.calls == []


def test_an_edit_wants_the_route_reason_before_it_says_stop(film, capsys):
    build_film(film, [_shot("S01", attach=["hero"])], extra_frames=())
    keep(film, "S01")
    _rejected(film, "S01")
    _photoreal(film)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="route_reason"):
        run_edit(film, "S01", "T01", instruction="x", video=fake)
    _give_reasons(film)
    with pytest.raises(ProjectError, match="2 rejected paid results"):
        run_edit(film, "S01", "T01", instruction="x", video=fake)
    assert fake.calls == []


def test_a_shot_whose_route_changed_since_prompts_is_told_to_run_prompts(film, capsys):
    """Everything after this would answer for the route the shot has left, such as asking for a clay approval."""
    (film / "02_references" / "hero.png").write_bytes(b"x")
    _refs(film)
    _shots(film, [_shot("S01", route="blender", attach=["hero"])])
    build_prompts(film)
    _shots(film, [_shot("S01", route="driver", attach=["hero"])])
    with pytest.raises(ProjectError, match="built for the blender route, but .* on the driver route: run "
                                           "`story-shorts prompts`"):
        run_shot(film, "S01", dry_run=True)
