"""Did a driver take keep the camera and the prop sizes? Synthetic textured clips with masks: no GPU, no network."""
import json

import cv2
import numpy as np
import pytest

from helpers import _clay_shot, _shots
from story_shorts import driver_files, edit_compare, framing
from story_shorts.check_clip import check_clip
from story_shorts.prompts import build_prompts
from story_shorts.shotfile import append_take

W, H, FPS, FRAMES = 360, 640, 24, 72  # 3 s: six samples
PROP = (130, 370, 90, 110)  # x, y, width, height of the locked prop
pytestmark = pytest.mark.ffmpeg


def _shapes(seed, w, h, n):
    """A textured picture: rectangles and discs of many greys."""
    rng = np.random.default_rng(seed)
    image = np.full((h, w, 3), 90, np.uint8)
    for i in range(n):
        x, y, size = int(rng.integers(0, w)), int(rng.integers(0, h)), int(rng.integers(8, max(9, min(w, h) // 4)))
        colour = tuple(int(rng.integers(0, 256)) for _ in range(3))
        if i % 2:
            cv2.circle(image, (x, y), size // 2, colour, -1)
        else:
            cv2.rectangle(image, (x, y), (x + size, y + size), colour, -1)
    return image


BACKGROUND = _shapes(1, W, H, 260)
PROP_PICTURE = _shapes(7, PROP[2], PROP[3], 40)


def frame(prop_scale=1.0, zoom=1.0, pan=0, background=None):
    """One frame: the room with the prop on it, the prop `prop_scale` times its size about its centre, then the whole
    picture zoomed about the frame's centre and moved `pan` pixels right."""
    image = (BACKGROUND if background is None else background).copy()
    x, y, w, h = PROP
    pw, ph = round(w * prop_scale), round(h * prop_scale)
    px, py = x + (w - pw) // 2, y + (h - ph) // 2
    prop = cv2.resize(PROP_PICTURE, (pw, ph))
    cv2.rectangle(prop, (0, 0), (pw - 1, ph - 1), (255, 255, 255), 3)
    image[py:py + ph, px:px + pw] = prop
    if zoom != 1.0 or pan:
        matrix = cv2.getRotationMatrix2D((W / 2, H / 2), 0, zoom)
        matrix[0, 2] += pan
        image = cv2.warpAffine(image, matrix, (W, H), borderMode=cv2.BORDER_REFLECT)
    return image


def edited(image):
    """What an edit does to colour and light, with the layout kept."""
    return cv2.convertScaleAbs(image[:, :, ::-1], alpha=0.8, beta=30)


def write(path, frames):
    path.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    for f in frames:
        out.write(f)
    out.release()
    return path


@pytest.fixture(scope="module")
def driver(tmp_path_factory):
    """(the driver clip, its masks folder) with one locked prop."""
    d = tmp_path_factory.mktemp("driver")
    clip = write(d / "driver.mp4", [frame()] * FRAMES)
    x, y, w, h = PROP
    mask = np.zeros((H, W), np.uint8)
    mask[y:y + h, x:x + w] = 255
    (d / "masks" / "box").mkdir(parents=True)
    png = cv2.imencode(".png", mask)[1]
    for n in range(1, FRAMES + 1):
        png.tofile(str(d / "masks" / "box" / f"f_{n:04d}.png"))
    return clip, d / "masks"


def compare(driver, tmp_path, frames):
    clip, masks = driver
    take = write(tmp_path / "take.mp4", frames)
    return framing.compare(clip, take, masks, [], ["box"])


def test_a_take_that_keeps_the_layout_is_not_flagged(driver, tmp_path):
    flags, metrics, notes = compare(driver, tmp_path, [edited(frame())] * (FRAMES - 3))  # a take runs a little short
    assert flags == [], notes
    assert metrics["camera"]["verdict"] == "held" and metrics["props"]["box"]["verdict"] == "held"
    assert metrics["camera"]["judged"] == 6


@pytest.mark.parametrize("scale", [1.3, 1.6])
def test_a_prop_enlarged_past_the_limit_is_flagged_high(driver, tmp_path, scale):
    flags, metrics, notes = compare(driver, tmp_path, [edited(frame(prop_scale=scale))] * FRAMES)
    (flag,) = [f for f in flags if f.category == "scale"]
    assert flag.severity == "high" and "prop box" in flag.text and "one retake" in flag.text, notes
    assert metrics["props"]["box"]["scale"] == pytest.approx(scale, rel=0.08)
    assert metrics["camera"]["verdict"] == "held", "a bigger prop is not a camera move"


def test_one_odd_sample_is_not_a_flag(driver, tmp_path):
    frames = [edited(frame())] * FRAMES
    frames[36] = edited(frame(prop_scale=1.5, zoom=1.15))  # the sample at 1.5 s only
    flags, _, notes = compare(driver, tmp_path, frames)
    assert flags == [], notes


def test_a_camera_that_moves_in_is_flagged_and_high_only_when_it_stays(driver, tmp_path):
    flags, metrics, _ = compare(driver, tmp_path, [edited(frame(zoom=1.1))] * FRAMES)
    camera = next(f for f in flags if f.category == "layout")
    assert camera.severity == "high" and "closer" in camera.text and camera.at == 0
    assert metrics["camera"]["scale"] == pytest.approx(1.1, abs=0.02) and metrics["camera"]["shift"] < 0.02
    late = [edited(frame())] * 48 + [edited(frame(zoom=1.1))] * 24
    flags, _, _ = compare(driver, tmp_path, late)
    camera = next(f for f in flags if f.category == "layout")
    assert camera.severity == "medium" and camera.at == 2.0


@pytest.mark.parametrize("zoom, pan", [(1.35, 0), (1.6, 0), (0.75, 0), (1.0, W // 4)],
                         ids=["much closer", "far closer", "much further", "far aside"])
def test_a_camera_that_moved_far_is_flagged_not_unjudged(driver, tmp_path, zoom, pan):
    flags, metrics, notes = compare(driver, tmp_path, [edited(frame(zoom=zoom, pan=pan))] * FRAMES)
    assert metrics["camera"]["verdict"] == "off", notes
    assert any(f.category == "layout" and f.severity == "high" and "camera" in f.text for f in flags)
    assert metrics["camera"]["scale"] == pytest.approx(zoom, abs=0.02)
    assert metrics["camera"]["shift"] == pytest.approx(pan / W, abs=0.02)


def test_what_cannot_be_registered_is_said_and_not_judged(driver, tmp_path):
    flat = np.full((H, W, 3), 120, np.uint8)
    flags, metrics, notes = compare(driver, tmp_path, [flat] * FRAMES)
    assert flags == []
    assert metrics["camera"]["verdict"] == "cannot judge" and metrics["props"]["box"]["verdict"] == "cannot judge"
    assert any("camera cannot be judged" in n for n in notes) and any("prop box cannot be judged" in n for n in notes)


def _driver_film(film, driver):
    """A film whose driver shot S01 has a render with the locked prop; (its paths, the render's digest)."""
    _shots(film, [_clay_shot("S01", route="driver", route_reason="a face close up")], variables={"PLACE": "glade"})
    build_prompts(film)
    clip, masks = driver
    p = driver_files.driver_paths(film, "S01")
    p.dir.mkdir(parents=True, exist_ok=True)
    p.mp4.write_bytes(clip.read_bytes())
    for png in (masks / "box").iterdir():
        (p.masks / "box").mkdir(parents=True, exist_ok=True)
        (p.masks / "box" / png.name).write_bytes(png.read_bytes())
    driver_files.record_render(film, "S01", {"duration_s": 3.0, "size": [W, H], "movers": [], "locked_props": ["box"]})
    return p, driver_files.keep_sent(film, "S01", p.mp4.read_bytes())


def _checked(film, take="T01"):
    (md,) = check_clip(film, "S01", take=take, local_only=True)
    return json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))


def _take(film, take, notes, scale=1.5):
    write(film / "06_generations" / f"S01_{take}_480p.mp4", [edited(frame(prop_scale=scale))] * FRAMES)
    append_take(film, "S01", take, "480p", notes)


def test_check_clip_runs_it_on_a_driver_shot(film, driver, capsys):
    _, sha = _driver_film(film, driver)
    _take(film, "T01", f"api, driver edit, {driver_files.sent_note(sha)}")
    assert _checked(film)["local"]["framing"]["props"]["box"]["verdict"] == "larger"
    assert "[high] scale: prop box" in capsys.readouterr().out


def test_a_take_is_compared_with_the_driver_it_was_sent_after_a_new_render(film, driver):
    """The new render has the prop as large as the take drew it: against it the take would read as right."""
    p, sha = _driver_film(film, driver)
    _take(film, "T01", f"api, driver edit, {driver_files.sent_note(sha)}")
    _take(film, "T02", "added from fixed.mp4")  # a fix of T01: judged against what T01 was sent
    edit_compare.record(film, "S01", "T02", film / "06_generations" / "S01_T02_480p.mp4",
                        film / "06_generations" / "S01_T01_480p.mp4", "T01", "fix the hand")
    write(p.mp4, [frame(prop_scale=1.5)] * 48)
    driver_files.record_render(film, "S01", {"duration_s": 2.0, "size": [W, H], "movers": [], "locked_props": []})
    for take in ("T01", "T02"):
        report = _checked(film, take)
        assert report["local"]["framing"]["props"]["box"]["verdict"] == "larger", take
        assert not [f for f in report["flags"] if f["category"] == "length"], take  # 3 s, as the driver sent


def test_a_take_with_no_record_of_its_driver_cannot_be_judged(film, driver):
    _driver_film(film, driver)
    _take(film, "T01", "recovered from gen-9, driver edit")
    report = _checked(film)
    assert "framing" not in report["local"]
    assert any("cannot be judged" in n and "driver" in n for n in report["notes"])
    _take(film, "T02", f"api, driver edit, {driver_files.sent_note('0' * 12)}")  # its kept copy is gone
    assert any("cannot be judged" in n for n in _checked(film, "T02")["notes"])


def test_a_driver_that_cannot_be_read_does_not_stop_the_check(film):
    flags, metrics, notes = [], {}, []
    framing.check_take(film, None, film / "nothing.mp4", flags, metrics, notes)
    assert (flags, metrics) == ([], {}) and "framing not checked" in notes[0]
    p = driver_files.driver_paths(film, "S01")
    p.dir.mkdir(parents=True, exist_ok=True)
    p.mp4.write_bytes(b"not a video")
    driver_files.record_render(film, "S01", {"duration_s": 3.0})
    framing.check_take(film, p, p.mp4, flags, metrics, notes)
    assert flags == [] and "no frames could be read" in notes[1]
