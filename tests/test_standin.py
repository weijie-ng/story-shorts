"""check-standin: mask, align and IoU maths (pure numpy), the CLI side with a fake Blender, and a live render."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from story_shorts import blender as bl
from story_shorts import standin
from story_shorts.cli import main
from story_shorts.project import ProjectError


def _rect_png(path, box, size=(200, 300), bg=(220, 220, 220), fg=(30, 30, 30)):
    img = np.full((size[1], size[0], 3), bg, np.uint8)
    x0, y0, x1, y1 = box
    img[y0:y1, x0:x1] = fg
    Image.fromarray(img).save(path)


def test_mask_plain_background():
    img = np.full((50, 40, 3), 200, np.uint8)
    img[10:30, 10:20] = 20
    img[5, 5] = 205  # inside the tolerance: still background
    m = standin.mask_from_image(img)
    assert m.dtype == bool and m.sum() == 200 and m[15, 15] and not m[5, 5] and not m[0, 0]


def test_align_scales_to_height():
    a = np.zeros((100, 100), bool)
    a[10:90, 40:60] = True  # 80 x 20
    b = np.zeros((300, 200), bool)
    b[50:250, 80:130] = True  # 200 x 50
    x, y = standin.align(a, b)
    assert x.shape == y.shape
    assert x.shape[0] == 80
    assert x.any(axis=1).all() and y.any(axis=1).all()  # both span the full height
    assert standin.iou(x, y) == pytest.approx(1.0, abs=0.02)  # both are 1:4 once scaled


def test_iou_identical_is_1():
    m = np.zeros((20, 20), bool)
    m[5:15, 5:15] = True
    assert standin.iou(m, m) == 1.0


def test_iou_half_overlap():
    a = np.zeros((10, 30), bool)
    b = np.zeros((10, 30), bool)
    a[:, 0:20] = True
    b[:, 10:30] = True
    assert standin.iou(a, b) == pytest.approx(1 / 3)


def test_split_figures():
    m = np.zeros((40, 400), bool)
    for x in (10, 110, 210, 310):
        m[5:35, x:x + 40] = True
    assert len(standin.split_figures(m)) == 4


def test_fill_holes_fills_enclosed_gaps_only():
    m = np.zeros((30, 30), bool)
    m[5:25, 5:25] = True
    m[10:15, 10:15] = False  # enclosed: a light patch inside the figure
    m[18:25, 20:23] = False  # open to the outside: a notch, kept
    f = standin.fill_holes(m)
    assert f[12, 12] and not f[20, 21] and f.sum() == m.sum() + 25


def test_light_figure_with_holes_reads_solid(tmp_path):
    """White wool on a light-grey sheet leaves pixels inside the figure that match the background; the silhouette
    is the outline, so they count as figure (a full model on such a sheet lost 0.05 IoU to them)."""
    img = np.full((120, 80, 3), 220, np.uint8)
    img[10:110, 20:60] = 30
    img[30:40, 30:50] = 222  # inside the figure, within the background tolerance
    Image.fromarray(img).save(tmp_path / "fullbody.png")
    views, _ = standin.sheet_views(tmp_path)
    assert views["front"].sum() == 100 * 40


# ---------------------------------------------------------------- the command with a fake Blender

def _setup(film, *, render_w=40, sheet_w=50, side=False, user_model=False, standin_blend=True, iou=None):
    cfg = film / "story-shorts.toml"
    text = cfg.read_text(encoding="utf-8").replace('path = ""', f'path = {json.dumps(str(film / "blender-fake.exe"))}')
    (film / "blender-fake.exe").write_bytes(b"")  # find_blender wants the configured file to exist; the runner is faked
    if iou is not None:
        text = text.replace("standin_iou = 0.85", f"standin_iou = {iou}")
    cfg.write_text(text, encoding="utf-8")
    folder = film / "02_references" / "characters" / "lead"
    folder.mkdir(parents=True, exist_ok=True)
    _rect_png(folder / "fullbody.png", (75, 20, 75 + sheet_w, 280))  # 260 tall
    if side:
        sheet = np.full((200, 800, 3), 220, np.uint8)
        for x in (20, 220, 420, 620):
            sheet[20:180, x:x + 60] = 30
        Image.fromarray(sheet).save(folder / "character-sheet.png")
    (folder / "character.md").write_text(
        "# Character: Lead\n\n## Proportions\n- **Head to body:** 0.4 (240 / 600 px)\n- **Ear to head:** <ratio>\n\n"
        "## Moving\n- x\n", encoding="utf-8")
    if standin_blend:
        d = film / "03_blender" / "standins"
        d.mkdir(parents=True, exist_ok=True)
        (d / "lead.blend").write_bytes(b"BLENDER placeholder")
    if user_model:
        d = folder / "3d"
        d.mkdir()
        (d / "mine.blend").write_bytes(b"BLENDER placeholder")

    seen = []

    def runner(argv, **kw):
        seen.append(argv)
        tail = argv[argv.index("--") + 1:]
        out = Path(tail[tail.index("--out") + 1])
        _rect_png(out / "front.png", (80, 20, 80 + render_w, 280), bg=(255, 255, 255), fg=(0, 0, 0))
        _rect_png(out / "side.png", (80, 20, 80 + 97, 280), bg=(255, 255, 255), fg=(0, 0, 0))
        return subprocess.CompletedProcess(argv, 0)

    return runner, seen


def test_threshold_from_config(film):
    runner, seen = _setup(film, render_w=40, sheet_w=50)  # a 40-wide figure in a 50-wide one: IoU 0.80
    md = standin.check_standin(film, "lead", runner=runner)
    data = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    assert md == film / "qc" / "standins" / "lead.md" and md.is_file()
    assert data["name"] == "lead" and data["threshold"] == 0.85
    assert data["views"]["front"]["iou"] == pytest.approx(0.80, abs=0.02)
    assert data["views"]["front"]["pass"] is False
    assert "side" not in data["views"]  # no turnaround: not checked
    assert any("Head to body" in p for p in data["proportions"]) and len(data["proportions"]) == 1
    tail = seen[0][seen[0].index("--") + 1:]
    assert Path(tail[tail.index("--out") + 1]).is_absolute()
    # the same render passes under a lower threshold
    runner, _ = _setup(film, render_w=40, sheet_w=50, iou=0.75)
    md = standin.check_standin(film, "lead", runner=runner)
    assert json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))["views"]["front"]["pass"] is True


def test_check_keeps_other_files_in_its_folder_and_replaces_its_own(film):
    runner, _ = _setup(film, render_w=50, sheet_w=50)
    out = film / "qc" / "standins" / "lead"
    out.mkdir(parents=True)
    keep = [out / "lead_front.png", out / "lead_ear_L.png", out / "notes.txt"]
    for f in keep:
        f.write_bytes(b"mine")
    for stale in ("side.png", "side_overlay.png"):
        (out / stale).write_bytes(b"stale")  # from an earlier run that had a turnaround
    standin.check_standin(film, "lead", runner=runner)
    assert all(f.read_bytes() == b"mine" for f in keep)
    assert not (out / "side.png").exists() or (out / "side.png").read_bytes() != b"stale"
    assert not (out / "side_overlay.png").exists()  # no turnaround this time: the old overlay is not left to mislead
    assert (out / "front_overlay.png").is_file()


def test_side_from_turnaround(film):
    runner, _ = _setup(film, render_w=50, sheet_w=50, side=True)
    md = standin.check_standin(film, "lead", runner=runner)
    data = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    assert set(data["views"]) == {"front", "side"}
    assert data["views"]["side"]["iou"] == pytest.approx(1.0, abs=0.02)  # 60 x 160 figure vs a 97 x 260 render


def test_render_holes_are_filled_on_the_command_path(film):
    runner, _ = _setup(film, render_w=50, sheet_w=50)

    def holed(argv, **kw):
        result = runner(argv, **kw)
        tail = argv[argv.index("--") + 1:]
        png = Path(tail[tail.index("--out") + 1]) / "front.png"
        a = np.asarray(Image.open(png)).copy()
        a[100:200, 90:120] = 255  # an enclosed white patch in the black figure: IoU 0.77 if it counted
        Image.fromarray(a).save(png)
        return result

    md = standin.check_standin(film, "lead", runner=holed)
    data = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    assert data["views"]["front"]["iou"] == pytest.approx(1.0, abs=0.02)


def test_user_model_preferred(film):
    runner, seen = _setup(film, user_model=True)
    standin.check_standin(film, "lead", runner=runner)
    assert Path(seen[0][2]).name == "mine.blend"
    runner, seen = _setup(film)
    shutil.rmtree(film / "02_references" / "characters" / "lead" / "3d")
    standin.check_standin(film, "lead", runner=runner)
    assert Path(seen[0][2]).name == "lead.blend"


def test_missing_standin(film):
    runner, _ = _setup(film, standin_blend=False)
    with pytest.raises(ProjectError, match="no stand-in"):
        standin.check_standin(film, "lead", runner=runner)


def test_cli_exit_code(film, monkeypatch):
    runner, _ = _setup(film, render_w=40, sheet_w=50)
    monkeypatch.chdir(film)
    real = bl.run_blender
    monkeypatch.setattr(bl, "run_blender", lambda *a, **k: real(*a, runner=runner))
    assert main(["check-standin", "lead"]) == 1


def test_proportions_keep_the_state_label(tmp_path):
    folder = tmp_path / "lead"
    folder.mkdir()
    (folder / "character.md").write_text(
        "## Proportions\n- **Head to body:** 0.40\n\n**Coat off, from `pose-sheet-coat-off.png`:**\n"
        "- **Head to body:** 0.36\n- **Legs:** <ratio>\n\n## Moving\n- no\n", encoding="utf-8")
    assert standin.proportions(folder) == ["Head to body: 0.40",
                                           "Coat off, from `pose-sheet-coat-off.png`: Head to body: 0.36"]


def _have_blender():
    try:
        bl.find_blender(None)
        return True
    except ProjectError:
        return False


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_render_standin_live(tmp_path):
    blend = tmp_path / "s.py"
    blend.write_text(
        "import bpy\nfor o in list(bpy.data.objects):\n bpy.data.objects.remove(o)\nbpy.ops.mesh.primitive_cube_add(size=1)\no=bpy.context.object\no.scale=(0.4,0.2,1.0)\n"
        f"bpy.ops.wm.save_as_mainfile(filepath={json.dumps(str(tmp_path / 'm.blend'))})\n", encoding="utf-8")
    assert bl.run_blender(None, blend) == 0
    out = tmp_path / "out"
    assert bl.run_blender(None, standin.SCRIPT, tmp_path / "m.blend", ["--out", out, "--size", 200]) == 0
    front = standin.mask_from_image(np.asarray(Image.open(out / "front.png").convert("RGB")))
    side = standin.mask_from_image(np.asarray(Image.open(out / "side.png").convert("RGB")))
    fh, fw = np.ptp(np.where(front)[0]) + 1, np.ptp(np.where(front)[1]) + 1
    sh, sw = np.ptp(np.where(side)[0]) + 1, np.ptp(np.where(side)[1]) + 1
    assert fw / fh == pytest.approx(0.4, abs=0.03)  # front shows the x width
    assert sw / sh == pytest.approx(0.2, abs=0.03)  # side shows the y depth
