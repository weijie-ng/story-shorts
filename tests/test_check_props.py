"""`story-shorts check-props`: a row per key prop over every shot it appears in, the reference first, and its size
against the clay or driver mask. Pictures are synthetic: a red block on a mottled grey wall."""
import json
import subprocess

import numpy as np
import pytest
from PIL import Image

from story_shorts import blender, check_props, driver_files
from story_shorts.cli import main
from story_shorts.project import ProjectError

SIZE = (360, 640)
PLAN = (140, 280, 220, 360)  # left, top, right, bottom of the planned prop


def _scene(box=PLAN, colour=(210, 30, 30)):
    rng = np.random.default_rng(1)  # a soft mottled wall
    small = Image.fromarray(rng.integers(80, 150, (SIZE[1] // 20, SIZE[0] // 20), np.uint8))
    img = np.array(small.resize(SIZE, Image.BICUBIC))[..., None].repeat(3, axis=2)
    if box:
        img[box[1]:box[3], box[0]:box[2]] = colour
    return img


def _mask(box=PLAN):
    m = np.zeros((SIZE[1], SIZE[0]), bool)
    m[box[1]:box[3], box[0]:box[2]] = True
    return m


def _prop(root, name):
    folder = root / "02_references" / "props" / name
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (100, 100), (0, 0, 255)).save(folder / "hero.png")


def _shots(root, **actions):
    spec = {"shots": [{"id": sid, "action": text} for sid, text in actions.items()]}
    (root / "05_prompts").mkdir(parents=True, exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")


def _driver_mask(root, sid, name, box=PLAN):
    folder = driver_files.driver_paths(root, sid).masks / name
    folder.mkdir(parents=True, exist_ok=True)
    Image.fromarray(_mask(box).astype(np.uint8) * 255).save(folder / "f_0001.png")


def _take(root, sid, picture):
    png = root / f"{sid}.png"
    Image.fromarray(picture).save(png)
    clip = root / "06_generations" / f"{sid}_T01_360p.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(png), "-t", "0.5", "-r", "24", "-pix_fmt",
                    "yuv444p", "-c:v", "libx264", "-crf", "8", str(clip)], check=True, capture_output=True)
    png.unlink()
    (root / "05_prompts" / f"{sid}.md").write_text("| T01 | 360p |  |  |\n", encoding="utf-8")


def _report(root):
    return json.loads((root / "qc" / "props" / "props.json").read_text(encoding="utf-8"))


def test_the_take_box_is_read_from_the_picture():
    drawn = (130, 280, 230, 360)  # a quarter wider than planned
    box, why = check_props.take_box(_scene(drawn)[..., ::-1], _mask())
    assert why == "" and np.allclose(box, drawn, atol=3)


def test_a_prop_that_does_not_stand_out_cannot_be_judged():
    box, why = check_props.take_box(np.full((640, 360, 3), 100, np.uint8), _mask())
    assert box is None and "cannot judge" in why
    assert check_props.take_box(_scene(), _mask((10, 10, 18, 18)))[1] == "too small to measure"


def test_a_size_off_by_the_limit_is_flagged():
    assert check_props.off(1.1, 10) and check_props.off(0.9, 10)
    assert not check_props.off(1.09, 10) and not check_props.off(None, 10)


def test_boxes_given_by_eye_are_read_and_checked():
    got = check_props.parse_boxes(["S01:lamp=10,20,30,40"])
    assert got[("S01", "lamp")]["right"] == 30
    with pytest.raises(ProjectError, match="SHOT:PROP"):
        check_props.parse_boxes(["lamp=10,20,30,40"])


@pytest.mark.ffmpeg
def test_every_prop_has_one_row_over_every_shot_it_appears_in(film, monkeypatch, capsys):
    _prop(film, "lamp")
    _prop(film, "cup")
    _shots(film, S01="The lamp glows.", S02="A lamp on a table beside the cup.", S03="The lamp falls.", S04="Empty.")
    _driver_mask(film, "S01", "lamp")
    _driver_mask(film, "S02", "lamp")
    _take(film, "S01", _scene((130, 280, 230, 360)))  # 1.25 as wide as planned
    _take(film, "S02", _scene())
    monkeypatch.chdir(film)
    assert main(["check-props"]) == 0
    data = _report(film)
    lamp = {r["shot"]: r for r in data["props"]["lamp"]["shots"]}
    assert list(lamp) == ["S01", "S02", "S03"] and data["props"]["lamp"]["reference"].endswith("lamp/hero.png")
    assert lamp["S01"]["width_ratio"] == pytest.approx(1.25, abs=0.05) and lamp["S01"]["take"] == "T01"
    assert lamp["S02"]["width_ratio"] == pytest.approx(1.0, abs=0.05)
    assert lamp["S03"]["width_ratio"] is None and lamp["S03"]["note"] == "nothing rendered yet"
    assert [r["shot"] for r in data["props"]["cup"]["shots"]] == ["S02"]
    flag, = data["flags"]
    assert flag["category"] == "prop_size" and flag["severity"] == "medium" and "lamp in S01 T01" in flag["text"]
    sheet = np.array(Image.open(film / check_props.SHEET).convert("RGB"))
    assert tuple(sheet[100, 100]) == (0, 0, 255)  # the reference opens the first row
    assert "| lamp | S01 | T01 | 1." in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_a_box_read_by_eye_is_used_and_an_unmeasured_shot_says_why(film):
    _prop(film, "lamp")
    _shots(film, S01="The lamp glows.", S02="The lamp again.")
    _driver_mask(film, "S01", "lamp")
    _take(film, "S01", _scene())
    _take(film, "S02", _scene())
    check_props.check_props(film, ["lamp"], check_props.parse_boxes(["S01:lamp=38.9,43.75,66.7,56.25"]))
    rows = {r["shot"]: r for r in _report(film)["props"]["lamp"]["shots"]}
    assert rows["S01"]["width_ratio"] == pytest.approx(1.25, abs=0.02) and rows["S01"]["note"] == "box given by eye"
    assert "no clay or driver mask: not measured" in rows["S02"]["note"]


def test_an_unknown_prop_is_named(film):
    _prop(film, "lamp")
    with pytest.raises(ProjectError, match="the props are lamp"):
        check_props.check_props(film, ["lamps"])


def _fake_blender(monkeypatch, code=0):
    calls = []

    def run(root, script, blend=None, args=(), **kw):
        args = [str(a) for a in args]
        calls.append(args)
        if code == 0:
            out = args[args.index("--out") + 1]
            img = np.zeros((SIZE[1], SIZE[0], 3), np.uint8)
            from story_shorts import clay_ids

            r, g = clay_ids.id_rgb(1)
            img[PLAN[1]:PLAN[3], PLAN[0]:PLAN[2]] = (r, g, 0)
            from pathlib import Path

            Path(out).mkdir(parents=True, exist_ok=True)
            Image.fromarray(img).save(Path(out) / "f_0001.png")
            (Path(out) / "ids.json").write_text(json.dumps({"props": ["lamp"], "frames": [1]}), encoding="utf-8")
        return code

    monkeypatch.setattr(blender, "run_blender", run)
    return calls


def _blend(root, sid="S01"):
    from story_shorts import clay, clay_values

    blend = clay.clay_paths(root, sid).blend
    blend.parent.mkdir(parents=True, exist_ok=True)
    blend.write_bytes(b"a blend")
    values = root / clay_values.VALUES
    if not values.is_file():
        values.parent.mkdir(parents=True, exist_ok=True)
        values.write_text(json.dumps({"rules": []}), encoding="utf-8")
    return blend


def test_a_shot_with_a_blend_gets_its_masks_once(film, monkeypatch):
    calls = _fake_blender(monkeypatch)
    blend = _blend(film)
    got = check_props.blender_masks(film, "S01", ["lamp"])
    assert got["lamp"][0][0] == 1 and (got["lamp"][0][1] == _mask()).all()
    check_props.blender_masks(film, "S01", ["lamp"])
    assert len(calls) == 1
    blend.write_bytes(b"a changed blend")
    check_props.blender_masks(film, "S01", ["lamp"])
    assert len(calls) == 2


@pytest.mark.ffmpeg
def test_without_blender_the_shot_says_it_is_not_measured(film, monkeypatch):
    def run(*a, **k):
        raise ProjectError("Blender was not found")

    monkeypatch.setattr(blender, "run_blender", run)
    _prop(film, "lamp")
    _shots(film, S01="The lamp.", S02="The lamp.")
    _blend(film, "S01")
    _blend(film, "S02")
    check_props.check_props(film)
    notes = _report(film)["notes"]
    assert [n for n in notes if "no prop masks from its .blend" in n] == ["S01: no prop masks from its .blend: "
                                                                         "Blender was not found"]


BUILD = """
import sys, bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scene.collection.objects.link(cam)
cam.location = (0, -10, 0)
cam.rotation_euler = (1.5707963, 0, 0)
scene.camera = cam
for name, x, size in (("Lamp_base", 0.0, 1.0), ("wall", 3.0, 1.0)):
    bpy.ops.mesh.primitive_cube_add(size=size, location=(x, 0, 0))
    bpy.context.object.name = name
scene.frame_start, scene.frame_end = 1, 30
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


@pytest.mark.blender
def test_blender_renders_where_the_prop_shows(film):
    from story_shorts import clay

    _blend(film)
    blend = clay.clay_paths(film, "S01").blend
    script = film / "build.py"
    script.write_text(BUILD, encoding="utf-8")
    assert blender.run_blender(film, script, None, [str(blend)]) == 0
    before = blend.read_bytes()
    got = check_props.blender_masks(film, "S01", ["lamp", "cup"])
    assert list(got) == ["lamp"] and [f for f, _ in got["lamp"]] == [1, 13, 25]
    left, top, right, bottom = check_props.mask_box(got["lamp"][0][1])
    w, h = got["lamp"][0][1].shape[::-1]
    assert abs((left + right) / 2 - w / 2) <= 2 and abs((top + bottom) / 2 - h / 2) <= 2
    assert abs((right - left) - (bottom - top)) <= 2  # the cube alone, not the wall beside it
    assert blend.read_bytes() == before
