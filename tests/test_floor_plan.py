import json
import math

import numpy as np
import pytest

from story_shorts import floor_plan
from story_shorts.project import ProjectError


def _plan(tmp_path, door=None, **room):
    spec = {"room": {"width": 400, "depth": 300, "wall": 12, **room},
            "openings": [{"wall": "bottom", "at": 100, "width": 90, "kind": "door", "key": "door", **(door or {})}]}
    f = tmp_path / "plan.json"
    f.write_text(json.dumps(spec), encoding="utf-8")
    return f


def _pixels(img):
    return np.asarray(img)


def test_a_door_without_swing_draws_no_arc_and_a_door_with_swing_does(tmp_path):
    _, plain, _ = floor_plan.build(_plan(tmp_path))
    _, swung, _ = floor_plan.build(_plan(tmp_path, {"swing": "in", "hinge": "left"}))
    assert (_pixels(plain) != _pixels(swung)).any()
    _, swung_out, _ = floor_plan.build(_plan(tmp_path, {"swing": "out", "hinge": "left"}))
    assert swung.tobytes() != swung_out.tobytes()


@pytest.mark.parametrize("wall", ["top", "bottom", "left", "right"])
def test_leaf_and_arc_go_the_way_the_plan_says(wall):
    """The open leaf runs from the hinge into the room (in) or away from it (out), on the hinge side seen from
    inside the room facing the door's wall."""
    spec = {"room": {"width": 400, "depth": 300, "wall": 12}}
    o = {"wall": wall, "at": 150, "width": 90, "kind": "door", "swing": "in", "hinge": "left"}
    hinge, tip, arc = floor_plan.door_swing(spec, o)
    # hinge on the inner face, tip one door width into the room
    inward = {"top": (0, 1), "bottom": (0, -1), "left": (1, 0), "right": (-1, 0)}[wall]
    assert np.allclose(np.subtract(tip, hinge), np.multiply(inward, 90))
    left_of_facing = {"top": (-1, 0), "bottom": (1, 0), "left": (0, 1), "right": (0, -1)}[wall]
    centre = {"top": (150, 0), "bottom": (150, 300), "left": (0, 150), "right": (400, 150)}[wall]
    assert np.allclose(np.subtract(hinge, centre), np.multiply(left_of_facing, 45))
    out = floor_plan.door_swing(spec, {**o, "swing": "out"})
    assert np.allclose(np.subtract(out[1], out[0]), np.multiply(inward, -90))
    right = floor_plan.door_swing(spec, {**o, "hinge": "right"})
    assert np.allclose(np.subtract(right[0], centre), np.multiply(left_of_facing, -45))
    # the arc is a quarter circle about the hinge, from the closed leaf's end to the open leaf's tip
    assert all(abs(np.hypot(*np.subtract(p, hinge)) - 90) < 1e-6 for p in arc)
    assert np.allclose(arc[-1], tip)


def _svg_numbers(svg, tag, stroke_width):
    import re

    pat = rf'<{tag} ([^>]*?)stroke="#3b332b" stroke-width="{stroke_width}"'
    return [{k: float(v) for k, v in re.findall(r'(\w+)="(-?[\d.]+)"', m)} for m in re.findall(pat, svg)]


@pytest.mark.parametrize("swing", ["in", "out"])
@pytest.mark.parametrize("hinge", ["left", "right"])
def test_drawn_leaf_runs_from_the_hinge_to_the_tip_on_the_right_side_of_the_wall(tmp_path, swing, hinge):
    door = {"swing": swing, "hinge": hinge}
    f = _plan(tmp_path, door)
    svg, _, _ = floor_plan.build(f)
    spec = json.loads(f.read_text(encoding="utf-8"))
    h, tip, _ = floor_plan.door_swing(spec, spec["openings"][0])
    (leaf,) = _svg_numbers(svg, "line", "1.4")
    assert (leaf["x1"], leaf["y1"]) == pytest.approx(h) and (leaf["x2"], leaf["y2"]) == pytest.approx(tip)
    # bottom wall: the room is above y = 300, the wall spans 300 to 312
    assert (tip[1] < 300) if swing == "in" else (tip[1] > 312)
    assert h[0] == pytest.approx(145 if hinge == "left" else 55)  # left seen from inside facing the bottom wall is +x


def test_svg_has_the_leaf_and_arc(tmp_path):
    svg, _, _ = floor_plan.build(_plan(tmp_path))
    svg2, _, _ = floor_plan.build(_plan(tmp_path, {"swing": "in", "hinge": "right"}))
    assert svg2.count("<line") > svg.count("<line")


def test_png_draws_the_open_leaf_where_the_plan_puts_it(tmp_path):
    f = _plan(tmp_path, {"swing": "out", "hinge": "left", "width": 120})
    _, img, _ = floor_plan.build(f)
    spec = json.loads(f.read_text(encoding="utf-8"))
    h, tip, _ = floor_plan.door_swing(spec, spec["openings"][0])
    margin = math.ceil(120 + 12 + 6)
    assert margin > floor_plan.MARGIN
    assert img.size == ((400 + 2 * margin) * 4, (300 + 2 * margin) * 4)  # the paper grows for an outward door
    mid = ((h[0] + tip[0]) / 2, (h[1] + tip[1]) / 2)
    px = img.getpixel((round((mid[0] + margin) * 4), round((mid[1] + margin) * 4)))
    assert all(abs(a - b) <= 3 for a, b in zip(px, (0x3B, 0x33, 0x2B)))  # ink: the open leaf, out in the margin
    assert 0 < (tip[1] + margin) * 4 < img.size[1]  # the tip is on the paper
    edge = np.asarray(img)
    paper = np.array([0xFB, 0xF9, 0xF4])
    assert (edge[0] == paper).all() and (edge[-1] == paper).all() and (edge[:, 0] == paper).all() and (edge[:, -1] == paper).all()


def test_an_inward_door_keeps_the_default_paper(tmp_path):
    _, img, _ = floor_plan.build(_plan(tmp_path, {"swing": "in", "hinge": "left"}))
    assert img.size == ((400 + 2 * floor_plan.MARGIN) * 4, (300 + 2 * floor_plan.MARGIN) * 4)


@pytest.mark.parametrize("bad", [{"swing": "sideways", "hinge": "left"}, {"swing": "in", "hinge": "middle"},
                                 {"swing": "in"}, {"hinge": "left"}, {"swing": 1, "hinge": "left"}])
def test_bad_swing_or_hinge_is_a_project_error(tmp_path, bad):
    with pytest.raises(ProjectError, match="door"):
        floor_plan.build(_plan(tmp_path, bad))


def test_notes_name_a_door_with_neither(tmp_path):
    spec = {"openings": [{"wall": "top", "at": 1, "width": 1, "kind": "door", "key": "front door"},
                         {"wall": "top", "at": 1, "width": 1, "kind": "door", "label": "Side door", "swing": "in", "hinge": "left"},
                         {"wall": "top", "at": 1, "width": 1, "kind": "window", "key": "window"}]}
    notes = floor_plan.door_notes(spec)
    assert len(notes) == 1 and "front door" in notes[0] and "swing" in notes[0] and "hinge" in notes[0]


def test_the_template_door_has_swing_and_hinge_and_explains_them():
    from conftest import PLUGIN

    f = PLUGIN / "src" / "story_shorts" / "templates" / "project" / "02_references" / "locations" / "_template" / "floor-plan.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    door = next(o for o in spec["openings"] if o["kind"] == "door")
    assert door["swing"] in ("in", "out") and door["hinge"] in ("left", "right")
    assert "swing" in spec["_how_to"] and "hinge" in spec["_how_to"] and "facing" in spec["_how_to"]
    floor_plan.door_swing(spec, door)


def test_job_prints_a_note_for_a_door_with_neither(project, capsys):
    from story_shorts.jobs import run_jobs
    from test_jobs import write_jobs

    spec = json.loads(_plan(project).read_text(encoding="utf-8"))
    (project / "plan.json").write_text(json.dumps(spec), encoding="utf-8")
    jobs = write_jobs(project, [{"id": "plan", "out": "set/plan.png", "floorplan": "plan.json"}])
    assert [x.status for x in run_jobs(project, jobs)] == ["built"]
    out = capsys.readouterr().out
    assert "plan" in out and "swing" in out and "hinge" in out and "door" in out


def test_job_with_a_bad_swing_fails_with_the_reason(project):
    from story_shorts.jobs import run_jobs
    from test_jobs import write_jobs

    (project / "plan.json").write_text(json.dumps({
        "room": {"width": 300, "depth": 200},
        "openings": [{"wall": "top", "at": 100, "width": 80, "kind": "door", "swing": "up", "hinge": "left"}]}), encoding="utf-8")
    jobs = write_jobs(project, [{"id": "plan", "out": "set/plan.png", "floorplan": "plan.json"}])
    (r,) = run_jobs(project, jobs)
    assert r.status == "fail" and "swing" in r.note


# ---------------------------------------------------------------- the door's threshold (#41)

def test_threshold_flush_and_sill_are_valid(tmp_path):
    for t in ("flush", {"height": 3, "depth": 12}, {"height": 0.5, "depth": 8.5}):
        floor_plan.build(_plan(tmp_path, {"swing": "in", "hinge": "left", "threshold": t}))
    floor_plan.build(_plan(tmp_path, {"threshold": "flush"}))  # a threshold needs no swing


@pytest.mark.parametrize("bad", ["raised", {"height": 3}, {"height": -1, "depth": 5}, {"height": 3, "depth": 0},
                                 {"height": 3, "depth": 5, "x": 1}, True, {"height": True, "depth": 1},
                                 {"height": "3", "depth": 5}, {"height": float("inf"), "depth": 5}, 3, None, []])
def test_bad_threshold_is_a_project_error(tmp_path, bad):
    with pytest.raises(ProjectError, match='door "door" has "threshold".*"flush" or \\{"height": cm, "depth": cm\\}'):
        floor_plan.build(_plan(tmp_path, {"swing": "in", "hinge": "left", "threshold": bad}))
    with pytest.raises(ProjectError, match='has "threshold"'):
        floor_plan.build(_plan(tmp_path, {"threshold": bad}))  # also on a door with no swing or hinge


def test_a_window_with_a_threshold_is_a_project_error(tmp_path):
    with pytest.raises(ProjectError, match='window "door" has a "threshold"; only doors do'):
        floor_plan.build(_plan(tmp_path, {"kind": "window", "threshold": "flush"}))


def test_threshold_notes_name_a_door_without_one_and_door_notes_stay_apart():
    spec = {"openings": [{"wall": "top", "at": 1, "width": 1, "kind": "door", "key": "front door",
                          "swing": "in", "hinge": "left"},
                         {"wall": "top", "at": 1, "width": 1, "kind": "door", "label": "Side door", "threshold": "flush"},
                         {"wall": "top", "at": 1, "width": 1, "kind": "window", "key": "window"}]}
    (note,) = floor_plan.threshold_notes(spec)
    assert 'door "front door" has no "threshold"' in note and '"flush"' in note and "height" in note
    assert floor_plan.door_notes(spec) == floor_plan.door_notes({"openings": [spec["openings"][1]]}) \
        and len(floor_plan.door_notes(spec)) == 1  # the second door lacks swing and hinge only


def test_the_annotated_svg_says_the_threshold_and_the_raster_is_unchanged(tmp_path):
    svg, plain, _ = floor_plan.build(_plan(tmp_path, {"swing": "in", "hinge": "left"}))
    assert "threshold" not in svg and "sill" not in svg
    svg_flush, flush, _ = floor_plan.build(_plan(tmp_path, {"swing": "in", "hinge": "left", "threshold": "flush"}))
    svg_sill, sill, _ = floor_plan.build(_plan(tmp_path, {"swing": "in", "hinge": "left",
                                                          "threshold": {"height": 3, "depth": 12}}))
    assert ">threshold flush<" in svg_flush and ">sill 3 cm high x 12 cm deep<" in svg_sill
    assert plain.tobytes() == flush.tobytes() == sill.tobytes() and plain.size == flush.size
    for wall in ("top", "left", "right"):  # the text is drawn on every wall
        svg_w, _, _ = floor_plan.build(_plan(tmp_path, {"wall": wall, "threshold": "flush"}))
        assert ">threshold flush<" in svg_w


def test_job_prints_a_note_for_a_door_without_a_threshold(project, capsys):
    from story_shorts.jobs import run_jobs
    from test_jobs import write_jobs

    spec = json.loads(_plan(project, {"swing": "in", "hinge": "left"}).read_text(encoding="utf-8"))
    (project / "plan.json").write_text(json.dumps(spec), encoding="utf-8")
    jobs = write_jobs(project, [{"id": "plan", "out": "set/plan.png", "floorplan": "plan.json"}])
    assert [x.status for x in run_jobs(project, jobs)] == ["built"]
    out = capsys.readouterr().out
    assert "note   plan:" in out and 'has no "threshold"' in out and "door" in out
    spec["openings"][0]["threshold"] = "flush"
    (project / "plan.json").write_text(json.dumps(spec), encoding="utf-8")
    jobs = write_jobs(project, [{"id": "plan2", "out": "set/plan2.png", "floorplan": "plan.json"}])
    run_jobs(project, jobs)
    assert "threshold" not in capsys.readouterr().out


def test_the_template_door_has_a_flush_threshold_and_explains_it():
    from conftest import PLUGIN

    f = PLUGIN / "src" / "story_shorts" / "templates" / "project" / "02_references" / "locations" / "_template" / "floor-plan.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    door = next(o for o in spec["openings"] if o["kind"] == "door")
    assert door["threshold"] == "flush" and floor_plan.threshold_notes(spec) == []
    assert '"threshold"' in spec["_how_to"] and "flush" in spec["_how_to"] and "height" in spec["_how_to"]

