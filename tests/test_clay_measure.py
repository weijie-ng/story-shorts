"""The Blender half of the clay measurement: render_clay.py --measure-spec writes measure.json.

Everything here runs headless Blender (marked `blender`). Stand-in .blends and a shot .blend are built in a tmp dir
from generic names: a thin box per character, appended through the real append_collection."""
import hashlib
import json
import math
from pathlib import Path

import pytest

from story_shorts import blender as bl
from story_shorts import clay
from story_shorts import clay_check as cc
from story_shorts.clay_values import PALETTE, check_spec, luma
from story_shorts.project import ProjectError

def _have_blender():
    try:
        bl.find_blender(None)
        return True
    except ProjectError:
        return False


pytestmark = [pytest.mark.blender, pytest.mark.skipif(not _have_blender(), reason="no Blender found")]

BOX = """
import bpy
def clear():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)
def box(name, h, x=0.0, y=0.0, w=0.3, coll=None):
    # a thin box, feet on z = 0, so its projection is the analytic one
    hw, hd = w / 2, 0.01
    v = [(-hw, -hd, 0), (hw, -hd, 0), (hw, hd, 0), (-hw, hd, 0), (-hw, -hd, h), (hw, -hd, h), (hw, hd, h), (-hw, hd, h)]
    f = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(v, [], f)
    o = bpy.data.objects.new(name, me)
    o.location = (x, y, 0)
    (coll or bpy.context.scene.collection).objects.link(o)
    return o
def character(name, h):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    box(name + "_body", h, coll=c)
    return c
"""

STANDINS = BOX + """
import sys
out = sys.argv[sys.argv.index('--') + 1]
for name, h in (("mira", 0.60), ("chaser", 0.90)):
    clear()
    character(name, h)
    bpy.ops.wm.save_as_mainfile(filepath=f"{out}/{name}.blend")
"""

SHOT = BOX + """
import json, math, sys
from story_shorts.blender_lib import scene as clay_scene
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
mira = clay_scene.append_collection(f"{out}/mira.blend", "mira")
mira.name = "cast_a"  # renamed away from the folder name: only the stamp finds it
chaser = clay_scene.append_collection(f"{out}/chaser.blend", "chaser")
chaser2 = clay_scene.append_collection(f"{out}/chaser.blend", "chaser")  # renamed chaser.001
chaser2.hide_render = True
for o in mira.objects: o.location = (0, 0, 0)
for o in chaser.objects: o.location = (1.0, 2.0, 0)
for o in chaser2.objects: o.location = (5.0, 2.0, 0)
stamps = {c.name: c.get(clay_scene.SOURCE_KEY) for c in (mira, chaser, chaser2)}
json.dump(stamps, open(f"{out}/stamps.json", "w"))
# a keyed hide_render on the chaser: hidden on frames 5 to 8
cb = chaser.objects[0]
for fr, hide in ((1, False), (5, True), (9, False)):
    cb.hide_render = hide
    cb.keyframe_insert("hide_render", frame=fr)
# hero: a hand-built collection (no stamp) that walks back past the camera
hero = bpy.data.collections.new("hero")
sc.collection.children.link(hero)
hb = box("hero_body", 1.0, x=-1.0, coll=hero)
hb.location.y = 0.0
hb.keyframe_insert("location", frame=1)
hb.location.y = -12.0
hb.keyframe_insert("location", frame=24)
# edge: loose objects named edge_*, half out of the right side of the frame at depth 6 (half width 2.16 m)
box("edge_body", 0.5, x=2.16, y=0.0, w=0.3)
def cam(name, y):
    c = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    sc.collection.objects.link(c)
    c.location = (0, y, 1)
    c.rotation_euler = (math.radians(90), 0, 0)
    return c
c1, c2 = cam("Cam1", -6.0), cam("Cam2", -3.0)
sc.camera = c1
m1, m2 = sc.timeline_markers.new("a", frame=1), sc.timeline_markers.new("b", frame=13)
m1.camera, m2.camera = c1, c2
sc.frame_start, sc.frame_end = 1, 24
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/shot.blend")
"""

PROJECTION = """
import json, sys, bpy
from bpy_extras.object_utils import world_to_camera_view
from story_shorts.blender_lib import clay_measure, scene as clay_scene
out = sys.argv[sys.argv.index('--') + 1]
sc = bpy.context.scene
clay_scene.setup_output(sc, "16:9", "360p")
sc.frame_set(1)
ctx = clay_measure.begin(sc, f"{out}/spec.json", {}, 2)
row = clay_measure.sample(ctx, 1)
ref = []
for o in [o for o in sc.objects if o.name.startswith("hero_body")]:
    for v in o.data.vertices:
        p = world_to_camera_view(sc, sc.camera, o.matrix_world @ v.co)
        ref.append((p.x, 1.0 - p.y, p.z))
xs, ys = [r[0] for r in ref], [r[1] for r in ref]
json.dump({"box": row["chars"]["hero"]["box"], "ref": [min(xs), min(ys), max(xs), max(ys)],
           "depth": row["chars"]["hero"]["depth_m"], "ref_depth": sum(r[2] for r in ref) / len(ref)}, open(f"{out}/projection.json", "w"))
"""

FORCED = """
import importlib.util, sys
from story_shorts.blender_lib import clay_measure
def boom(ctx, local):
    raise RuntimeError("forced measurement failure")
clay_measure.sample = boom
args = sys.argv[sys.argv.index('--') + 1:]
spec = importlib.util.spec_from_file_location("render_clay_under_test", args[0])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
sys.exit(mod.main(args[1:]))
"""

VALUES = {"background": 0.85, "lighting": "flat", "rules": [
    {"match": "mira*", "role": "hero", "grey": 0.12}, {"match": "chaser*", "role": "chase", "grey": 0.3},
    {"match": "hero*", "role": "extra", "grey": 0.5}, {"match": "edge*", "role": "rock", "grey": 0.65}]}
SPEC = {"characters": ["mira", "chaser", "hero", "edge", "nobody"], "exclude": []}
FOCAL_MM, SENSOR_MM = 50.0, 36.0


def _run(tmp, script_text, name, blend=None, args=()):
    script = tmp / name
    script.write_text(script_text, encoding="utf-8")
    return bl.run_blender(None, script, blend, [str(a) for a in args])


def _render(tmp, out, extra=(), script=None):
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "values.json", *extra]
    if script is None:
        return bl.run_blender(None, clay.SCRIPT, tmp / "shot.blend", [str(a) for a in args])
    return bl.run_blender(None, tmp / "forced.py", tmp / "shot.blend", [str(clay.SCRIPT), *[str(a) for a in args]])


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_measure")
    assert _run(tmp, STANDINS, "standins.py", None, [tmp.as_posix()]) == 0
    assert _run(tmp, SHOT, "shot.py", None, [tmp.as_posix()]) == 0
    (tmp / "values.json").write_text(json.dumps(VALUES), encoding="utf-8")
    (tmp / "spec.json").write_text(json.dumps(SPEC), encoding="utf-8")
    (tmp / "forced.py").write_text(FORCED, encoding="utf-8")
    out = tmp / "run"
    assert _render(tmp, out, ["--measure-spec", tmp / "spec.json"]) == 0
    return tmp, out, json.loads((out / "measure.json").read_text(encoding="utf-8"))


def _h(size, height, depth):
    """Frame fraction (of the height) of a vertical extent `height` at `depth`, 50 mm lens on a 36 mm sensor."""
    return height * (FOCAL_MM / SENSOR_MM * size[0]) / depth / size[1]


def _close(a, b, tol=0.03):
    return abs(a - b) <= tol * abs(b)


def test_measure_json_sits_beside_render_json(built):
    tmp, out, m = built
    assert (out / "render.json").is_file() and (out / "measure.json").is_file()
    assert len(list(out.glob("clay_*.png"))) == 12
    assert m["schema"] == 1 and m["frame_start"] == 1 and m["step"] == 2 and m["size"] == [640, 360]
    assert m["unit_scale"] == 1.0 and m["camera_names"] == ["Cam1", "Cam2"]
    assert [d["frame"] for d in m["drawings"]] == list(range(1, 24, 2))
    assert [d["i"] for d in m["drawings"]] == list(range(12))
    assert m["drawings"][3]["t"] == pytest.approx(6 / 24, abs=1e-3)
    assert m["set_objects"] == {}
    assert "vis_size" not in m and "vis_error" not in m  # no mass survives: no visible-area pass
    assert all("cam_pv" not in d and "movers" not in d and "cover" not in d for d in m["drawings"])


def test_no_measure_spec_writes_no_measure_json(built):
    tmp, _, _ = built
    out = tmp / "plain"
    assert _render(tmp, out) == 0
    assert (out / "render.json").is_file() and not (out / "measure.json").exists()
    assert len(list(out.glob("clay_*.png"))) == 12


def test_characters_are_found_by_stamp_name_or_prefix(built):
    tmp, _, m = built
    assert json.loads((tmp / "stamps.json").read_text()) == {"cast_a": "mira", "chaser": "chaser",
                                                              "chaser.001": "chaser"}
    ch = m["characters"]
    assert ch["mira"]["found_by"] == "stamp" and ch["mira"]["instances"] == ["cast_a"]
    assert ch["chaser"]["found_by"] == "stamp" and ch["chaser"]["instances"] == ["chaser", "chaser.001"]
    assert "first (chaser)" in ch["chaser"]["note"]
    assert ch["hero"]["found_by"] == "collection" and ch["edge"]["found_by"] == "prefix"
    assert ch["nobody"]["unmeasured"] is True and ch["nobody"]["instances"] == []
    assert all(not ch[n]["unmeasured"] for n in ("mira", "chaser", "hero", "edge"))
    assert "nobody" not in m["drawings"][0]["chars"]


def test_height_depth_and_ratio_match_the_analytic_projection(built):
    _, _, m = built
    d0 = m["drawings"][0]
    assert d0["camera"] == "Cam1"
    mira, chaser = d0["chars"]["mira"], d0["chars"]["chaser"]
    assert _close(mira["h"], _h(m["size"], 0.60, 6.0)) and _close(chaser["h"], _h(m["size"], 0.90, 8.0))
    assert mira["depth_m"] == pytest.approx(6.0, abs=0.01) and chaser["depth_m"] == pytest.approx(8.0, abs=0.01)
    assert mira["visible"] and not mira["behind"] and mira["seen"] == pytest.approx(1.0)
    assert _close(chaser["h"] / mira["h"], (0.90 / 8.0) / (0.60 / 6.0))
    assert mira["box_source"] == "verts"
    assert "feet" not in mira  # no part of mira is named like a foot
    assert mira["world"][2] == pytest.approx(0.30, abs=0.01) and mira["ext_m"][2] == pytest.approx(0.60, abs=0.01)
    assert mira["depth_near_m"] == pytest.approx(5.99, abs=0.02)
    assert 0.0 < mira["box"][1] < mira["box"][3] < 1.0 and mira["box"][0] < 0.5 < mira["box"][2]


def test_a_marker_bound_camera_is_used_from_its_drawing(built):
    _, _, m = built
    rows = m["drawings"]
    assert [r["camera"] for r in rows] == ["Cam1"] * 6 + ["Cam2"] * 6
    mira = rows[6]["chars"]["mira"]  # local frame 13, the marker's frame
    assert mira["depth_m"] == pytest.approx(3.0, abs=0.01)
    assert _close(mira["h"], _h(m["size"], 0.60, 3.0))
    assert rows[6]["chars"]["chaser"]["depth_m"] == pytest.approx(5.0, abs=0.01)


def test_a_keyed_hide_render_drawing_is_not_visible(built):
    _, _, m = built
    visible = [r["chars"]["chaser"]["visible"] for r in m["drawings"]]
    assert visible[:2] == [True, True] and visible[2:4] == [False, False] and visible[4] is True
    hidden = m["drawings"][2]["chars"]["chaser"]
    assert hidden["box"] is None and hidden["h"] is None and hidden["behind"] is False
    assert m["drawings"][2]["chars"]["mira"]["visible"] is True


def test_a_character_behind_the_camera_has_no_box(built):
    _, _, m = built
    first, last = m["drawings"][0]["chars"]["hero"], m["drawings"][-1]["chars"]["hero"]
    assert first["behind"] is False and first["box"] is not None
    assert last["behind"] is True and last["box"] is None and last["h"] is None and last["seen"] is None
    assert last["visible"] is True and last["depth_m"] < 0


def test_a_character_half_out_of_frame_is_partly_seen(built):
    _, _, m = built
    edge = m["drawings"][0]["chars"]["edge"]
    assert 0.3 < edge["seen"] < 0.7 and edge["box"][2] > 1.0
    assert m["drawings"][6]["chars"]["edge"]["seen"] < 0.05  # the nearer second camera: entirely out of frame


def test_the_projection_agrees_with_world_to_camera_view(built):
    tmp, _, _ = built
    assert bl.run_blender(None, _script(tmp, PROJECTION, "projection.py"), tmp / "shot.blend", [tmp.as_posix()]) == 0
    r = json.loads((tmp / "projection.json").read_text())
    assert r["box"] == pytest.approx(r["ref"], abs=2e-3)
    assert r["depth"] == pytest.approx(r["ref_depth"], abs=1e-2)


def _script(tmp, text, name):
    p = tmp / name
    p.write_text(text, encoding="utf-8")
    return p


def test_a_measurement_exception_still_renders(built):
    tmp, _, _ = built
    out = tmp / "forced_run"
    assert _render(tmp, out, ["--measure-spec", tmp / "spec.json"], script=True) == 0
    assert len(list(out.glob("clay_*.png"))) == 12 and (out / "render.json").is_file()
    data = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    assert data["schema"] == 1 and "forced measurement failure" in data["error"] and "drawings" not in data


def test_an_unreadable_measure_spec_still_renders(built):
    tmp, _, _ = built
    out = tmp / "bad_spec"
    assert _render(tmp, out, ["--measure-spec", tmp / "no-such-spec.json"]) == 0
    assert len(list(out.glob("clay_*.png"))) == 12
    assert "error" in json.loads((out / "measure.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- end to end: run_clay, the report and the gate

E2E_SHOT = BOX + """
import math, sys
from story_shorts.blender_lib import scene as clay_scene
out, blend = sys.argv[sys.argv.index('--') + 1:]
clear()
sc = bpy.context.scene
clay_scene.append_collection(f"{out}/mira.blend", "mira")
chaser = clay_scene.append_collection(f"{out}/chaser.blend", "chaser")
for o in chaser.objects:
    o.location = (1.0, 2.0, 0)  # 2 m behind mira: it reads about 1.07 times mira's height, the plan asks 1.3
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (0, -6, 1)
cam.rotation_euler = (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 6
bpy.ops.wm.save_as_mainfile(filepath=blend)
"""


@pytest.mark.ffmpeg
def test_run_clay_measures_gates_and_rechecks_without_blender(film, tmp_path, monkeypatch):
    """The real chain: Blender measures during the render, the report is bound to the mp4, approve refuses a
    clay that misses the plan, an override is recorded, and a changed plan is re-checked with no Blender."""
    from cast import write_cast
    from story_shorts.approvals import approve

    stand = tmp_path / "standins"
    stand.mkdir()
    assert _run(tmp_path, STANDINS, "standins.py", None, [stand.as_posix()]) == 0
    write_cast(film, {"S04": ["mira", "chaser"]})
    shots = film / "05_prompts" / "shots.json"

    def plan(ask):
        spec = json.loads(shots.read_text(encoding="utf-8"))
        spec["shots"][0]["clay_checks"] = {"sizes": [{"bigger": "chaser", "than": "mira", "min_ratio": ask}]}
        shots.write_text(json.dumps(spec), encoding="utf-8")

    plan(1.3)
    p = clay.clay_paths(film, "S04")
    p.blend.parent.mkdir(parents=True, exist_ok=True)
    assert _run(tmp_path, E2E_SHOT, "e2e_shot.py", None, [stand.as_posix(), p.blend.as_posix()]) == 0
    (film / "03_blender" / "clay-values.json").write_text(json.dumps(VALUES), encoding="utf-8")

    mp4 = clay.run_clay(film, "S04")
    sha = hashlib.sha256(mp4.read_bytes()).hexdigest()
    rep = json.loads((film / "qc/clay/S04.json").read_text(encoding="utf-8"))
    assert rep["measured"] is True and rep["clay_sha256"] == sha and rep["measured_by"] == "render"
    assert rep["characters"]["mira"]["found_by"] == "stamp" and len(rep["drawings"]) == 3
    ratio = rep["drawings"][0]["chars"]["chaser"]["h"] / rep["drawings"][0]["chars"]["mira"]["h"]
    assert ratio == pytest.approx((0.90 / 8.0) / (0.60 / 6.0), rel=0.03)
    [flag] = rep["checks"]["flags"]
    assert flag["id"] == "S04:size:chaser>mira" and flag["severity"] == "high"

    with pytest.raises(ProjectError, match="must-fix"):
        approve(film, "S04:clay")
    approve(film, "S04:clay", "the director accepts a smaller chaser")
    data = json.loads(p.json.read_text(encoding="utf-8"))
    assert data["approved_hash"] == sha
    assert data["check_override"] == {"reason": "the director accepts a smaller chaser", "flags": [flag["id"]]}

    def no_blender(*a, **k):
        raise AssertionError("check-clay must not start Blender")

    monkeypatch.setattr(bl, "run_blender", no_blender)
    monkeypatch.chdir(film)
    plan(1.02)
    from story_shorts.cli import main

    assert main(["check-clay", "S04"]) == 0
    rep = json.loads((film / "qc/clay/S04.json").read_text(encoding="utf-8"))
    assert rep["checks"]["flags"] == [] and rep["clay_sha256"] == sha


# ---------------------------------------------------------------- facing (#23)

FACING_SHOT = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
def linear(o):
    for layer in o.animation_data.action.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                for fc in cb.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = 'LINEAR'
def empty(name, coll, parent=None, y=0.0, yaw=0.0):
    e = bpy.data.objects.new(name, None)
    coll.objects.link(e)
    e.parent = parent
    e.location = (0, 0 if parent else y, 0)
    e.rotation_euler = (0, 0, math.radians(yaw))
    return e
def walker(name, y, root_yaw=0.0, with_root=True):
    # <name>_root (an empty, local -Y forward) with the <name>_body mesh under it, both at (0, y, 0)
    c = bpy.data.collections.new(name)
    sc.collection.children.link(c)
    body = box(name + "_body", 0.5, coll=c)
    if with_root:
        root = empty(name + "_root", c, y=y, yaw=root_yaw)
        body.parent = root
    else:
        body.location = (0, y, 0)
    return c, body
walker("mira", 0.0, 90.0)       # yaw +90 about Z: -Y becomes +X, profile facing screen right
walker("chaser", 2.0, -90.0)    # profile left
c, body = walker("hero", 4.0, 0.0)   # the root says front, the facing empty says +90 and wins
empty("hero_facing", c, parent=body.parent, yaw=90.0)
c, body = walker("rock", 6.0, 0.0)   # the turn is keyed on the body only
body.rotation_euler = (0, 0, 0)
body.keyframe_insert("rotation_euler", frame=1)
body.rotation_euler = (0, 0, math.radians(90))
body.keyframe_insert("rotation_euler", frame=12)
linear(body)
c, body = walker("pal", 8.0, 0.0, with_root=False)   # no root and no facing: the body alone carries it
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (0, -6, 1)
cam.rotation_euler = (math.radians(90), 0, 0)
cam.keyframe_insert("location", frame=1)
cam.location = (6, -6, 1)
cam.keyframe_insert("location", frame=12)
linear(cam)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 12
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/facing.blend")
"""


@pytest.fixture(scope="module")
def faced(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_facing")
    assert _run(tmp, FACING_SHOT, "facing_shot.py", None, [tmp.as_posix()]) == 0
    (tmp / "values.json").write_text(json.dumps({"background": 0.85, "lighting": "flat", "rules": [
        {"match": "*", "role": "any", "grey": 0.4}]}), encoding="utf-8")
    (tmp / "spec.json").write_text(json.dumps({"characters": ["mira", "chaser", "hero", "rock", "pal", "nobody"],
                                               "exclude": []}), encoding="utf-8")
    out = tmp / "run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "values.json",
            "--measure-spec", tmp / "spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "facing.blend", [str(a) for a in args]) == 0
    return json.loads((out / "measure.json").read_text(encoding="utf-8"))


def _angle(m, name, i=0):
    c = m["drawings"][i]["chars"][name]
    return c["facing_deg"], c["facing_label"]


def test_root_yaw_plus_and_minus_90_give_profile_right_and_left(faced):
    assert _angle(faced, "mira") == (pytest.approx(90, abs=0.1), "profile_right")
    assert _angle(faced, "chaser") == (pytest.approx(-90, abs=0.1), "profile_left")
    assert faced["characters"]["mira"]["facing_source"] == "mira_body"  # the body comes before the root; it carries the root yaw too
    assert faced["characters"]["chaser"]["facing_source"] == "chaser_body"


def test_a_facing_empty_overrides_the_root(faced):
    assert _angle(faced, "hero") == (pytest.approx(90, abs=0.1), "profile_right")
    assert faced["characters"]["hero"]["facing_source"] == "hero_facing"


def test_a_turn_keyed_on_the_body_only_is_picked_up(faced):
    from story_shorts import clay_geometry as geo

    assert faced["characters"]["rock"]["facing_source"] == "rock_body"
    rows = faced["drawings"]
    got = [d["chars"]["rock"]["facing_deg"] for d in rows]
    assert got[0] == pytest.approx(0, abs=0.1)
    for d, g in zip(rows, got):  # the body yaw is keyed 0 to 90 over frames 1 to 12, the camera moves along x
        k = (d["frame"] - 1) / 11
        yaw = math.radians(90 * k)
        want = geo.facing_deg((math.sin(yaw), -math.cos(yaw), 0), (0, 6, 0), (6 * k, -6, 1))
        assert g == pytest.approx(want, abs=0.3)
    assert got[-1] > got[0] + 40


def test_a_character_with_no_root_uses_its_body_and_a_missing_one_is_unmeasured(faced):
    assert faced["characters"]["pal"]["facing_source"] == "pal_body"
    assert faced["characters"]["nobody"]["unmeasured"] and faced["characters"]["nobody"]["facing_source"] is None


def test_a_moving_camera_changes_the_angle_between_drawings(faced):
    from story_shorts import clay_geometry as geo

    rows = faced["drawings"]
    assert _angle(faced, "pal", 0)[0] == pytest.approx(0, abs=0.1)
    cam_x = 6 * (rows[-1]["frame"] - 1) / 11  # linear from 0 at frame 1 to 6 at frame 12
    expected = geo.facing_deg((0, -1, 0), (0, 8, 0), (cam_x, -6, 1))
    assert _angle(faced, "pal", len(rows) - 1)[0] == pytest.approx(expected, abs=0.3)
    assert expected < -10  # the camera swung right, so the body now reads turned to its left


# ---------------------------------------------------------------- the set: kinds and masses (#24)

SET_SHOT = BOX + """
import math, sys, bmesh
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
character("mira", 0.60)
def slab(name, w, d, h, x, y, z=0.0):
    # a box w wide (x), d deep (y), h high (z) with its feet at z, centred on x, y
    o = box(name, h, x=x, y=y, w=w)
    for v in o.data.vertices:
        v.co.y *= d / 0.02
    o.location.z = z
    return o
def plane(name, size, y=0.0, z=0.0):
    me = bpy.data.meshes.new(name)
    h = size / 2
    me.from_pydata([(-h, -h, 0), (h, -h, 0), (h, h, 0), (-h, h, 0)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new(name, me)
    o.location = (0, y, z)
    sc.collection.objects.link(o)
    return o
plane("floor_big", 40.0)             # flat and wide: ground by shape, though its role is not ground
plane("lawn_patch", 1.0, y=-1.0)     # small, so only its role says ground
slab("log_a", 3.0, 0.4, 1.0, 0.0, -2.0)    # 4 m from the camera, covers the lower frame
slab("rock_a", 1.0, 1.0, 1.0, 0.0, 3.0)    # 9 m, behind the log; the log and the rock share a grey
slab("stump_a", 0.5, 0.5, 1.0, 0.0, 3.0)   # same place as the rock, another role and grey
bm = bmesh.new()
bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=100.0)
me = bpy.data.meshes.new("sky_dome")
bm.to_mesh(me)
sky = bpy.data.objects.new("sky_dome", me)
sc.collection.objects.link(sky)
kite = slab("kite_a", 0.4, 0.4, 0.4, -1.5, 0.0, z=1.5)  # keyed across the frame
kite.keyframe_insert("location", frame=1)
kite.location.x = 1.5
kite.keyframe_insert("location", frame=12)
trap = plane("trap_panel", 1.0, y=-1.5, z=0.01)   # a floor panel that slides 1 m: its role says ground
trap.keyframe_insert("location", frame=1)
trap.location.x = 1.0
trap.keyframe_insert("location", frame=12)
wide = plane("floor_slide", 12.0, y=-0.5, z=0.02)  # flat and wide by shape, and it slides
wide.keyframe_insert("location", frame=1)
wide.location.x = 1.0
wide.keyframe_insert("location", frame=12)
slab("tag_flag", 0.4, 0.4, 0.4, 1.0, -1.0)    # named in the exclude globs
slab("ghost_a", 0.4, 0.4, 0.4, -1.0, -1.0)     # its rule says measure false
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (0, -6, 1)
cam.rotation_euler = (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 12
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/set.blend")
"""

SET_VALUES = {"background": 0.85, "lighting": "flat", "rules": [
    {"match": "mira*", "role": "hero", "grey": 0.12},
    {"match": "floor*", "role": "set", "grey": 0.5}, {"match": "lawn*", "role": "ground", "grey": 0.4},
    {"match": "trap*", "role": "ground", "grey": 0.4}, {"match": "log*", "role": "set", "grey": 0.5}, {"match": "rock*", "role": "set", "grey": 0.5},
    {"match": "stump*", "role": "post", "grey": 0.7}, {"match": "sky*", "role": "sky", "grey": 0.95},
    {"match": "kite*", "role": "prop", "grey": 0.3}, {"match": "tag*", "role": "tag", "grey": 0.2},
    {"match": "ghost*", "role": "ghost", "grey": 0.25, "measure": False}]}


COLOUR_SET_VALUES = {**SET_VALUES, "rules": [
    {"match": r["match"], "role": "set", "colour": "green"} if r["match"] in ("floor*", "log*", "rock*") else r
    for r in SET_VALUES["rules"]]}


def _measure_set(tmp_path_factory, name, values):
    tmp = tmp_path_factory.mktemp(name)
    assert _run(tmp, SET_SHOT, "set_shot.py", None, [tmp.as_posix()]) == 0
    stand = tmp / "stand"
    stand.mkdir()
    assert _run(tmp, STANDINS, "standins.py", None, [stand.as_posix()]) == 0
    (tmp / "values.json").write_text(json.dumps(values), encoding="utf-8")
    (tmp / "spec.json").write_text(json.dumps({"characters": ["mira"], "exclude": ["tag*"]}), encoding="utf-8")
    out = tmp / "run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "values.json",
            "--measure-spec", tmp / "spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "set.blend", [str(a) for a in args]) == 0
    return json.loads((out / "measure.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def set_measure(tmp_path_factory):
    return _measure_set(tmp_path_factory, "clay_set", SET_VALUES)


@pytest.fixture(scope="module")
def colour_set_measure(tmp_path_factory):
    assert check_spec(COLOUR_SET_VALUES) == []
    return _measure_set(tmp_path_factory, "clay_set_colour", COLOUR_SET_VALUES)


def test_what_is_ground_is_its_own_flag_whatever_it_does(set_measure):
    objs = set_measure["set_objects"]
    grounds = {k for k, v in objs.items() if v["ground"]}
    assert grounds == {"floor_big", "lawn_patch", "trap_panel", "floor_slide"}  # still or moving, by role or by shape
    assert objs["trap_panel"]["kind"] == "moving" and objs["floor_slide"]["kind"] == "moving"
    assert objs["trap_panel"]["world_box"][3] - objs["trap_panel"]["world_box"][0] > 1.9  # it covers its sweep
    assert objs["tag_flag"]["ground"] is False and objs["kite_a"]["ground"] is False
    assert all(k not in d["set"] for d in set_measure["drawings"] for k in ("trap_panel", "floor_slide"))


def test_the_set_is_classified_into_kinds(set_measure):
    objs = set_measure["set_objects"]
    kinds = {k: v["kind"] for k, v in objs.items()}
    assert kinds == {"floor_big": "ground", "lawn_patch": "ground", "log_a": "mass", "rock_a": "mass",
                     "stump_a": "mass", "sky_dome": "backdrop", "kite_a": "moving", "tag_flag": "excluded",
                     "ghost_a": "excluded", "trap_panel": "moving", "floor_slide": "moving"}
    assert objs["log_a"]["role"] == "set" and objs["log_a"]["grey"] == 0.5 and objs["stump_a"]["role"] == "post"
    assert 2.5 < objs["kite_a"]["moved_m"] <= 3.0  # keyed 3 m over frames 1 to 12, drawn to frame 11
    assert objs["log_a"]["moved_m"] == pytest.approx(0.0, abs=0.001) and objs["tag_flag"]["moved_m"] is None
    assert "mira" not in objs  # a character is not a set object
    assert all("colour" in v and v["colour"] is None for v in objs.values())


def test_set_masses_carry_their_colour(set_measure, colour_set_measure):
    objs = colour_set_measure["set_objects"]
    assert objs["log_a"]["colour"] == "green"
    assert objs["log_a"]["grey"] == pytest.approx(luma(PALETTE["green"]))
    assert objs["stump_a"]["colour"] is None and objs["stump_a"]["grey"] == 0.7
    assert {k: v["kind"] for k, v in objs.items()} == {k: v["kind"] for k, v in set_measure["set_objects"].items()}


def test_only_masses_are_sampled_per_drawing(set_measure):
    for d in set_measure["drawings"]:
        assert sorted(d["set"]) == ["log_a", "rock_a", "stump_a"]
    log = set_measure["drawings"][0]["set"]["log_a"]
    assert set(log) == {"box", "seen", "depth_range", "behind"} and log["behind"] is False
    cover = set_measure["drawings"][0]["cover"]  # the kite moves, so the pass counted what it covers
    assert set_measure["vis_size"] == [640, 360] and 0 < cover["log_a"]["vis_px"] < 640 * 360
    assert set(cover) <= {"floor_big", "lawn_patch", "log_a", "rock_a", "stump_a"}  # still masses and ground only
    assert log["depth_range"][0] == pytest.approx(3.8, abs=0.02) and log["depth_range"][1] == pytest.approx(4.2, abs=0.02)
    rock = set_measure["drawings"][0]["set"]["rock_a"]
    assert rock["depth_range"] == pytest.approx([8.5, 9.5], abs=0.02)
    l, t, r, b = log["box"]
    assert l < 0.0 and r > 1.0 and 0.45 < t < 0.55 and b > 1.0  # 3 m wide at 4 m: wider than the frame
    assert log["seen"] < 1.0


def test_a_same_grey_pair_is_flagged_and_a_different_role_pair_is_not(set_measure):
    from story_shorts import clay_check as cc

    m = set_measure
    flags, _notes, _facts = cc.evaluate_flags(m, cc.parse_intents(None, "w"), {"sid": "S04"})
    grey = [f for f in flags if f.check == "same_grey"]
    assert [f.id for f in grey] == ["S04:same_grey:log_a+rock_a"]
    assert "share one grey (role set)" in grey[0].message and "mira" in grey[0].message
    assert not any("stump_a" in f.id for f in flags)  # post (0.7) is nowhere near set (0.5)


def test_a_same_role_colour_pair_is_flagged_by_colour(colour_set_measure):
    from story_shorts import clay_check as cc

    flags, _notes, _facts = cc.evaluate_flags(colour_set_measure, cc.parse_intents(None, "w"),
                                              {"sid": "S04", "spec": COLOUR_SET_VALUES})
    grey = [f for f in flags if f.check == "same_grey"]
    assert [f.id for f in grey] == ["S04:same_grey:log_a+rock_a"]
    assert "share one colour (role set, green)" in grey[0].message and "0.15" in grey[0].fix


SCALE_BLEND = """
import sys, bpy
out = sys.argv[sys.argv.index('--') + 1]
bpy.context.scene.unit_settings.scale_length = 2.0
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/set2.blend")
"""


def test_the_unit_scale_turns_blender_units_into_metres(set_measure, tmp_path_factory):
    """The same scene with scale_length 2.0: every metre value doubles, every frame fraction stays."""
    tmp = tmp_path_factory.mktemp("clay_scale")
    assert _run(tmp, SET_SHOT, "set_shot.py", None, [tmp.as_posix()]) == 0
    assert _run(tmp, SCALE_BLEND, "scale.py", tmp / "set.blend", [tmp.as_posix()]) == 0
    (tmp / "values.json").write_text(json.dumps(SET_VALUES), encoding="utf-8")
    (tmp / "spec.json").write_text(json.dumps({"characters": ["mira"], "exclude": ["tag*"]}), encoding="utf-8")
    out = tmp / "run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "values.json",
            "--measure-spec", tmp / "spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "set2.blend", [str(a) for a in args]) == 0
    m2 = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    m1 = set_measure
    assert m2["unit_scale"] == 2.0 and m1["unit_scale"] == 1.0
    a, b = m1["drawings"][0], m2["drawings"][0]
    assert b["chars"]["mira"]["depth_m"] == pytest.approx(2 * a["chars"]["mira"]["depth_m"], rel=0.01)
    assert b["chars"]["mira"]["ext_m"] == pytest.approx([2 * v for v in a["chars"]["mira"]["ext_m"]], rel=0.01)
    assert b["chars"]["mira"]["world"] == pytest.approx([2 * v for v in a["chars"]["mira"]["world"]], rel=0.01, abs=0.01)
    assert b["chars"]["mira"]["h"] == pytest.approx(a["chars"]["mira"]["h"], rel=0.01)
    assert b["set"]["log_a"]["depth_range"] == pytest.approx([2 * v for v in a["set"]["log_a"]["depth_range"]], rel=0.01)
    assert m2["set_objects"]["kite_a"]["moved_m"] == pytest.approx(2 * m1["set_objects"]["kite_a"]["moved_m"], rel=0.01)


VIEWPORT_OFF = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
def walker(name, coll, vp_object):
    b = box(name + "_body", 0.6, x=-1.0, coll=coll)
    b.keyframe_insert("location", frame=1)
    b.location.x = 1.0
    b.keyframe_insert("location", frame=12)
    b.hide_viewport = vp_object
    b.location.x = 0.0  # the saved pose differs from both keys
    return b
walker("vpobj", None, True)
cc = bpy.data.collections.new("vpcoll")
sc.collection.children.link(cc)
walker("vpcoll", cc, False)
cc.hide_viewport = True
c = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(c)
c.location = (0, -6, 1)
c.rotation_euler = (math.radians(90), 0, 0)
sc.camera = c
sc.frame_start, sc.frame_end = 1, 12
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/vp.blend")
"""


def test_objects_and_collections_disabled_in_viewports_are_measured_as_rendered(built):
    tmp, _, _ = built
    assert _run(tmp, VIEWPORT_OFF, "vp.py", None, [tmp.as_posix()]) == 0
    (tmp / "vp_values.json").write_text(json.dumps({"background": 0.85, "lighting": "flat", "rules": [
        {"match": "vp*", "role": "extra", "grey": 0.5}]}), encoding="utf-8")
    (tmp / "vp_spec.json").write_text(json.dumps({"characters": ["vpobj", "vpcoll"], "exclude": []}), encoding="utf-8")
    out = tmp / "vp_run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "vp_values.json",
            "--measure-spec", tmp / "vp_spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "vp.blend", [str(a) for a in args]) == 0
    m = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    assert m.get("error") is None
    for name in ("vpobj", "vpcoll"):
        first, last = (m["drawings"][i]["chars"][name] for i in (0, -1))
        assert first["world"][0] < -0.5 and last["world"][0] > 0.5, name
        assert first["box"][0] < 0.4 and last["box"][0] > 0.6, name


KEYED_HIDDEN = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
b = box("kb_body", 0.6)
b.hide_viewport = True
for fr, hide in ((1, True), (5, False)):  # hidden for render at first, shown from frame 5
    b.hide_render = hide
    b.keyframe_insert("hide_render", frame=fr)
b.location.x = -1.0
b.keyframe_insert("location", frame=1)
b.location.x = 1.0
b.keyframe_insert("location", frame=12)
b.location.x = 0.0  # the saved pose differs from both keys
b.hide_render = True  # the saved value
c = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(c)
c.location = (0, -6, 1)
c.rotation_euler = (math.radians(90), 0, 0)
sc.camera = c
sc.frame_start, sc.frame_end = 1, 12
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/kb.blend")
"""


def test_an_object_hidden_in_the_viewport_and_shown_for_render_later_is_greyed_and_measured(built):
    from PIL import Image

    tmp, _, _ = built
    assert _run(tmp, KEYED_HIDDEN, "kb.py", None, [tmp.as_posix()]) == 0
    (tmp / "kb_values.json").write_text(json.dumps({"background": 0.85, "lighting": "flat", "rules": [
        {"match": "kb*", "role": "extra", "grey": 0.5}]}), encoding="utf-8")
    (tmp / "kb_spec.json").write_text(json.dumps({"characters": ["kb"], "exclude": []}), encoding="utf-8")
    out = tmp / "kb_run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "kb_values.json",
            "--measure-spec", tmp / "kb_spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "kb.blend", [str(a) for a in args]) == 0
    m = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    assert m.get("error") is None
    seen = [d["chars"]["kb"]["visible"] for d in m["drawings"]]
    assert seen[:2] == [False, False] and all(seen[2:])  # frames 1 and 3 hidden, from frame 5 on drawn
    xs = [d["chars"]["kb"]["world"][0] for d in m["drawings"][2:]]
    assert xs[0] < -0.2 and xs[-1] > 0.8  # evaluated on every drawing, not stuck at the saved pose
    at = round(320 + 148 * xs[2])  # frame 9: inside the box, 6 m away
    grey = Image.open(out / "clay_0009.png").convert("RGB").getpixel((at, 285))
    assert abs(grey[0] - round(0.5 * 255)) <= 3  # greyed, not left at Workbench's default colour
    assert Image.open(out / "clay_0001.png").convert("RGB").getpixel((320, 285))[0] == round(0.85 * 255)


INSTANCED = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
src = bpy.data.collections.new("rocksrc")  # not in the scene: it renders only through its instances
box("rock_a", 1.0, w=1.0, coll=src)
for name, x, y in (("inst_a", -2.0, 3.0), ("inst_b", 2.0, 6.0)):
    e = bpy.data.objects.new(name, None)
    e.instance_type = "COLLECTION"
    e.instance_collection = src
    e.location = (x, y, 0)
    sc.collection.objects.link(e)
c = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(c)
c.location = (0, -6, 1)
c.rotation_euler = (math.radians(90), 0, 0)
sc.camera = c
sc.frame_start, sc.frame_end = 1, 12
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/inst.blend")
"""


def test_collection_instances_are_measured_each_where_they_stand(built):
    tmp, _, _ = built
    assert _run(tmp, INSTANCED, "inst.py", None, [tmp.as_posix()]) == 0
    (tmp / "inst_values.json").write_text(json.dumps({"background": 0.85, "lighting": "flat", "rules": [
        {"match": "rock*", "role": "set", "grey": 0.5}]}), encoding="utf-8")
    (tmp / "inst_spec.json").write_text(json.dumps({"characters": [], "exclude": []}), encoding="utf-8")
    out = tmp / "inst_run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "inst_values.json",
            "--measure-spec", tmp / "inst_spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "inst.blend", [str(a) for a in args]) == 0
    m = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    assert m.get("error") is None
    assert sorted(m["set_objects"]) == ["inst_a/rock_a", "inst_b/rock_a"]  # no phantom mass at the source
    assert all(v["kind"] == "mass" for v in m["set_objects"].values())
    row = m["drawings"][0]["set"]
    assert sorted(row) == ["inst_a/rock_a", "inst_b/rock_a"]
    assert row["inst_a/rock_a"]["depth_range"] == pytest.approx([9.0, 9.0], abs=0.05)
    assert row["inst_b/rock_a"]["depth_range"] == pytest.approx([12.0, 12.0], abs=0.05)
    assert row["inst_a/rock_a"]["box"][0] < 0.5 < row["inst_b/rock_a"]["box"][2]
    assert row["inst_a/rock_a"]["box"][2] < row["inst_b/rock_a"]["box"][0]  # side by side


# ---------------------------------------------------------------- the visible-area pass (#41)

REVEAL_SHOT = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
character("mira", 0.60)
bpy.data.objects["mira_body"].location.x = 1.6  # off to the side: nothing hides the sill
mira = bpy.data.collections["mira"]
foot_l = box("mira_foot_L", 0.05, x=1.5, y=-0.2, w=0.08, coll=mira)   # in front of the body, lifting 5 cm
for fr in range(1, 13):  # a key on every frame: the sole height is the same whatever the interpolation
    foot_l.location.z = 0.05 * (fr - 1) / 11
    foot_l.keyframe_insert("location", frame=fr)
box("mira_foot_R", 0.05, x=5.0, y=-0.2, w=0.08, coll=mira)             # out of frame
box("mira_footstool", 0.2, x=1.9, y=-0.2, w=0.2, coll=mira)            # not a foot by its name
fl = bpy.data.meshes.new("set_floor")
fl.from_pydata([(-8, -3, 0), (8, -3, 0), (8, 3, 0), (-8, 3, 0)], [], [(0, 1, 2, 3)])
sc.collection.objects.link(bpy.data.objects.new("set_floor", fl))
box("set_sill", 0.5, x=0.0, y=0.0, w=1.0)       # 6 m from the camera: static, thin, a clean analytic area
leaf = box("set_leaf", 1.2, x=-3.0, y=-2.0, w=1.0)  # 4 m from the camera, keyed across the sill
leaf.keyframe_insert("location", frame=1)
leaf.location.x = 0.0
leaf.keyframe_insert("location", frame=7)       # drawing 3: right in front of the sill
leaf.location.x = 3.0
leaf.keyframe_insert("location", frame=12)
spin = box("set_spin", 0.5, x=-1.6, y=0.0, w=0.6)  # turns about its own centre: its centre does not move
spin.rotation_euler.z = 0.0
spin.keyframe_insert("rotation_euler", frame=1)
spin.rotation_euler.z = math.radians(90)
spin.keyframe_insert("rotation_euler", frame=12)
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (0, -6, 1)
cam.rotation_euler = (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 12
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/reveal.blend")
"""

REVEAL_VALUES = {"background": 0.85, "lighting": "studio", "rules": [
    {"match": "mira*", "role": "hero", "grey": 0.12}, {"match": "set_floor", "role": "ground", "grey": 0.6},
    {"match": "set*", "role": "set", "grey": 0.5}]}

# runs render_clay.py with the temp dir moved under `tmp` (so leftovers can be counted) and one function broken
WRAPPED = """
import importlib.util, sys, tempfile
args = sys.argv[sys.argv.index('--') + 1:]
tempfile.tempdir, mode = args[0], args[1]
from story_shorts import clay_ids
from story_shorts.blender_lib import clay_measure
if mode == "visible_areas":
    def boom(ctx, *a, **k):
        raise RuntimeError("forced id pass failure")
    clay_measure.visible_areas = boom
elif mode == "state":
    import bpy, json, os
    orig = clay_measure.visible_areas
    def look(ctx):
        sc = ctx.scene
        return {"camera": sc.camera.name, "cameras": len(bpy.data.cameras), "objects": len(bpy.data.objects),
                "markers": [[m.name, m.camera.name if m.camera else None] for m in sc.timeline_markers],
                "hidden": sorted(o.name for o in bpy.data.objects if o.hide_render),
                "instancers": sorted([o.name, o.instance_type] for o in bpy.data.objects if o.instance_collection),
                "collections": sorted(c.name for c in bpy.data.collections), "meshes": len(bpy.data.meshes)}
    def spy(ctx, *a, **k):
        before = look(ctx)
        orig(ctx, *a, **k)
        with open(os.path.join(tempfile.tempdir, "state.json"), "w") as f:
            json.dump([before, look(ctx)], f)
    clay_measure.visible_areas = spy
elif mode == "id_counts":
    def boom(*a, **k):
        raise RuntimeError("forced count failure")
    clay_ids.id_counts = boom
elif mode == "max_id":
    clay_ids.MAX_ID = 1
spec = importlib.util.spec_from_file_location("render_clay_under_test", args[2])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
sys.exit(mod.main(args[3:]))
"""


def _reveal_args(tmp, out, spec=True):
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "rvalues.json"]
    return args + (["--measure-spec", tmp / "rspec.json"] if spec else [])


@pytest.fixture(scope="module")
def reveal_measure(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_reveal")
    stand = tmp / "stand"
    stand.mkdir()
    assert _run(tmp, STANDINS, "standins.py", None, [stand.as_posix()]) == 0
    assert _run(tmp, REVEAL_SHOT, "reveal.py", None, [tmp.as_posix()]) == 0
    (tmp / "rvalues.json").write_text(json.dumps(REVEAL_VALUES), encoding="utf-8")
    (tmp / "rspec.json").write_text(json.dumps({"characters": ["mira"], "exclude": []}), encoding="utf-8")
    (tmp / "wrapped.py").write_text(WRAPPED, encoding="utf-8")
    out = tmp / "run"
    assert bl.run_blender(None, clay.SCRIPT, tmp / "reveal.blend", [str(a) for a in _reveal_args(tmp, out)]) == 0
    return tmp, out, json.loads((out / "measure.json").read_text(encoding="utf-8"))


def _wrapped(tmp, out, mode, spec=True):
    (tmp / "idtmp").mkdir(exist_ok=True)
    args = [(tmp / "idtmp").as_posix(), mode, str(clay.SCRIPT), *[str(a) for a in _reveal_args(tmp, out, spec)]]
    return bl.run_blender(None, tmp / "wrapped.py", tmp / "reveal.blend", args)


def test_vis_size_is_640_on_the_long_side(reveal_measure):
    _, _, m = reveal_measure
    assert m["vis_size"] == [640, 360] and "vis_error" not in m


def _cover(m, i, name):
    return m["drawings"][i]["cover"][name]


def test_vis_px_matches_the_analytic_area_of_an_unoccluded_box(reveal_measure):
    _, _, m = reveal_measure
    sill = _cover(m, 0, "set_sill")
    f_px = FOCAL_MM / SENSOR_MM * 640
    analytic = (1.0 * f_px / 6.0) * (0.5 * f_px / 6.0)  # 1 m wide, 0.5 m high, 6 m away
    assert sill["vis_px"] == pytest.approx(analytic, rel=0.05) and sill["by"] == {}


def test_a_leaf_covers_the_box_against_the_held_pass_and_stops_when_it_leaves(reveal_measure):
    _, _, m = reveal_measure
    covers = [_cover(m, i, "set_sill") for i in range(6)]
    held_px = covers[0]["vis_px"]  # frame 1 is the base frame: the leaf is clear of the sill
    assert all(c["held_px"] == held_px for c in covers)  # the held pass is the same on every drawing
    assert covers[3]["vis_px"] < 0.2 * held_px  # drawing 3 (frame 7): the leaf hides the sill ...
    assert covers[3]["by"]["set_leaf"] == pytest.approx(held_px - covers[3]["vis_px"], abs=3)  # ... and is named
    assert covers[3]["unc"] == {}
    assert covers[0]["by"] == {} and covers[5]["by"] == {} and covers[5]["vis_px"] == held_px
    assert m["set_objects"]["set_leaf"]["kind"] == "moving" and "set_leaf" not in m["drawings"][0]["set"]
    assert all("set_leaf" not in d["cover"] for d in m["drawings"])  # a mover is not judged


def test_ground_is_counted_covered_and_uncovered_too(reveal_measure):
    _, _, m = reveal_measure
    assert m["set_objects"]["set_floor"]["kind"] == "ground"
    assert "set_floor" not in m["drawings"][0]["set"]
    assert _cover(m, 0, "set_floor")["by"] == {} and _cover(m, 0, "set_floor")["unc"] == {}
    assert _cover(m, 3, "set_floor")["by"]["set_leaf"] > 500
    assert _cover(m, 3, "set_floor")["vis_px"] < _cover(m, 3, "set_floor")["held_px"]
    assert "set_leaf" not in _cover(m, 5, "set_floor")["by"]  # it has gone by drawing 5, and its base is out of frame
    assert all(set(d["cover"]) == {"set_floor", "set_sill"} for d in m["drawings"][:1])


def test_a_character_in_front_is_not_a_mover_in_either_pass(reveal_measure):
    _, _, m = reveal_measure
    # mira's body (x = 1.6) is not a mover: nothing of it appears under "by" or "unc"
    assert all(set(v[k]) <= {"set_leaf", "set_spin"} for d in m["drawings"] for v in d["cover"].values()
               for k in ("by", "unc"))


def test_world_box_is_the_swept_space_of_a_mover_and_the_box_of_a_still_object(reveal_measure):
    _, _, m = reveal_measure
    sill, leaf = m["set_objects"]["set_sill"]["world_box"], m["set_objects"]["set_leaf"]["world_box"]
    assert sill == pytest.approx([-0.5, -0.01, 0.0, 0.5, 0.01, 0.5], abs=0.001)
    assert leaf[0] == pytest.approx(-3.5, abs=0.001) and 2.6 < leaf[3] < 3.5  # swept to the last drawing, frame 11
    assert leaf[2] == pytest.approx(0.0, abs=0.001) and leaf[5] == pytest.approx(1.2, abs=0.001)


def test_an_object_that_only_turns_in_place_is_a_mover(reveal_measure):
    _, _, m = reveal_measure
    objs = m["set_objects"]
    assert objs["set_spin"]["moved_m"] == pytest.approx(0.0, abs=0.01)
    assert objs["set_spin"]["corners_moved_m"] > 0.2 and objs["set_spin"]["kind"] == "moving"
    assert objs["set_sill"]["corners_moved_m"] == pytest.approx(0.0, abs=0.001)
    assert objs["set_leaf"]["corners_moved_m"] > 2.0


# a door that slides off a floor, seen by a still camera, a moving one, and a camera that cuts to a push-in
DOOR_SHOT = BOX + """
import math, sys
out, kind = sys.argv[sys.argv.index('--') + 1:][:2]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
fl = bpy.data.meshes.new("set_floor")
fl.from_pydata([(-8, -3, 0), (8, -3, 0), (8, 3, 0), (-8, 3, 0)], [], [(0, 1, 2, 3)])
sc.collection.objects.link(bpy.data.objects.new("set_floor", fl))
door = box("set_door", 2.0, x=0.0, y=-1.0, w=1.0)  # 5 m from the camera, hides the floor behind it
shut_until = 9 if kind == "shut" else 1             # a shut door opens only on the last drawing
door.keyframe_insert("location", frame=1)
door.keyframe_insert("location", frame=shut_until)
door.location.z = 3.0   # rises out of the way: it uncovers floor and hides only the background
door.keyframe_insert("location", frame=shut_until + (2 if kind == "shut" else 11))
def camera(name, y0, y1, f0, f1):
    c = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    sc.collection.objects.link(c)
    c.rotation_euler = (math.radians(90), 0, 0)
    c.location = (0, y0, 1)
    c.keyframe_insert("location", frame=f0)
    c.location = (0, y1, 1)
    c.keyframe_insert("location", frame=f1)
    return c
if kind == "shut":      # a still camera, then a cut to a push-in toward the door
    a, b = camera("CamA", -6, -6, 1, 12), camera("CamB", -6, -3.2, 7, 12)
    sc.timeline_markers.new("a", frame=1).camera = a
    sc.timeline_markers.new("b", frame=7).camera = b
    sc.camera = a
elif kind == "dolly":   # the camera moves in while the door opens
    sc.camera = camera("CamA", -6, -4.0, 1, 12)
else:                   # a still camera while the door opens
    sc.camera = camera("CamA", -6, -6, 1, 12)
sc.frame_start, sc.frame_end = 1, 12
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/door_{kind}.blend")
"""


def _door_measure(tmp_path_factory, kind):
    tmp = tmp_path_factory.mktemp(f"clay_door_{kind}")
    assert _run(tmp, DOOR_SHOT, "door.py", None, [tmp.as_posix(), kind]) == 0
    (tmp / "rvalues.json").write_text(json.dumps(REVEAL_VALUES), encoding="utf-8")
    (tmp / "rspec.json").write_text(json.dumps({"characters": [], "exclude": []}), encoding="utf-8")
    out = tmp / "run"
    assert bl.run_blender(None, clay.SCRIPT, tmp / f"door_{kind}.blend", [str(a) for a in _reveal_args(tmp, out)]) == 0
    return json.loads((out / "measure.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def door_shut(tmp_path_factory):
    return _door_measure(tmp_path_factory, "shut")


@pytest.fixture(scope="module")
def door_still(tmp_path_factory):
    return _door_measure(tmp_path_factory, "still")


@pytest.fixture(scope="module")
def door_dolly(tmp_path_factory):
    return _door_measure(tmp_path_factory, "dolly")


def _reveal_flags(m):
    flags, _notes, _facts = cc.evaluate_flags(m, cc.parse_intents(None, "w"),
                                              {"sid": "S01", "step_s": m["step"] / 24, "fps": 24, "spec": {}, "heights": {}})
    return [f for f in flags if f.check == "reveal"]


def _moved(m, i, name="set_floor"):
    row = m["drawings"][i]["cover"][name]
    return sum(row["by"].values()) + sum(row["unc"].values())


def test_a_push_in_toward_a_door_that_stays_shut_is_no_reveal(door_shut):
    m = door_shut
    assert m["set_objects"]["set_door"]["kind"] == "moving" and len(m["drawings"]) == 6
    assert m["drawings"][3]["camera"] == "CamB" and m["drawings"][2]["camera"] == "CamA"
    # the camera pushes in on drawings 3 to 5 and the door's footprint on the floor grows with it ...
    full = [m["drawings"][i]["cover"]["set_floor"]["vis_px"] for i in range(3, 6)]
    assert full[0] > 1.1 * full[1] or full[1] > 1.1 * full[0]
    # ... but nothing of the door's own: up to the drawing where it starts to slide, held and full pass agree
    assert [_moved(m, i) for i in range(5)] == [0] * 5
    assert _moved(m, 5) > 500  # the door slides on the last drawing: a reveal, of one drawing
    assert _reveal_flags(m) == []  # one drawing is not a run


def test_a_still_camera_while_a_door_opens_over_floor_is_a_reveal(door_still):
    m = door_still
    moved = [_moved(m, i) for i in range(6)]
    assert moved[0] == 0 and all(x > 2000 for x in moved[1:])
    assert all(m["drawings"][i]["cover"]["set_floor"]["unc"].get("set_door") for i in range(1, 6))
    assert [f.id for f in _reveal_flags(m)] == ["S01:reveal:set_floor"]


def test_far_and_edge_are_recorded_for_what_a_door_uncovers_and_never_exceed_it(door_still, door_shut):
    for i in range(1, 6):
        row = door_still["drawings"][i]["cover"]["set_floor"]
        unc = row["unc"]["set_door"]
        for field in ("far", "edge"):
            assert row.get(field, {}).get("set_door", 0) <= unc
        assert set(row.get("far", {})) <= set(row["unc"]) and set(row.get("edge", {})) <= set(row["unc"])
    rows = [door_still["drawings"][i]["cover"]["set_floor"] for i in range(2, 6)]
    # the counts are written: the floor the door leaves behind is far from the door, and a new edge shows
    assert any(r.get("far", {}).get("set_door", 0) > 0 and r.get("edge", {}).get("set_door", 0) > 0 for r in rows)
    assert any(r["far"]["set_door"] == r["unc"]["set_door"] for r in rows if "far" in r)  # the door has left the frame
    # a door that has not moved uncovers nothing, so it has no far or edge count
    assert all("far" not in d["cover"]["set_floor"] and "edge" not in d["cover"]["set_floor"]
               for d in door_shut["drawings"][:5] if "set_floor" in d.get("cover", {}))


def test_a_moving_camera_while_a_door_opens_over_floor_is_a_reveal(door_dolly):
    m = door_dolly
    assert m["camera_names"] == ["CamA"]
    moved = [_moved(m, i) for i in range(6)]
    assert moved[0] == 0 and all(x > 0 for x in moved[1:]) and moved[5] > 2000
    assert [f.id for f in _reveal_flags(m)] == ["S01:reveal:set_floor"]


def test_the_held_pass_leaves_the_scene_as_it_found_it(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_held_state")
    assert _run(tmp, DOOR_SHOT, "door.py", None, [tmp.as_posix(), "shut"]) == 0
    (tmp / "rvalues.json").write_text(json.dumps(REVEAL_VALUES), encoding="utf-8")
    (tmp / "rspec.json").write_text(json.dumps({"characters": [], "exclude": []}), encoding="utf-8")
    (tmp / "wrapped.py").write_text(WRAPPED, encoding="utf-8")
    (tmp / "idtmp").mkdir()
    out = tmp / "run"
    args = [(tmp / "idtmp").as_posix(), "state", str(clay.SCRIPT), *[str(a) for a in _reveal_args(tmp, out)]]
    assert bl.run_blender(None, tmp / "wrapped.py", tmp / "door_shut.blend", args) == 0
    before, after = json.loads((tmp / "idtmp" / "state.json").read_text(encoding="utf-8"))
    assert before == after and len(before["markers"]) == 2 and all(c for _n, c in before["markers"])
    assert json.loads((out / "measure.json").read_text(encoding="utf-8"))["vis_size"] == [640, 360]


INSTANCED_DOOR_SHOT = BOX + """
import math, sys
out, mode = sys.argv[sys.argv.index('--') + 1:][:2]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
src = bpy.data.collections.new("doorset")  # not in the scene: it renders only through its instances
def instance(name, x=0.0, sx=1.0):
    e = bpy.data.objects.new(name, None)
    e.instance_type = "COLLECTION"
    e.instance_collection = src
    e.location.x = x
    e.scale.x = sx
    sc.collection.objects.link(e)
    return e
def floor(coll):
    fl = bpy.data.meshes.new("set_floor")
    fl.from_pydata([(-8, -3, 0), (8, -3, 0), (8, 3, 0), (-8, 3, 0)], [], [(0, 1, 2, 3)])
    coll.objects.link(bpy.data.objects.new("set_floor", fl))
def key_z(o, z0, z1):
    o.location.z = z0
    o.keyframe_insert("location", frame=1)
    o.location.z = z1
    o.keyframe_insert("location", frame=12)
floor(src if mode in ("all", "floor") else sc.collection)
if mode == "two":   # a still post instanced twice, the second one twice as wide, and a plain leaf that moves
    box("set_post", 1.0, x=0.0, y=0.0, w=0.5, coll=src)
    instance("i1", -1.5)
    instance("i2", 1.5, 2.0)
    key_z(box("set_leaf", 0.3, x=0.0, y=-2.0, w=0.3), 0.0, 1.0)
else:
    door = box("set_door", 2.0, x=0.0, y=-1.0, w=1.0, coll=sc.collection if mode == "floor" else src)
    if mode == "mover":  # the instancer rises, the door inside it stays put
        e = instance("inst")
        key_z(e, 0.0, 3.0)
    else:                # the door itself rises out of the way, uncovering the floor
        key_z(door, 0.0, 3.0)
        instance("inst")
c = bpy.data.objects.new("CamA", bpy.data.cameras.new("CamA"))
sc.collection.objects.link(c)
c.rotation_euler = (math.radians(90), 0, 0)
c.location = (0, -6, 1)
sc.camera = c
sc.frame_start, sc.frame_end = 1, 12
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/idoor_{mode}.blend")
"""


def _instanced_door_measure(tmp_path_factory, mode, wrapped=None):
    tmp = tmp_path_factory.mktemp(f"clay_idoor_{mode}")
    assert _run(tmp, INSTANCED_DOOR_SHOT, "idoor.py", None, [tmp.as_posix(), mode]) == 0
    # a collection instance draws all its objects in one colour, so what one instance holds shares one clay value
    values = {**REVEAL_VALUES, "rules": [{"match": "set*", "role": "ground", "grey": 0.5}]} if mode == "all" \
        else REVEAL_VALUES
    (tmp / "rvalues.json").write_text(json.dumps(values), encoding="utf-8")
    (tmp / "rspec.json").write_text(json.dumps({"characters": [], "exclude": []}), encoding="utf-8")
    out = tmp / "run"
    blend = tmp / f"idoor_{mode}.blend"
    if wrapped:
        (tmp / "wrapped.py").write_text(WRAPPED, encoding="utf-8")
        (tmp / "idtmp").mkdir()
        args = [(tmp / "idtmp").as_posix(), wrapped, str(clay.SCRIPT), *[str(a) for a in _reveal_args(tmp, out)]]
        assert bl.run_blender(None, tmp / "wrapped.py", blend, args) == 0
    else:
        assert bl.run_blender(None, clay.SCRIPT, blend, [str(a) for a in _reveal_args(tmp, out)]) == 0
    return json.loads((out / "measure.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def idoor_all(tmp_path_factory):
    return _instanced_door_measure(tmp_path_factory, "all")


def _moved_px(m, floor, door):
    return [sum(d["cover"][floor]["unc"].values()) + sum(d["cover"][floor]["by"].values()) for d in m["drawings"]]


def test_a_door_and_floor_inside_one_instance_are_counted_like_plain_objects(idoor_all, door_still):
    m = idoor_all
    assert sorted(m["set_objects"]) == ["inst/set_door", "inst/set_floor"] and "vis_uncounted" not in m
    assert m["set_objects"]["inst/set_door"]["kind"] == "moving" and m["set_objects"]["inst/set_floor"]["ground"]
    plain = [_moved(door_still, i) for i in range(6)]
    inside = [sum(d["cover"]["inst/set_floor"]["unc"].values()) + sum(d["cover"]["inst/set_floor"]["by"].values())
              for d in m["drawings"]]
    assert inside[0] == 0 and all(x > 2000 for x in inside[1:])
    assert inside == pytest.approx(plain, abs=60)  # the same scene as plain objects, give or take edge pixels
    assert [d["cover"]["inst/set_floor"]["vis_px"] for d in m["drawings"]] == pytest.approx(
        [d["cover"]["set_floor"]["vis_px"] for d in door_still["drawings"]], abs=60)
    assert [f.id for f in _reveal_flags(m)] == ["S01:reveal:inst/set_floor"]


@pytest.mark.parametrize("mode, floor_key, door_key", [("door", "set_floor", "inst/set_door"),
                                                       ("floor", "inst/set_floor", "set_door")])
def test_an_instanced_mover_over_plain_floor_and_a_plain_mover_over_instanced_floor_are_measured(
        tmp_path_factory, door_still, mode, floor_key, door_key):
    m = _instanced_door_measure(tmp_path_factory, mode)
    assert m["set_objects"][door_key]["kind"] == "moving"
    moved = [sum(d["cover"][floor_key]["unc"].get(door_key, 0) for d in [m["drawings"][i]]) for i in range(6)]
    assert moved[0] == 0 and all(x > 2000 for x in moved[1:])


def test_an_instancer_that_moves_makes_what_it_holds_a_mover_held_at_its_base_pose(tmp_path_factory):
    m = _instanced_door_measure(tmp_path_factory, "mover")
    assert m["set_objects"]["inst/set_door"]["kind"] == "moving"
    moved = [d["cover"]["set_floor"]["unc"].get("inst/set_door", 0) for d in m["drawings"]]
    assert moved[0] == 0 and all(x > 2000 for x in moved[1:])


def test_two_instances_of_one_collection_have_ids_of_their_own(tmp_path_factory):
    m = _instanced_door_measure(tmp_path_factory, "two")
    one, two = ([d["cover"][k]["vis_px"] for d in m["drawings"]] for k in ("i1/set_post", "i2/set_post"))
    assert all(a > 500 for a in one)
    assert two == pytest.approx([2 * a for a in one], rel=0.05)  # twice as wide, so twice the pixels


def test_a_piece_given_no_id_is_listed_not_skipped(tmp_path_factory):
    m = _instanced_door_measure(tmp_path_factory, "all", wrapped="max_id")
    assert m["vis_uncounted"] == ["inst/set_door", "inst/set_floor"]
    assert all("cover" not in d for d in m["drawings"]) and "vis_error" not in m


def test_every_instance_key_of_the_set_can_be_hit_and_has_an_id(idoor_all):
    """The set records, the support test and the id pass read one list of what is in the shot: every still piece
    the set records under an instance key is counted in the pass."""
    pieces = [k for k, v in idoor_all["set_objects"].items() if v["kind"] in ("mass", "ground")]
    assert pieces == ["inst/set_floor"] and all(k in idoor_all["drawings"][0]["cover"] for k in pieces)


FOOT_ON_INSTANCE = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
src = bpy.data.collections.new("groundset")  # not in the scene: the floor renders only through its instance
fl = bpy.data.meshes.new("set_floor")
fl.from_pydata([(-8, -3, 0.25), (8, -3, 0.25), (8, 3, 0.25), (-8, 3, 0.25)], [], [(0, 1, 2, 3)])
src.objects.link(bpy.data.objects.new("set_floor", fl))
e = bpy.data.objects.new("ground_inst", None)
e.instance_type = "COLLECTION"
e.instance_collection = src
sc.collection.objects.link(e)
mira = character("mira", 0.6)
box("mira_foot_L", 0.05, x=0.0, y=-1.0, w=0.08, coll=mira).location.z = 0.4  # 15 cm above the instanced floor
c = bpy.data.objects.new("CamA", bpy.data.cameras.new("CamA"))
sc.collection.objects.link(c)
c.rotation_euler = (math.radians(90), 0, 0)
c.location = (0, -6, 1)
sc.camera = c
sc.frame_start, sc.frame_end = 1, 4
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/foot_inst.blend")
"""


def test_a_foot_finds_its_support_in_a_collection_instance_and_is_counted(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_foot_instance")
    assert _run(tmp, FOOT_ON_INSTANCE, "foot.py", None, [tmp.as_posix()]) == 0
    (tmp / "rvalues.json").write_text(json.dumps(REVEAL_VALUES), encoding="utf-8")
    (tmp / "rspec.json").write_text(json.dumps({"characters": ["mira"], "exclude": []}), encoding="utf-8")
    out = tmp / "run"
    assert bl.run_blender(None, clay.SCRIPT, tmp / "foot_inst.blend", [str(a) for a in _reveal_args(tmp, out)]) == 0
    m = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    row = m["drawings"][0]["chars"]["mira"]["feet"]["mira_foot_L"]
    assert row[0] == pytest.approx(0.4, abs=0.01) and row[3] == pytest.approx(0.25, abs=0.01)  # sole, support
    assert row[2] and row[2] > 20 and "vis_uncounted" not in m  # its own pixels, with the instanced floor behind


def test_the_id_pass_leaves_an_instanced_scene_as_it_found_it(tmp_path_factory):
    """The instancers, the collections and the meshes are as they were, no proxy is left, and the clay drawings are
    the same with and without the id pass."""
    import numpy as np
    from PIL import Image

    tmp = tmp_path_factory.mktemp("clay_instanced_state")
    assert _run(tmp, INSTANCED_DOOR_SHOT, "idoor.py", None, [tmp.as_posix(), "door"]) == 0
    (tmp / "rvalues.json").write_text(json.dumps(REVEAL_VALUES), encoding="utf-8")
    (tmp / "rspec.json").write_text(json.dumps({"characters": [], "exclude": []}), encoding="utf-8")
    (tmp / "wrapped.py").write_text(WRAPPED, encoding="utf-8")
    (tmp / "idtmp").mkdir()
    out, plain = tmp / "run", tmp / "plain"
    blend = tmp / "idoor_door.blend"
    args = [(tmp / "idtmp").as_posix(), "state", str(clay.SCRIPT), *[str(a) for a in _reveal_args(tmp, out)]]
    assert bl.run_blender(None, tmp / "wrapped.py", blend, args) == 0
    before, after = json.loads((tmp / "idtmp" / "state.json").read_text(encoding="utf-8"))
    assert before == after and before["instancers"] == [["inst", "COLLECTION"]]
    assert json.loads((out / "measure.json").read_text(encoding="utf-8"))["set_objects"]["inst/set_door"]
    assert bl.run_blender(None, clay.SCRIPT, blend, [str(a) for a in _reveal_args(tmp, plain, False)]) == 0

    def pixels(folder):
        return [np.asarray(Image.open(p).convert("RGB")).tobytes() for p in sorted(folder.glob("clay_*.png"))]

    assert len(pixels(out)) == 6 and pixels(out) == pixels(plain)


def test_the_id_pass_leaves_every_clay_drawing_pixel_identical(reveal_measure):
    """The PNG bytes differ from run to run (metadata), so the decoded pixels are compared."""
    import numpy as np
    from PIL import Image

    tmp, out, _ = reveal_measure
    plain = tmp / "plain"
    assert bl.run_blender(None, clay.SCRIPT, tmp / "reveal.blend", [str(a) for a in _reveal_args(tmp, plain, False)]) == 0

    def digest(folder):
        return {p.name: hashlib.sha256(np.asarray(Image.open(p).convert("RGB")).tobytes() if p.suffix == ".png"
                                       else p.read_bytes()).hexdigest()
                for p in sorted(folder.iterdir()) if p.name.startswith("clay_") or p.name == "render.json"}

    assert len(digest(out)) == 7 and digest(out) == digest(plain)


def test_a_failing_id_pass_keeps_the_measurement_and_the_render(reveal_measure):
    tmp, _, _ = reveal_measure
    for mode in ("visible_areas", "id_counts"):
        out = tmp / f"fail_{mode}"
        assert _wrapped(tmp, out, mode) == 0
        m = json.loads((out / "measure.json").read_text(encoding="utf-8"))
        assert "forced" in m["vis_error"] and "vis_size" not in m, mode
        assert len(m["drawings"]) == 6 and "error" not in m
        assert all("cover" not in d for d in m["drawings"])  # all or nothing
        assert len(list(out.glob("clay_*.png"))) == 6


def test_no_id_files_are_left_after_a_run_or_a_failed_pass(reveal_measure):
    tmp, _, _ = reveal_measure
    for mode in ("none", "visible_areas", "id_counts"):
        out = tmp / f"left_{mode}"
        assert _wrapped(tmp, out, mode) == 0
        assert sorted(p.name for p in out.iterdir() if not p.name.startswith("clay_")) == ["measure.json", "render.json"]
        assert list((tmp / "idtmp").iterdir()) == [], mode


def test_feet_record_sole_height_and_seen(reveal_measure):
    _, _, m = reveal_measure
    rows = [d["chars"]["mira"] for d in m["drawings"]]
    assert all(sorted(r["feet"]) == ["mira_foot_L", "mira_foot_R"] for r in rows)  # not mira_footstool, nor the body
    for i, r in enumerate(rows):
        frame = m["drawings"][i]["frame"]
        sole, seen, vis, support, place, ends = r["feet"]["mira_foot_L"]
        assert support == pytest.approx(0.0, abs=0.001)  # the floor is under it
        assert sole == pytest.approx(0.05 * (frame - 1) / 11, abs=0.003)  # keyed 0 to 5 cm over frames 1 to 12
        assert seen == pytest.approx(1.0) and vis > 30
        sole_r, seen_r, vis_r, support_r, _place, _ends = r["feet"]["mira_foot_R"]
        assert sole_r == pytest.approx(0.0, abs=0.001) and seen_r == 0.0 and vis_r == 0  # out of the frame
        assert support_r == pytest.approx(0.0, abs=0.001)
    assert m["characters"]["mira"]["feet"] == ["mira_foot_L", "mira_foot_R"]


def test_an_excluded_foot_is_not_recorded(reveal_measure):
    tmp, _, _ = reveal_measure
    (tmp / "rspec_ex.json").write_text(json.dumps({"characters": ["mira"], "exclude": ["mira_foot_R"]}),
                                       encoding="utf-8")
    out = tmp / "excluded"
    args = [a if a != tmp / "rspec.json" else tmp / "rspec_ex.json" for a in _reveal_args(tmp, out)]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "reveal.blend", [str(a) for a in args]) == 0
    m = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    assert all(sorted(d["chars"]["mira"]["feet"]) == ["mira_foot_L"] for d in m["drawings"])
    assert m["characters"]["mira"]["feet"] == ["mira_foot_L"]


# ---------------------------------------------------------------- the support under a contact part (#42)

SUPPORT_SHOT = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
fl = bpy.data.meshes.new("set_floor")
fl.from_pydata([(-3, -3, 0), (3, -3, 0), (3, 3, 0), (-3, 3, 0)], [], [(0, 1, 2, 3)])  # ends at x = 3
sc.collection.objects.link(bpy.data.objects.new("set_floor", fl))
pm = bpy.data.meshes.new("set_platform")
pm.from_pydata([(0.5, -1, 0.10), (1.5, -1, 0.10), (1.5, 1, 0.10), (0.5, 1, 0.10)], [], [(0, 1, 2, 3)])  # a 10 cm top
sc.collection.objects.link(bpy.data.objects.new("set_platform", pm))
character("kit", 0.60)
kit = bpy.data.collections["kit"]
bpy.data.objects["kit_body"].location = (-2.0, 1.0, 0.0)
step = box("kit_foot_L", 0.05, x=0.0, y=-0.2, w=0.08, coll=kit)  # walks onto the platform
for fr, x, z in ((1, 0.0, 0.0), (3, 0.0, 0.0), (5, 1.0, 0.10), (6, 1.0, 0.10)):
    step.location = (x, -0.2, z)
    step.keyframe_insert("location", frame=fr)
box("kit_foot_R", 0.05, x=1.0, y=-0.2, w=0.08, coll=kit).location.z = 0.16  # 6 cm over the platform
box("kit_contact", 0.05, x=5.0, y=-0.2, w=0.08, coll=kit)  # past the floor's end: nothing under it
box("kit_paw", 0.05, x=-2.0, y=1.0, w=0.08, coll=kit).location.z = 0.60  # on its own body's top
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (0, -6, 1)
cam.rotation_euler = (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 6
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/support.blend")
"""


@pytest.fixture(scope="module")
def support_measure(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_support")
    stand = tmp / "stand"
    stand.mkdir()
    assert _run(tmp, STANDINS, "standins.py", None, [stand.as_posix()]) == 0
    assert _run(tmp, SUPPORT_SHOT, "support.py", None, [tmp.as_posix()]) == 0
    (tmp / "values.json").write_text(json.dumps({"background": 0.85, "lighting": "studio", "rules": [
        {"match": "kit*", "role": "hero", "grey": 0.12}, {"match": "set_floor", "role": "ground", "grey": 0.6},
        {"match": "set*", "role": "set", "grey": 0.5}]}), encoding="utf-8")
    (tmp / "spec.json").write_text(json.dumps({"characters": ["kit"], "exclude": []}), encoding="utf-8")
    out = tmp / "run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "values.json",
            "--measure-spec", tmp / "spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "support.blend", [str(a) for a in args]) == 0
    return json.loads((out / "measure.json").read_text(encoding="utf-8"))


def test_the_support_is_the_surface_under_each_contact_part(support_measure):
    m = support_measure
    assert m.get("error") is None
    for d in m["drawings"]:
        feet = d["chars"]["kit"]["feet"]
        assert sorted(feet) == ["kit_contact", "kit_foot_L", "kit_foot_R", "kit_paw"]  # not the body
        assert feet["kit_foot_R"][3] == pytest.approx(0.10, abs=0.002)  # on the platform: its top, not the floor
        assert feet["kit_foot_R"][0] == pytest.approx(0.16, abs=0.002)
        assert feet["kit_foot_R"][4] == pytest.approx([1.0, -0.2], abs=0.01)  # its place on the platform it stands on
    first, last = m["drawings"][0]["chars"]["kit"]["feet"], m["drawings"][-1]["chars"]["kit"]["feet"]
    assert first["kit_foot_L"][3] == pytest.approx(0.0, abs=0.002)  # still on the floor  # a sole resting exactly on it
    assert first["kit_foot_L"][4] == pytest.approx([0.0, -0.2], abs=0.01)
    assert last["kit_foot_L"][0] == pytest.approx(0.10, abs=0.002)
    assert last["kit_foot_L"][3] == pytest.approx(0.10, abs=0.002)  # stepped up: the sole and the support rise together


def test_no_support_is_null_and_a_hit_on_its_own_body_is_passed(support_measure):
    for d in support_measure["drawings"]:
        feet = d["chars"]["kit"]["feet"]
        assert feet["kit_contact"][3:] == [None, None, None]  # off the set: the check falls back to the character's floor
        assert feet["kit_paw"][0] == pytest.approx(0.60, abs=0.002)
        assert feet["kit_paw"][3] == pytest.approx(0.0, abs=0.002)  # the body under it is its own: the floor counts


MOVING_FLOOR_SHOT = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
fl = bpy.data.meshes.new("set_floor")
fl.from_pydata([(-8, -3, 0), (8, -3, 0), (8, 3, 0), (-8, 3, 0)], [], [(0, 1, 2, 3)])
sc.collection.objects.link(bpy.data.objects.new("set_floor", fl))
pm = bpy.data.meshes.new("set_panel")   # a floor panel, 2 cm proud, that slides 5 m
pm.from_pydata([(-1, -1.5, 0.02), (1, -1.5, 0.02), (1, 1.5, 0.02), (-1, 1.5, 0.02)], [], [(0, 1, 2, 3)])
panel = bpy.data.objects.new("set_panel", pm)
sc.collection.objects.link(panel)
character("kit", 0.60)
bpy.data.objects["kit_body"].location = (6.0, 1.0, 0.0)
foot = box("kit_foot_L", 0.05, x=-2.5, y=-0.2, w=0.08, coll=bpy.data.collections["kit"])  # stands on the panel
foot.location.z = 0.02
for fr, x in ((1, -2.5), (6, 2.5)):
    panel.location.x = x
    panel.keyframe_insert("location", frame=fr)
    foot.location.x = x
    foot.keyframe_insert("location", frame=fr)
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (0, -6, 1)
cam.rotation_euler = (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 6
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/moving_floor.blend")
"""


@pytest.fixture(scope="module")
def moving_floor_measure(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_moving_floor")
    stand = tmp / "stand"
    stand.mkdir()
    assert _run(tmp, STANDINS, "standins.py", None, [stand.as_posix()]) == 0
    assert _run(tmp, MOVING_FLOOR_SHOT, "moving_floor.py", None, [tmp.as_posix()]) == 0
    (tmp / "values.json").write_text(json.dumps({"background": 0.85, "lighting": "studio", "rules": [
        {"match": "kit*", "role": "hero", "grey": 0.12}, {"match": "set_*", "role": "ground", "grey": 0.6}]}),
        encoding="utf-8")
    (tmp / "spec.json").write_text(json.dumps({"characters": ["kit"], "exclude": []}), encoding="utf-8")
    out = tmp / "run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "values.json",
            "--measure-spec", tmp / "spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "moving_floor.blend", [str(a) for a in args]) == 0
    return json.loads((out / "measure.json").read_text(encoding="utf-8"))


def test_a_floor_panel_that_slides_is_a_mover_and_judged_where_it_covers_the_floor(moving_floor_measure):
    m = moving_floor_measure
    assert m.get("error") is None and "vis_error" not in m
    objs = m["set_objects"]
    assert objs["set_panel"]["kind"] == "moving" and objs["set_panel"]["ground"] is True
    assert objs["set_floor"]["kind"] == "ground" and objs["set_floor"]["ground"] is True
    assert objs["set_panel"]["world_box"][3] - objs["set_panel"]["world_box"][0] > 6.0  # its sweep, not its leaf
    covers = [d["cover"] for d in m["drawings"]]
    assert all("set_panel" not in c for c in covers)  # a mover is not judged
    assert covers[0]["set_floor"]["by"] == {} and covers[0]["set_floor"]["unc"] == {}  # the base pose: nothing changed
    assert any(c["set_floor"]["by"].get("set_panel", 0) > 100 for c in covers[1:])  # it covers floor held bare
    assert any(c["set_floor"]["unc"].get("set_panel", 0) > 100 for c in covers[1:])  # and uncovers where it began
    assert any(c["set_floor"]["held_px"] != c["set_floor"]["vis_px"] for c in covers)  # the held pass shows it at base


def test_a_character_on_a_floor_that_slides_keeps_its_support_and_place(moving_floor_measure):
    for d in moving_floor_measure["drawings"]:
        foot = d["chars"]["kit"]["feet"]["kit_foot_L"]
        assert foot[3] == pytest.approx(0.02, abs=0.002)  # the panel's top, whatever the drawing
        assert foot[4] == pytest.approx([0.0, -0.2], abs=0.02)  # its place in the panel's own space does not change


SCALED_SHOT = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
fl = bpy.data.meshes.new("set_floor")
fl.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
floor = bpy.data.objects.new("set_floor", fl)
floor.scale = (4, 4, 1)  # a unit plane scaled to 8 m
sc.collection.objects.link(floor)
character("kit", 0.60)
kit = bpy.data.collections["kit"]
bpy.data.objects["kit_body"].location = (-2.0, 1.0, 0.0)
foot = box("kit_foot_L", 0.05, x=0.0, y=-0.2, w=0.08, coll=kit)
for fr, x in ((1, 0.0), (3, 0.10)):
    foot.location = (x, -0.2, 0.0)
    foot.keyframe_insert("location", frame=fr)
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (0, -6, 1)
cam.rotation_euler = (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 3
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/scaled.blend")
"""


def test_the_place_on_a_scaled_support_is_in_metres(tmp_path):
    stand = tmp_path / "stand"
    stand.mkdir()
    assert _run(tmp_path, STANDINS, "standins.py", None, [stand.as_posix()]) == 0
    assert _run(tmp_path, SCALED_SHOT, "scaled.py", None, [tmp_path.as_posix()]) == 0
    (tmp_path / "values.json").write_text(json.dumps({"background": 0.85, "lighting": "studio", "rules": [
        {"match": "kit*", "role": "hero", "grey": 0.12}, {"match": "set_floor", "role": "ground", "grey": 0.6}]}),
        encoding="utf-8")
    (tmp_path / "spec.json").write_text(json.dumps({"characters": ["kit"], "exclude": []}), encoding="utf-8")
    out = tmp_path / "run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp_path / "values.json",
            "--measure-spec", tmp_path / "spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp_path / "scaled.blend", [str(a) for a in args]) == 0
    m = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    first, last = (m["drawings"][i]["chars"]["kit"]["feet"]["kit_foot_L"] for i in (0, -1))
    assert last[4][0] - first[4][0] == pytest.approx(0.10, abs=0.005)  # not 0.10 / 4


# ---------------------------------------------------------------- a support is cast from the part's own top (#60)

DEEP_SINK_SHOT = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
slab = box("set_floor", 0.3, x=0.0, y=0.0, w=6.0)  # a thick slab, 6 m wide, its top at z = 0.3
slab.location.z = -0.3
slab.scale.y = 200.0  # 4 m deep
pl = bpy.data.meshes.new("set_plane")  # a plane at z = 0 for the part sunk past its own height
pl.from_pydata([(5, -3, 0), (9, -3, 0), (9, 3, 0), (5, 3, 0)], [], [(0, 1, 2, 3)])
sc.collection.objects.link(bpy.data.objects.new("set_plane", pl))
character("kit", 0.60)
kit = bpy.data.collections["kit"]
bpy.data.objects["kit_body"].location = (-2.0, 1.0, 0.0)
box("kit_foot_A", 0.30, x=-1.0, y=0.0, w=0.08, coll=kit).location.z = -0.05  # 5 cm into the slab
box("kit_foot_B", 0.30, x=1.0, y=0.0, w=0.08, coll=kit).location.z = -0.20  # 20 cm into it
box("kit_foot_C", 0.30, x=6.0, y=0.0, w=0.08, coll=kit).location.z = -0.50  # buried deeper than it is high
box("kit_foot_D", 0.05, x=12.0, y=0.0, w=0.08, coll=kit).location.z = 0.30  # an instanced copy of the character is under it
e = bpy.data.objects.new("copy_inst", None)
e.instance_type = "COLLECTION"
e.instance_collection = kit
e.location = (0, 0, -0.1)
sc.collection.objects.link(e)
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (3, -8, 1)
cam.rotation_euler = (math.radians(90), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 2
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/deep.blend")
"""


def test_a_part_sunk_into_a_floor_finds_its_top_and_the_character_is_not_its_own_support(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_deep_sink")
    stand = tmp / "stand"
    stand.mkdir()
    assert _run(tmp, STANDINS, "standins.py", None, [stand.as_posix()]) == 0
    assert _run(tmp, DEEP_SINK_SHOT, "deep.py", None, [tmp.as_posix()]) == 0
    (tmp / "values.json").write_text(json.dumps({"background": 0.85, "lighting": "studio", "rules": [
        {"match": "kit*", "role": "hero", "grey": 0.12}, {"match": "set_floor", "role": "ground", "grey": 0.6},
        {"match": "set*", "role": "set", "grey": 0.5}]}), encoding="utf-8")
    (tmp / "spec.json").write_text(json.dumps({"characters": ["kit"], "exclude": []}), encoding="utf-8")
    out = tmp / "run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "values.json",
            "--measure-spec", tmp / "spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "deep.blend", [str(a) for a in args]) == 0
    m = json.loads((out / "measure.json").read_text(encoding="utf-8"))
    feet = m["drawings"][0]["chars"]["kit"]["feet"]
    assert feet["kit_foot_A"][0] == pytest.approx(-0.05, abs=0.002)
    assert feet["kit_foot_A"][3] == pytest.approx(0.0, abs=0.002)  # the slab's top, so the sink is -5 cm
    assert feet["kit_foot_B"][0] == pytest.approx(-0.20, abs=0.002)
    assert feet["kit_foot_B"][3] == pytest.approx(0.0, abs=0.002)  # found 20 cm down
    assert feet["kit_foot_C"][3:] == [None, None, None]  # buried past its own height: documented limit
    assert feet["kit_foot_D"][3:] == [None, None, None]  # the copy of its own character is not a support


# ---------------------------------------------------------------- a sole is tracked by its two ends (#61)

SOLE_ENDS_SHOT = BOX + """
import math, sys
out = sys.argv[sys.argv.index('--') + 1]
clear()
sc = bpy.context.scene
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
fl = bpy.data.meshes.new("set_floor")
fl.from_pydata([(-4, -4, 0), (4, -4, 0), (4, 4, 0), (-4, 4, 0)], [], [(0, 1, 2, 3)])
floor = bpy.data.objects.new("set_floor", fl)
sc.collection.objects.link(floor)
character("kit", 0.60)
kit = bpy.data.collections["kit"]
bpy.data.objects["kit_body"].location = (-3.0, 3.0, 0.0)
plain = box("kit_foot_A", 0.05, x=1.5, y=0.0, w=0.30, coll=kit)  # long along x
turned = box("kit_foot_B", 0.05, x=-1.5, y=0.0, w=0.30, coll=kit)  # long along x, then turned a quarter to lie along y
turned.rotation_euler.z = math.radians(90)
scaled = box("kit_foot_D", 0.05, x=0.0, y=-2.0, w=0.30, coll=kit)  # sized by object scale: local x is longer, world y is
scaled.scale = (1.0, 30.0, 1.0)
spun = box("kit_foot_C", 0.05, x=0.0, y=0.0, w=0.30, coll=kit)  # turns with a floor that turns under it
for fr, a in ((1, 0.0), (3, 60.0)):
    floor.rotation_euler.z = math.radians(a)
    floor.keyframe_insert("rotation_euler", frame=fr)
    spun.rotation_euler.z = math.radians(a)
    spun.keyframe_insert("rotation_euler", frame=fr)
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
sc.collection.objects.link(cam)
cam.location = (0, -7, 1.5)
cam.rotation_euler = (math.radians(85), 0, 0)
sc.camera = cam
sc.frame_start, sc.frame_end = 1, 3
bpy.ops.wm.save_as_mainfile(filepath=f"{out}/ends.blend")
"""


@pytest.fixture(scope="module")
def sole_ends_measure(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clay_sole_ends")
    stand = tmp / "stand"
    stand.mkdir()
    assert _run(tmp, STANDINS, "standins.py", None, [stand.as_posix()]) == 0
    assert _run(tmp, SOLE_ENDS_SHOT, "ends.py", None, [tmp.as_posix()]) == 0
    (tmp / "values.json").write_text(json.dumps({"background": 0.85, "lighting": "studio", "rules": [
        {"match": "kit*", "role": "hero", "grey": 0.12}, {"match": "set_floor", "role": "ground", "grey": 0.6}]}),
        encoding="utf-8")
    (tmp / "spec.json").write_text(json.dumps({"characters": ["kit"], "exclude": []}), encoding="utf-8")
    out = tmp / "run"
    args = ["--out", out, "--aspect", "16:9", "--res", "360p", "--values", tmp / "values.json",
            "--measure-spec", tmp / "spec.json"]
    assert bl.run_blender(None, clay.SCRIPT, tmp / "ends.blend", [str(a) for a in args]) == 0
    return json.loads((out / "measure.json").read_text(encoding="utf-8"))


def _ends(m, part, i):
    return m["drawings"][i]["chars"]["kit"]["feet"][part][5]


def test_a_sole_records_its_two_ends_along_its_own_long_axis(sole_ends_measure):
    m = sole_ends_measure
    assert m.get("error") is None
    a = sorted(_ends(m, "kit_foot_A", 0))
    assert a[0][0] == pytest.approx(1.35, abs=0.02) and a[1][0] == pytest.approx(1.65, abs=0.02)  # along x
    b = sorted(_ends(m, "kit_foot_B", 0), key=lambda p: p[1])
    assert b[0][1] == pytest.approx(-0.15, abs=0.02) and b[1][1] == pytest.approx(0.15, abs=0.02)  # its own axis, now along y
    assert b[0][0] == pytest.approx(-1.5, abs=0.02)


def test_a_sole_sized_by_object_scale_gets_its_heel_and_toe_not_the_ends_across_it(sole_ends_measure):
    d = sorted(_ends(sole_ends_measure, "kit_foot_D", 0), key=lambda p: p[1])  # 0.3 wide, 0.6 long, long along world y
    assert d[0][1] == pytest.approx(-2.3, abs=0.02) and d[1][1] == pytest.approx(-1.7, abs=0.02)


def test_the_ends_of_a_sole_on_a_floor_that_turns_with_it_do_not_move(sole_ends_measure):
    first, last = _ends(sole_ends_measure, "kit_foot_C", 0), _ends(sole_ends_measure, "kit_foot_C", -1)
    flat = lambda e: [v for p in e for v in p]
    assert flat(last) == pytest.approx(flat(first), abs=0.02)
    plain = [flat(_ends(sole_ends_measure, "kit_foot_A", i)) for i in (0, -1)]
    assert plain[1] != pytest.approx(plain[0], abs=0.1)  # a sole that stays put in the world turns with the floor's frame
