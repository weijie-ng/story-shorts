"""`story-shorts check-props`: a row per key prop over every shot it appears in, the reference first, and its size
against the clay or driver mask. Pictures are synthetic: a red block on a mottled grey wall."""
import json
import shutil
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


@pytest.mark.filterwarnings("error")
def test_a_prop_too_thin_to_measure_says_so():
    """A ring, a thin diagonal stick and a prop cut in two fill a fair box and have no middle to read."""
    yy, xx = np.mgrid[:SIZE[1], :SIZE[0]]
    ring = np.abs(np.hypot(xx - 180, yy - 320) - 40) < 4
    stick = _mask() & (np.abs((xx - 140) - (yy - 280)) < 4)
    halves = _mask((140, 280, 154, 360)) | _mask((206, 280, 220, 360))
    for mask in (ring, stick, halves):
        assert check_props.take_box(_scene()[..., ::-1], mask) == (None, "too thin to measure: use --box")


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


@pytest.mark.ffmpeg
def test_a_take_of_another_shape_and_a_hidden_prop_are_not_measured(film):
    _prop(film, "lamp")
    _shots(film, S01="The lamp.", S02="The lamp.", S03="The lamp.")
    _driver_mask(film, "S01", "lamp")
    _driver_mask(film, "S02", "lamp", (0, 0, 0, 0))  # the plan never shows it
    _driver_mask(film, "S03", "lamp")
    _take(film, "S01", np.array(Image.fromarray(_scene()).resize((640, 360))))
    _take(film, "S02", _scene())
    (film / "06_generations" / "S03_T01_360p.mp4").write_bytes(b"not a video")
    (film / "05_prompts" / "S03.md").write_text("| T01 | 360p |  |  |\n", encoding="utf-8")
    check_props.check_props(film, ["lamp"], check_props.parse_boxes(["S02:lamp=10,10,30,30"]))
    rows = {r["shot"]: r for r in _report(film)["props"]["lamp"]["shots"]}
    assert all(r["width_ratio"] is None for r in rows.values()) and _report(film)["flags"] == []
    assert "shape (640 x 360) is not the plan's" in rows["S01"]["note"]
    assert rows["S02"]["note"] == "hidden in the plan: not measured; --box not used"
    assert "its take cannot be read" in rows["S03"]["note"]


@pytest.mark.parametrize("box", ["S09:lamp=1,2,30,40", "S01:lmap=1,2,30,40"])
def test_a_box_for_no_shot_or_prop_is_refused(film, box):
    _prop(film, "lamp")
    _shots(film, S01="The lamp.")
    with pytest.raises(ProjectError, match="--box S0"):
        check_props.check_props(film, ["lamp"], check_props.parse_boxes([box]))


@pytest.mark.parametrize("route,renders", [("blender", 1), ("driver", 0), ("frames", 0)])
def test_a_shot_is_held_to_the_plan_of_its_route(film, monkeypatch, route, renders):
    calls = _fake_blender(monkeypatch)
    _blend(film)
    _driver_mask(film, "S01", "lamp", (10, 10, 60, 60))  # left behind by another try
    (film / "05_prompts").mkdir(parents=True, exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": [{"id": "S01", "route": route}]}),
                                                    encoding="utf-8")
    got = check_props.plan_masks(film, "S01", ["lamp"])
    assert len(calls) == renders
    want = {"blender": PLAN, "driver": (10, 10, 60, 60), "frames": None}[route]
    assert (check_props.mask_box(got["lamp"][0][1]) if got else None) == want


@pytest.mark.ffmpeg
@pytest.mark.parametrize("limit,flags", [("", 1), ("prop_size_pct = 11\n", 0)])
def test_exactly_the_films_limit_is_flagged(film, limit, flags):
    toml = film / "story-shorts.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("[checks]\n", "[checks]\n" + limit), encoding="utf-8")
    _prop(film, "lamp")
    _shots(film, S01="The lamp.")
    _driver_mask(film, "S01", "lamp")
    _take(film, "S01", _scene())
    wider = check_props.parse_boxes(["S01:lamp=38.889,43.75,63.333,56.25"])  # 88 px against the planned 80
    check_props.check_props(film, ["lamp"], wider)
    assert _report(film)["props"]["lamp"]["shots"][0]["width_ratio"] == 1.1 and len(_report(film)["flags"]) == flags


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
    assert [n for n in notes if "no prop masks" in n] == ["S01: no prop masks: Blender was not found"]


BUILD = """
import sys, bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scene.collection.objects.link(cam)
cam.location = (0, -10, 0)
cam.rotation_euler = (1.5707963, 0, 0)
scene.camera = cam
for name, x, size in (("Lamp_base", 0.0, 1.0), ("wall", 3.0, 1.0), ("shade_01", -1.4, 0.6)):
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
    from story_shorts import clay_values  # a clay rule ties an object to a prop its name does not say

    rule = {"match": "shade*", "role": "prop", "grey": 0.3, "prop": "cup"}
    (film / clay_values.VALUES).write_text(json.dumps({"rules": [rule]}), encoding="utf-8")
    ruled = check_props.blender_masks(film, "S01", ["lamp", "cup"])
    assert sorted(ruled) == ["cup", "lamp"] and check_props.mask_box(ruled["cup"][0][1])[2] < \
        check_props.mask_box(ruled["lamp"][0][1])[0]
    left, top, right, bottom = check_props.mask_box(got["lamp"][0][1])
    w, h = got["lamp"][0][1].shape[::-1]
    assert abs((left + right) / 2 - w / 2) <= 2 and abs((top + bottom) / 2 - h / 2) <= 2
    assert abs((right - left) - (bottom - top)) <= 2  # the cube alone, not the wall beside it
    assert blend.read_bytes() == before


@pytest.mark.ffmpeg
def test_a_driver_take_is_measured_against_the_driver_it_was_sent(film):
    _prop(film, "cup")
    spec = {"shots": [{"id": "S01", "action": "The cup stands.", "route": "driver"}]}
    (film / "05_prompts").mkdir(parents=True, exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    paths = driver_files.driver_paths(film, "S01")
    _driver_mask(film, "S01", "cup")
    paths.mp4.write_bytes(b"the driver that was sent")
    paths.json.write_text(json.dumps({"fps": 24}), encoding="utf-8")
    sent = driver_files.keep_sent(film, "S01", paths.mp4.read_bytes())
    _take(film, "S01", _scene(PLAN))
    (film / "05_prompts" / "S01.md").write_text(f"| T01 | 360p |  | {driver_files.sent_note(sent)} |\n", encoding="utf-8")
    wider = (PLAN[0] - 40, PLAN[1], PLAN[2] + 40, PLAN[3])
    _driver_mask(film, "S01", "cup", wider)  # rendered again since: twice as wide
    paths.mp4.write_bytes(b"a later render")

    check_props.check_props(film, ["cup"])
    row, = _report(film)["props"]["cup"]["shots"]
    assert row["width_ratio"] == pytest.approx(1.0, abs=0.08)

    shutil.rmtree(paths.dir / "sent")  # the driver it was made from is gone: no plan, not the later one
    check_props.check_props(film, ["cup"])
    row, = _report(film)["props"]["cup"]["shots"]
    assert row["width_ratio"] is None and "does not hold the driver" in row["note"]


@pytest.mark.ffmpeg
def test_a_prop_drawn_away_from_its_place_in_the_plan_is_not_compared(film):
    _prop(film, "lamp")
    _shots(film, S01="The lamp glows.")
    _driver_mask(film, "S01", "lamp")
    _take(film, "S01", _scene())
    check_props.check_props(film, ["lamp"], check_props.parse_boxes(["S01:lamp=70,70,90,85"]))
    report = _report(film)
    (row,) = report["props"]["lamp"]["shots"]
    assert row["width_ratio"] is None and row["height_ratio"] is None and report["flags"] == []
    assert row["note"] == "box given by eye; the plan does not fit this take: not compared"


def test_blender_is_run_through_the_tether_that_ends_it_with_the_command(monkeypatch):
    import subprocess
    import sys

    from story_shorts import tether

    started = []

    class Spy(subprocess.Popen):
        def __init__(self, argv, **kwargs):
            started.append(argv)
            super().__init__(argv, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    assert check_props._quiet([sys.executable, "-c", "pass"]).returncode == 0
    assert tether.__file__ in started[0]


def test_blenders_log_is_shown_only_when_it_fails(capfd):
    import sys

    say = [sys.executable, "-c", "import sys; print('Read blend: a file'); sys.exit(int(sys.argv[1]))"]
    assert check_props._quiet([*say, "0"]).returncode == 0
    assert capfd.readouterr() == ("", "")
    assert check_props._quiet([*say, "1"]).returncode == 1
    assert "Read blend: a file" in capfd.readouterr().err
