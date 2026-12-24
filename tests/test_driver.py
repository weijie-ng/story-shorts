"""`story-shorts driver`: the textured render of a shot's blocking, its passes, resume, encode and record.

The tests marked `blender` render a tiny film (helpers_driver.py) in headless Blender at one sample."""
import hashlib
import json
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from helpers_driver import COMMON, MEANT, make_film, run_in_blender
from story_shorts import clay, driver, driver_files, media, motion_check, progress
from story_shorts.approvals import approve
from story_shorts.cli import main
from story_shorts.project import ProjectError

needs_blender = [pytest.mark.blender, pytest.mark.ffmpeg]


def blender_test(f):
    for mark in needs_blender:
        f = mark(f)
    return f


@pytest.mark.blender
def test_a_render_on_the_gpu_denoises_there_too(tmp_path):
    out = tmp_path / "devices.json"
    script = ("import json, sys, bpy\n"
              "from story_shorts.blender_lib import driver_scene as ds\n"
              "got = []\n"
              "for cpu in (False, True):\n"
              "    device = ds.setup_cycles(bpy.context.scene, 4, cpu)\n"
              "    got.append([device, bpy.context.scene.cycles.denoising_use_gpu])\n"
              "open(sys.argv[sys.argv.index('--') + 1], 'w').write(json.dumps(got))\n")
    run_in_blender(tmp_path, script, out)
    (device, on_gpu), on_cpu = json.loads(out.read_text(encoding="utf-8"))
    assert on_gpu == (device != "CPU") and on_cpu == ["CPU", False]


@pytest.mark.blender
def test_a_light_nobody_chose_is_warned_with_the_key_to_set(tmp_path):
    out = tmp_path / "lights.json"
    script = COMMON + """
from story_shorts.blender_lib import driver_scene as ds
clear()
for state in ("day", "night"):
    collection("LIGHTS_" + state)
    bpy.data.worlds.new("world_" + state).use_fake_user = True
bpy.ops.wm.save_as_mainfile(filepath=OUT + ".blend", copy=True)  # a library cannot be the open file
got = []
for override, hint in ((None, None), (None, "dusk"), (None, "night"), ("day", None)):
    warnings = []
    got.append([ds.light_state(OUT + ".blend", override, hint, warnings), warnings])
open(OUT, "w").write(json.dumps(got))
"""
    run_in_blender(tmp_path, script, out)
    unset, unknown, hinted, named = json.loads(out.read_text(encoding="utf-8"))
    assert unset[0] == unknown[0] == named[0] == "day" and hinted == ["night", []] and named[1] == []
    for (_state, (warning,)), why in ((unset, "no light is set"), (unknown, "'dusk' is not a state of")):
        assert why in warning and "rendered as day" in warning and "day, night" in warning
        assert '"state_in": {"light": "<state>"}' in warning and "driver_overrides.json" in warning


@pytest.mark.blender
def test_the_top_view_tells_furniture_from_the_floor_and_from_other_furniture(tmp_path):
    out = tmp_path / "top.png"
    script = COMMON + """
from story_shorts.blender_lib import driver_scene as ds
clear()
sc = bpy.context.scene
box("floor", 4.0, 4.0, 0.1, z=-0.1)
box("table", 1.0, 1.0, 0.5)
box("tray", 0.4, 0.4, 0.1, z=0.5)  # one piece on another, drawn in the same grey
sc.camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(sc.camera)
sc.camera.location, sc.camera.rotation_euler = (0, -5, 1), (math.radians(90), 0, 0)
bpy.context.view_layer.update()
ds.views(sc, {"top": OUT}, {}, {}, {"walk": [(1.5, 1.5, 1.0)]})  # the view is cut just above the action
"""
    run_in_blender(tmp_path, script, out)
    with Image.open(out) as im:
        row = np.asarray(im.convert("L"), dtype=int)[360]  # across the middle of the 720 px view
    floor, table, tray = row[90], row[300], row[360]
    assert floor - table > 20 and tray == pytest.approx(table, abs=8)
    assert row[310:345].min() < table - 8  # the edge of the tray is drawn


# ---------------------------------------------------------------- without Blender

def blocked(film, sid="S01"):
    """A film with a shot .blend (never opened) and a library file (never opened)."""
    blend = clay.clay_paths(film, sid).blend
    blend.parent.mkdir(parents=True, exist_ok=True)
    blend.write_bytes(b"blend")
    return film


@pytest.mark.parametrize("text, frames", [("10-40", [10, 40]), ("7", [7, 7]), (None, None)])
def test_parse_frames(text, frames):
    assert driver.parse_frames(text) == frames


@pytest.mark.parametrize("text", ["0-4", "5-2", "a", "1,2", ""])
def test_parse_frames_refuses(text):
    with pytest.raises(ProjectError, match="--frames"):
        driver.parse_frames(text)


@pytest.mark.parametrize("raw, message", [
    ('{"smaples": 4}', "unknown key"),
    ('{"samples": 0}', "samples"),
    ('{"light_state": ""}', "light_state"),
    ('{"camera": {"keys": [{"frame": 1, "loc": [0, 0, 0]}]}}', "look"),
    ('{"camera": {"keys": [], "lens": 30}}', "alone"),
    ('{"camera": {"offset": [1, 2]}}', "three numbers"),
    ('{"move": {"cup": {"offset": [0, 0, 1], "ramp": [5, 2]}}}', "ramp"),
    ('{"move": {"cup": {"turn": 4}}}', "unknown key"),
    ("{", "not valid JSON"),
])
def test_overrides_are_checked(tmp_path, raw, message):
    path = tmp_path / "driver_overrides.json"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ProjectError, match=message):
        driver.load_overrides(path)


def test_no_overrides_file_is_no_override(tmp_path):
    assert driver.load_overrides(tmp_path / "driver_overrides.json") == {}


def test_a_shot_without_blocking_or_library_says_what_to_do(film):
    with pytest.raises(ProjectError, match="block the shot in Blender first"):
        driver.run_driver(film, "S01")
    blocked(film)
    with pytest.raises(ProjectError, match=r"run `story-shorts driver --init-library`"):
        driver.run_driver(film, "S01")
    with pytest.raises(ProjectError, match="no location blockout"):
        driver.init_library(film)


def test_a_second_run_while_one_renders_the_shot_is_refused(film, monkeypatch):
    """It would delete the frames the first is still writing."""
    blocked(film)
    library = film / "03_blender" / "library" / "library.blend"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"never opened")
    p = driver_files.driver_paths(film, "S01")
    half = p.beauty / "f_0001.png"
    half.parent.mkdir(parents=True)
    half.write_bytes(b"being written")
    monkeypatch.setattr(driver.blender, "run_blender", lambda *a, **k: pytest.fail("Blender must not start"))
    with progress.Progress(p.progress, "driver S01", 6):
        for preview in (False, True):
            with pytest.raises(ProjectError, match="the driver render of S01 is still running"):
                driver.run_driver(film, "S01", preview=preview)
    assert half.read_bytes() == b"being written"


def test_masks_of_a_run_cut_off_while_writing_them_stay_as_they_were(tmp_path, monkeypatch):
    ids, masks = tmp_path / "ids", tmp_path / "masks"
    ids.mkdir()
    for n in (1, 2):
        Image.new("RGB", (8, 8)).save(ids / f"f_{n:04d}.png")
        (masks / "box").mkdir(parents=True, exist_ok=True)
        (masks / "box" / f"f_{n:04d}.png").write_bytes(b"of the approved driver")
    seen = []

    def cut_off(image):
        if seen:
            raise KeyboardInterrupt
        seen.append(1)
        return np.ones(image.shape[:2], int)

    monkeypatch.setattr(driver.clay_ids, "id_map", cut_off)
    with pytest.raises(KeyboardInterrupt):
        driver._write_masks(ids, masks, {"box": 1}, 2)
    assert [p.read_bytes() for p in sorted(masks.glob("box/*.png"))] == [b"of the approved driver"] * 2
    monkeypatch.setattr(driver.clay_ids, "id_map", lambda image: np.ones(image.shape[:2], int))
    assert driver._write_masks(ids, masks, {"box": 1, "cup": 2}, 2) == (["box"], ["cup"])
    assert [p.name for p in sorted(masks.iterdir())] == ["box"] and Image.open(masks / "box" / "f_0002.png").size == (8, 8)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ids", "masks"]  # nothing left beside them


def test_an_existing_library_is_never_saved_over(film):
    library = film / "03_blender" / "library" / "library.blend"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"mine")
    with pytest.raises(ProjectError, match="never saved over"):
        driver.init_library(film)
    assert library.read_bytes() == b"mine"


def test_command_refuses_an_edit_only_shot_and_a_missing_id(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    (film / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [{"id": "S02", "edit": {"from": {"shot": "S01"}}}]}), encoding="utf-8")
    assert main(["driver", "S02"]) == 2
    assert "no driver of its own" in capsys.readouterr().err
    assert main(["driver"]) == 2
    assert "name a shot" in capsys.readouterr().err
    assert main(["driver", "--init-library", "--cpu"]) == 2
    assert "takes no shot and no other flag" in capsys.readouterr().err


def test_a_partial_run_names_the_frames_still_to_render(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    monkeypatch.setattr(driver, "run_driver", lambda *a, **k: {
        "complete": False, "missing": [1, 2, 3, 7], "frames": 8, "warnings": [], "rendered": {"beauty": [4]}})
    assert main(["driver", "S01", "--frames", "4"]) == 0
    assert "Still to render: frames 1-3, 7. Run story-shorts driver S01" in capsys.readouterr().out


def test_frames_that_cannot_be_read_are_dropped(tmp_path):
    def png(name, size=(4, 6)):
        Image.new("RGB", size, (9, 9, 9)).save(tmp_path / name)
        return tmp_path / name

    good = png("f_0001.png")
    (tmp_path / "f_0002.png").write_bytes(b"")
    png("f_0003.png").write_bytes(good.read_bytes()[:30])
    png("f_0004.png", (8, 8))  # another size
    damaged = bytearray(good.read_bytes())
    damaged[-30:-12] = b"\x00" * 18  # whole head and tail, broken inside
    (tmp_path / "f_0005.png").write_bytes(bytes(damaged))
    assert driver.verify_frames(tmp_path, (4, 6)) == 4
    assert [p.name for p in tmp_path.glob("*.png")] == ["f_0001.png"]


def test_a_failed_blender_run_names_the_problem(film, monkeypatch):
    blocked(film)
    library = film / "03_blender" / "library" / "a.blend"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"x")

    def fake(root, script, blend, args, **kw):
        spec = json.loads(args[-1].read_text(encoding="utf-8"))
        with open(spec["report"], "w", encoding="utf-8") as f:
            f.write('{"error": "no library has a collection SET_room"}')
        return 1

    monkeypatch.setattr(driver.blender, "run_blender", fake)
    with pytest.raises(ProjectError, match="SET_room"):
        driver.run_driver(film, "S01")
    assert not driver_files.driver_paths(film, "S01").json.exists()


# ---------------------------------------------------------------- with Blender

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("driver")
    root = make_film(tmp, **MEANT)
    assert driver.init_library(root) == ["room"]
    driver.overrides_path(root, "S01").write_text('{"samples": 1}', encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def rendered(built, tmp_path_factory):
    """The film with S01's driver rendered once; (root, result, hashes of the .blends before)."""
    root = tmp_path_factory.mktemp("rendered") / "film"
    shutil.copytree(built, root)
    before = _blend_hashes(root)
    return root, driver.run_driver(root, "S01"), before


@pytest.fixture
def copy(built, tmp_path):
    root = tmp_path / "film"
    shutil.copytree(built, root)
    return root


def _blend_hashes(root) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "03_blender").rglob("*.blend*")}


def _measure(root) -> dict:
    return json.loads(driver_files.driver_paths(root, "S01").measure.read_text(encoding="utf-8"))


def _mask(root, name, n=1):
    return np.asarray(Image.open(driver_files.driver_paths(root, "S01").masks / name / f"f_{n:04d}.png")) > 127


def _override(root, **more):
    driver.overrides_path(root, "S01").write_text(json.dumps({"samples": 1, **more}), encoding="utf-8")


@blender_test
def test_a_render_writes_the_hand_off_and_saves_no_blend(rendered):
    root, result, before = rendered
    p = driver_files.driver_paths(root, "S01")
    assert result["complete"] and result["rendered"]["beauty"] == [1, 2, 3, 4, 5, 6]
    assert _blend_hashes(root) == before  # neither the shot's .blend nor the library, and no .blend1 beside them
    for path in (p.mp4, p.sheet, p.preview_top, p.preview_side, p.measure, p.json):
        assert path.stat().st_size > 0, path
    assert len(list(p.beauty.glob("f_*.png"))) == 6 and not p.props_rgba.exists()

    data = driver_files.load(root, "S01")
    assert (data["frames"], data["duration_s"], data["size"], data["fps"]) == (6, 0.25, [720, 1280], 24)
    assert data["light_state"] == "night"  # the shot's state_in.light
    assert data["movers"] == ["mira"] and data["people"] == ["mira"] and data["locked_props"] == []
    assert data["masks"] == ["cup", "mira"] and data["masks_empty_dropped"] == ["set_room_door"]  # off camera
    assert data["camera"]["name"] == "shot_cam" and data["camera"]["animated"] is False
    assert data["first_pose"]["mira"]["mira_root"]["world"]["loc"][0] == pytest.approx(-0.6)
    assert data["last_pose"]["mira"]["mira_root"]["world"]["loc"][0] == pytest.approx(-0.2)
    assert data["sources"] == ["03_blender/shots/S01/S01.blend", "03_blender/library/library.blend",
                               "03_blender/shots/S01/driver_overrides.json", "03_blender/clay-values.json"]
    assert progress.read(p.progress)["state"] == "done" and p.progress in progress.find(root)

    for n in (1, 6):
        mira, cup = _mask(root, "mira", n), _mask(root, "cup", n)
        assert mira.sum() > 1000 and cup.sum() > 500 and not (mira & cup).any()
    # the window cut by the location's boolean is open: the night sky shows through the library's wall
    beauty = np.asarray(Image.open(p.beauty / "f_0001.png").convert("RGB")).astype(int)
    assert beauty[348, 498, 2] > beauty[348, 498, 0] and beauty[348, 250, 0] > beauty[348, 250, 2]
    decoded = subprocess.run(media.decode_args(p.mp4), stdin=subprocess.DEVNULL, capture_output=True, check=True)
    first = np.frombuffer(decoded.stdout[:720 * 1280 * 3], np.uint8).reshape(1280, 720, 3)[:, :, ::-1]
    assert np.abs(first.astype(int).mean(axis=(0, 1)) - beauty.mean(axis=(0, 1))).max() < 1.0  # exact colour
    assert driver_files.driver_state(root, "S01") == "unapproved"


@blender_test
def test_the_command_reports_and_names_the_next_step(rendered, tmp_path, monkeypatch, capsys):
    source, _result, _before = rendered
    root = tmp_path / "film"
    shutil.copytree(source, root)
    monkeypatch.chdir(root)
    assert main(["driver", "S01"]) == 0
    out = capsys.readouterr().out
    assert "Every frame was already there" in out and "03_blender/shots/S01/driver/S01_driver.mp4" in out
    assert "no real face and no private text: story-shorts approve S01:driver --face-free" in out
    assert "the blocking has 6 frames; the shot is 0.25 s" not in out  # they agree
    assert "Motion checks S01: 0 must-fix" in out and (root / "qc" / "motion" / "S01.md").is_file()

    shots = root / "05_prompts" / "shots.json"
    meant = shots.read_text(encoding="utf-8")
    spec = json.loads(meant)
    for key in MEANT:
        del spec["shots"][0][key]
    shots.write_text(json.dumps(spec), encoding="utf-8")
    assert main(["driver", "S01"]) == 0  # judged again from the facts on disk, with no new render
    out = capsys.readouterr().out
    assert "should-fix: S01: mira faces the lens on frames 1-6" in out  # a look under a second warns only
    assert "MUST-FIX: S01: mira's planted contact part slides" in out and "Fix the 1 must-fix motion flag in" in out
    assert "approve S01:driver" not in out
    with pytest.raises(ProjectError, match="1 must-fix motion flag:"):
        approve(root, "S01:driver")
    shots.write_text(meant, encoding="utf-8")

    approve(root, "S01:driver")
    assert main(["driver", "S01", "--frames", "2"]) == 0
    assert "still approved" in capsys.readouterr().out


@blender_test
def test_motion_facts_and_linear_inbetweens(rendered):
    root, _result, _before = rendered
    m = _measure(root)
    assert (m["schema"], m["frame_count"], m["shot"]) == (1, 6, "S01")
    assert m["scene_fingerprint"] == driver_files.load(root, "S01")["scene_fingerprint"]
    assert m["entities"]["mira"]["kind"] == "character" and m["entities"]["cup"]["kind"] == "prop"
    assert m["entities"]["set_room_door"]["kind"] == "mover" and m["entities"]["set_room_floor"]["ground"]
    rows = m["frames"]
    # keys on 1, 3 and 5 held (constant): the frames between are now halfway, for the walk and the door
    x = [r["chars"]["mira"]["com"][0] for r in rows]
    assert x[1] == pytest.approx((x[0] + x[2]) / 2, abs=0.003) and x[1] - x[0] > 0.08
    assert [round(r["movers"]["set_room_door"]["angle_deg"]) for r in rows] == [0, 10, 20, 30, 40, 40]
    mira, cup = rows[0]["chars"]["mira"], rows[0]["props"]["cup"]
    assert abs(mira["gap"]) < 0.002 and abs(cup["gap"]) < 0.002 and cup["tilt_deg"] == 0
    assert mira["parts"]["mira_foot_L"]["carrier"] == "set_room_floor" and len(mira["hull"]) >= 4
    assert mira["head"]["source"] == "eyes" and mira["head"]["lens_deg"] < 35 and mira["head"]["on_screen"]
    assert mira["head"]["hidden_by"] is None
    assert set(rows[0]["movers"]["set_room_door"]["clearance"]) == {"set_room_table", "set_room_wall_far",
                                                                    "set_room_wall_left"}
    assert ["set_room_floor", "mira", 0.0] in rows[0]["pairs"]


@blender_test
def test_a_rerun_renders_only_what_is_missing(rendered, tmp_path):
    source, _result, _before = rendered
    root = tmp_path / "film"
    shutil.copytree(source, root)
    p = driver_files.driver_paths(root, "S01")
    approve(root, "S01:driver")
    mp4 = p.mp4.read_bytes()
    kept = {f: f.stat().st_mtime_ns for f in (p.beauty / "f_0001.png", p.beauty / "f_0003.png",
                                              p.dir / "ids" / "f_0002.png")}
    (p.beauty / "f_0002.png").unlink()
    (p.beauty / "f_0004.png").write_bytes(b"")  # empty
    cut = p.dir / "ids" / "f_0001.png"  # the last frame drawn then has the character somewhere else
    cut.write_bytes(cut.read_bytes()[:200])  # cut off
    views = [np.asarray(Image.open(v)) for v in (p.preview_top, p.preview_side)]
    damaged = bytearray((p.beauty / "f_0006.png").read_bytes())
    damaged[100:200] = b"\x00" * 100  # unreadable
    (p.beauty / "f_0006.png").write_bytes(bytes(damaged))
    shutil.rmtree(p.masks / "cup")

    result = driver.run_driver(root, "S01")

    assert result["complete"] and result["rendered"] == {"beauty": [2, 4, 6], "ids": [1]}
    for view, path in zip(views, (p.preview_top, p.preview_side)):  # the same views, whatever was drawn last
        assert np.array_equal(view, np.asarray(Image.open(path))), path.name
    assert {f: f.stat().st_mtime_ns for f in kept} == kept
    assert len(list((p.masks / "cup").glob("f_*.png"))) == 6
    assert p.mp4.read_bytes() == mp4 and driver_files.driver_state(root, "S01") == "approved"
    assert progress.read(p.progress)["frames_total"] == 4


@blender_test
def test_overrides_frames_cpu_and_preview(copy):
    p = driver_files.driver_paths(copy, "S01")
    _override(copy, light_state="day", move={"cup": {"offset": [0, 0, 0.06]}}, camera={"keys": [
        {"frame": 1, "loc": [0.4, -3.0, 1.3], "look": [0, 0, 0.4], "lens": 30},
        {"frame": 6, "loc": [0.4, -2.6, 1.3], "look": [0, 0, 0.4]}]})

    part = driver.run_driver(copy, "S01", frames=[2, 3], cpu=True)
    assert not part["complete"] and part["missing"] == [1, 4, 5, 6] and part["rendered"]["beauty"] == [2, 3]
    assert part["device"] == "CPU" and not p.mp4.exists() and not p.json.exists() and not p.measure.exists()

    result = driver.run_driver(copy, "S01", cpu=True)
    assert result["complete"] and result["rendered"]["beauty"] == [1, 4, 5, 6]
    data = driver_files.load(copy, "S01")
    assert data["light_state"] == "day" and data["render"]["device"] == "CPU"
    assert data["camera"]["loc"] == [0.4, -3.0, 1.3] and data["camera"]["loc_last"] == [0.4, -2.6, 1.3]
    assert data["camera"]["animated"] and data["camera"]["lens"] == 30
    assert _measure(copy)["frames"][0]["props"]["cup"]["gap"] == pytest.approx(0.06, abs=0.002)  # it hovers

    before = (p.json.read_bytes(), p.measure.read_bytes(), p.mp4.read_bytes())
    preview = driver.run_driver(copy, "S01", preview=True)
    assert preview["complete"] and preview["mp4"] == p.dir / "preview" / "S01_preview.mp4"
    assert preview["sheet"].is_file() and preview["mp4"].is_file()
    with Image.open(p.dir / "preview" / "f_0001.png") as im:
        assert im.size == (360, 640)
    assert (p.json.read_bytes(), p.measure.read_bytes(), p.mp4.read_bytes()) == before

    _override(copy)  # the override is part of the fingerprint: every frame is rendered again
    again = driver.run_driver(copy, "S01")
    assert again["rendered"]["beauty"] == [1, 2, 3, 4, 5, 6]


# The library as a film's author would leave it: a textured cup of its own (taller than the stand-in) under PROPS,
# a taller table, a casing the location never had, and a material for the character's body.
AUTHOR = COMMON + """
lib = bpy.data.filepath
def paint(name, rgb):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    node = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    node.inputs["Base Color"].default_value = (*rgb, 1.0)
    return m
model = box("cup", 0.14, 0.14, 0.36, x=3.0, coll=bpy.data.collections["PROPS"])
model.data.materials.append(paint("cup_paint", (0.0, 0.8, 0.0)))
for v in bpy.data.objects["set_room_table"].data.vertices:
    v.co.z *= 1.6
casing = box("casing", 0.1, 0.1, 1.0, x=-1.6, y=1.8, coll=bpy.data.collections["SET_room"])
paint("for:mira_body*", (0.0, 0.0, 0.9)).use_fake_user = True
bpy.ops.wm.save_as_mainfile(filepath=lib)
"""

# The shot leaves a wall of the location out, and the cup is only there from frame 3.
LEAVE_OUT = """
import bpy
bpy.data.objects.remove(bpy.data.objects["set_room_wall_left"])
cup = bpy.data.objects["cup"]
for frame, hidden in ((1, True), (3, False)):
    cup.hide_render = hidden
    cup.keyframe_insert("hide_render", frame=frame)
bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
"""


@blender_test
def test_the_library_dresses_the_shot_and_locks_its_props(copy, tmp_path):
    run_in_blender(tmp_path, AUTHOR, copy, copy / "03_blender" / "library" / "library.blend")
    run_in_blender(tmp_path, LEAVE_OUT, copy, clay.clay_paths(copy, "S01").blend)
    before = _blend_hashes(copy)

    result = driver.run_driver(copy, "S01")

    assert result["complete"] and _blend_hashes(copy) == before
    assert any("set_room_table" in w and "differs in size" in w for w in result["warnings"])
    data = driver_files.load(copy, "S01")
    assert data["locked_props"] == ["cup"]
    entities = _measure(copy)["entities"]
    assert "casing" in entities and "set_room_wall_left" not in entities  # added by the author; left out by the shot
    assert not any("standin" in name for name in entities)
    assert entities["cup"]["locked"] and entities["cup"]["parts"] == ["cup"]
    assert entities["set_room_table"]["box"][5] == pytest.approx(0.8)  # the library's mesh
    assert data["last_pose"]["cup"]["cup"]["world"]["loc"] == pytest.approx([0.45, -0.2, 0.0])  # where the stand-in is

    # the library's cup is where the stand-in is, at its own height, and only from frame 3
    assert not _mask(copy, "cup", 1).any() and _mask(copy, "cup", 3).any()
    cup = _mask(copy, "cup", 6)
    rows = np.nonzero(cup.any(axis=1))[0]
    cols = np.nonzero(cup.any(axis=0))[0]
    assert (rows[-1] - rows[0]) > 1.7 * (cols[-1] - cols[0])  # 0.36 m tall on 0.14 m: the stand-in is 0.18
    p = driver_files.driver_paths(copy, "S01")
    for n, shown in ((1, False), (6, True)):
        with Image.open(p.props_rgba / f"f_{n:04d}.png") as im:
            rgba = np.asarray(im.convert("RGBA"))
        assert bool(rgba[..., 3].any()) == shown
        assert not rgba[(rgba[..., 3] > 0) & (rgba[..., 3] < driver.LOW_ALPHA)].any()
    assert (rgba[..., 3] > 200)[cup].mean() > 0.9 and (rgba[..., 3] > 0)[~cup].mean() < 0.01  # the props alone
    assert rgba[cup][:, 1].mean() > rgba[cup][:, 0].mean() * 1.5  # its own paint
    beauty = np.asarray(Image.open(p.beauty / "f_0006.png").convert("RGB"))
    body = _mask(copy, "mira", 6)
    red, _green, blue = (beauty[body][:, i].mean() for i in range(3))
    head_rows = np.nonzero(body.any(axis=1))[0]
    lower = body.copy()
    lower[:head_rows[0] + (head_rows[-1] - head_rows[0]) // 2] = False
    assert beauty[lower][:, 2].mean() > beauty[lower][:, 0].mean()  # the for: material, over the clay red
    assert red > 0 and blue > 0


# a prop of the library's for a stand-in that the blocking puts away by a scale of nothing on frames 1-3
BALL_PROP = COMMON + """
box("ball", 0.2, 0.2, 0.2, coll=bpy.data.collections["PROPS"])
bpy.ops.wm.save_mainfile()
"""
BALL_STAND_IN = COMMON + """
ball = box("ball", 0.2, 0.2, 0.2, x=0.3, y=-0.5)
for frame, size in ((1, 0.0), (4, 1.0)):
    ball.scale = (size, size, size)
    ball.keyframe_insert("scale", frame=frame)
for layer in ball.animation_data.action.layers:
    for strip in layer.strips:
        for bag in strip.channelbags:
            for fc in bag.fcurves:
                for kp in fc.keyframe_points:
                    kp.interpolation = "CONSTANT"
bpy.ops.wm.save_mainfile()
"""


@blender_test
def test_a_library_prop_is_put_away_with_its_stand_in(copy, tmp_path):
    run_in_blender(tmp_path, BALL_PROP, copy, copy / "03_blender" / "library" / "library.blend")
    run_in_blender(tmp_path, BALL_STAND_IN, copy, clay.clay_paths(copy, "S01").blend)
    assert driver.run_driver(copy, "S01")["complete"]
    p = driver_files.driver_paths(copy, "S01")
    for n, shown in ((1, False), (3, False), (4, True), (6, True)):
        assert bool(_mask(copy, "ball", n).any()) == shown, n
        with Image.open(p.props_rgba / f"f_{n:04d}.png") as im:
            assert bool(np.asarray(im.convert("RGBA"))[..., 3].any()) == shown, n


@blender_test
def test_a_library_without_the_room_or_the_lights_says_so(copy, tmp_path):
    _override(copy, light_state="dusk")
    with pytest.raises(ProjectError, match=r"'dusk' is not in library.blend; it has: day, night"):
        driver.run_driver(copy, "S01")
    library = copy / "03_blender" / "library" / "library.blend"
    run_in_blender(tmp_path, """
import bpy
for c in [c for c in bpy.data.collections if c.name.startswith("LIGHTS_")]:
    bpy.data.collections.remove(c)
bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
""", copy, library)
    _override(copy)
    with pytest.raises(ProjectError, match=r"has no lights: it needs a LIGHTS_<state> collection"):
        driver.run_driver(copy, "S01")
    run_in_blender(tmp_path, """
import bpy
bpy.data.collections.remove(bpy.data.collections["SET_room"])
bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
""", copy, library)
    with pytest.raises(ProjectError, match=r"no library has a collection SET_room"):
        driver.run_driver(copy, "S01")


# Extra blocking for the facts: a block sunk into the table, and one that tips over and stands itself up again.
FAULTS = """
for name, x, y, z in (("sunk", 1.0, 1.0, 0.45), ("topple", -0.2, -0.6, 0.0)):
    box(name, 0.2, 0.2, 0.3, x=x, y=y, z=z)
t = bpy.data.objects["topple"]
for frame, turn in ((1, 0.0), (3, 60.0), (5, 0.0)):
    t.rotation_euler.x = math.radians(turn)
    t.location.z = 0.2 if turn else 0.0
    t.keyframe_insert("rotation_euler", frame=frame)
    t.keyframe_insert("location", frame=frame)
grip = bpy.data.objects["cup"].constraints.new("CHILD_OF")  # picked up from frame 4
grip.target = bpy.data.objects["mira_body"]
grip.inverse_matrix = bpy.data.objects["mira_body"].matrix_world.inverted()
for frame, held in ((3, 0.0), (4, 1.0)):
    grip.influence = held
    grip.keyframe_insert("influence", frame=frame)
"""


@blender_test
def test_measure_alone_records_penetration_and_self_righting(built, tmp_path):
    root = make_film(tmp_path, FAULTS)
    shutil.copytree(built / "03_blender" / "library", root / "03_blender" / "library", dirs_exist_ok=True)

    path = driver.run_measure(root, "S01")

    p = driver_files.driver_paths(root, "S01")
    assert path == p.measure and not p.beauty.exists() and not p.mp4.exists()
    rows = _measure(root)["frames"]
    depth = next(d for a, b, d in rows[0]["pairs"] if {a, b} == {"sunk", "set_room_table"})
    assert depth == pytest.approx(-0.05, abs=0.01)
    assert [r["props"]["cup"]["parent"] for r in rows] == [None] * 3 + ["mira_body"] * 3
    tilts = [round(r["props"]["topple"]["tilt_deg"]) for r in rows]
    assert tilts == [0, 30, 60, 30, 0, 0]


# the character's root under an empty that was turned a quarter when it was parented, keeping the transform
TURNED_PARENT = COMMON + """
rig = bpy.data.objects.new("rig", None)
bpy.context.scene.collection.objects.link(rig)
rig.rotation_euler.z = math.radians(90)
bpy.context.view_layer.update()
root = bpy.data.objects["mira_root"]
root.parent, root.matrix_parent_inverse = rig, rig.matrix_world.inverted()
bpy.ops.wm.save_mainfile()
"""


@blender_test
def test_a_move_shifts_a_whole_character_once_and_in_world_metres(copy, tmp_path):
    run_in_blender(tmp_path, TURNED_PARENT, copy, clay.clay_paths(copy, "S01").blend)

    def measured():
        driver.run_measure(copy, "S01")
        mira = _measure(copy)["frames"][0]["chars"]["mira"]
        return np.array([mira["com"], mira["head"]["centre"]])

    before = measured()
    _override(copy, move={"mira*": {"offset": [0.2, 0, 0]}})  # the root, its parts and the parts' parts all match
    assert measured() - before == pytest.approx(np.array([[0.2, 0, 0], [0.2, 0, 0]]), abs=1e-3)


# a second character's parts, loose in the blocking until the shot's row lists it, when they become one mask group
SECOND = COMMON + """
box("bo_body", 0.3, 0.2, 0.5, x=0.35, y=-0.3)
box("bo_head", 0.2, 0.2, 0.2, x=0.35, y=-0.3, z=0.5)
bpy.ops.wm.save_mainfile()
"""


@blender_test
def test_a_changed_cast_draws_the_id_colours_again(copy, tmp_path):
    run_in_blender(tmp_path, SECOND, copy, clay.clay_paths(copy, "S01").blend)
    driver.run_driver(copy, "S01")
    mira = _mask(copy, "mira")
    folder = copy / "02_references" / "characters" / "bo"
    folder.mkdir(parents=True)
    (folder / "character.md").write_text("# Character: Bo\n\n- **Type:** animal\n", encoding="utf-8")
    Image.new("RGB", (8, 8), (20, 40, 200)).save(folder / "character-sheet.png")
    shots = copy / "05_prompts" / "shots.json"
    spec = json.loads(shots.read_text(encoding="utf-8"))
    spec["shots"][0]["characters"] = ["mira", "bo"]
    shots.write_text(json.dumps(spec), encoding="utf-8")

    result = driver.run_driver(copy, "S01")

    assert result["rendered"] == {"beauty": [], "ids": [1, 2, 3, 4, 5, 6]}
    assert "bo" in result["masks"] and "mira" in result["masks"] and "bo_head" not in result["masks"]
    assert np.array_equal(_mask(copy, "mira"), mira)  # not read with the colours of the old numbering


TWO_NAMES = COMMON + """
box("\u676f", 0.1, 0.1, 0.1, x=-0.2, y=-0.4)
box("\u706f", 0.1, 0.1, 0.1, x=0.2, y=-0.4)
bpy.ops.wm.save_mainfile()
"""


@blender_test
def test_things_named_in_another_script_stay_apart(copy, tmp_path):
    run_in_blender(tmp_path, TWO_NAMES, copy, clay.clay_paths(copy, "S01").blend)
    driver.run_measure(copy, "S01")
    entities = _measure(copy)["entities"]
    assert entities["\u676f"]["parts"] == ["\u676f"] and entities["\u706f"]["parts"] == ["\u706f"]


# switches drawn on twos: a cup taken up by a child-of turned on at frame 3, and a block that appears by its scale
SWITCHES = COMMON + """
from mathutils import Matrix
cup = bpy.data.objects["cup"]
held = cup.constraints.new("CHILD_OF")
held.target = bpy.data.objects["mira_root"]
held.inverse_matrix = Matrix.Translation((0, 0, 0.3))
dot = box("dot", 0.1, 0.1, 0.4, x=-0.2, y=-0.4)
for frame, on in ((1, 0.0), (3, 1.0)):
    held.influence = on
    held.keyframe_insert("influence", frame=frame)
    dot.scale = (on, on, on)
    dot.keyframe_insert("scale", frame=frame)
for o in (cup, dot):
    for layer in o.animation_data.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in bag.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = "CONSTANT"
bpy.ops.wm.save_mainfile()
"""


@blender_test
def test_a_switch_drawn_on_twos_stays_a_switch(copy, tmp_path):
    run_in_blender(tmp_path, SWITCHES, copy, clay.clay_paths(copy, "S01").blend)
    driver.run_measure(copy, "S01")
    rows = _measure(copy)["frames"][:3]
    cup = [r["props"]["cup"]["com"] for r in rows]
    assert cup[1] == cup[0] and cup[2] != cup[0]  # not half taken on the frame between
    assert ["dot" in r["props"] for r in rows] == [False, False, True]  # nor half grown: nothing, then whole
    assert rows[2]["props"]["dot"]["com"][2] == pytest.approx(0.2, abs=1e-3)


# a sheet of paper, a mesh with no thickness, that drops through the air
PAPER = COMMON + """
me = bpy.data.meshes.new("paper")
me.from_pydata([(-0.1, -0.1, 0), (0.1, -0.1, 0), (0.1, 0.1, 0), (-0.1, 0.1, 0)], [], [(0, 1, 2, 3)])
paper = bpy.data.objects.new("paper", me)
bpy.context.scene.collection.objects.link(paper)
for frame, z in ((1, 1.6), (3, 1.4), (5, 1.0), (6, 0.8)):
    paper.location = (0.2, -0.4, z)
    paper.keyframe_insert("location", frame=frame)
bpy.ops.wm.save_mainfile()
"""


@blender_test
def test_a_thing_with_no_thickness_is_weighed_at_its_middle(copy, tmp_path):
    run_in_blender(tmp_path, PAPER, copy, clay.clay_paths(copy, "S01").blend)
    driver.run_measure(copy, "S01")
    assert _measure(copy)["frames"][0]["props"]["paper"]["com"] == pytest.approx([0.2, -0.4, 1.6], abs=1e-3)
    checks = motion_check.report(copy, "S01")
    assert [f["check"] for f in checks["flags"] if f["id"].endswith(":paper")] == ["gravity"]
