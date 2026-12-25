import hashlib
import json
import subprocess

import numpy as np
import pytest
from PIL import Image

from story_shorts import edit_compare, media, outcomes, paid_results, patch_take, shotfile, spend, take_cmd
from story_shorts.cli import main

pytestmark = pytest.mark.ffmpeg

W, H, N = 320, 180, 36
BOX = "120,60,180,110"
FAULT = (slice(72, 98), slice(135, 165))  # a red square inside the box


def _background(seed=3):
    import cv2

    noise = np.random.default_rng(seed).integers(40, 215, (H, W, 3)).astype(np.float32)
    return np.clip(cv2.GaussianBlur(noise, (0, 0), 2.0) * 1.6 - 76, 20, 235).astype(np.uint8)


def _frames(fault_from=0, mover=True, drift=0.10, pan=0, push=0.0):
    """A still set with a fault, a light that brightens by `drift` over the take and a bar passing through the box.
    `push` zooms in by that fraction over the take."""
    import cv2

    bg = _background()
    for i in range(N):
        frame = bg.copy()
        if i >= fault_from:
            frame[FAULT] = (30, 30, 220)
        frame = np.clip(frame.astype(np.float32) * (1 + drift * i / (N - 1)), 0, 255).astype(np.uint8)
        if mover and 12 <= i < 24:
            x = 100 + (i - 12) * 8
            frame[20:160, x:x + 14] = (240, 240, 240)
        if pan:
            frame = np.roll(frame, i * pan, axis=1)
        if push:
            zoom = cv2.getRotationMatrix2D((W / 2, H / 2), 0, 1 + push * i / (N - 1))
            frame = cv2.warpAffine(frame, zoom, (W, H), borderMode=cv2.BORDER_REFLECT)
        yield frame


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path):
    return [f.copy() for f in media.read_frames(path)]


@pytest.fixture
def take(film, monkeypatch):
    """`make(**frames)` writes S01's take T01 with sound and returns its path; clean.png is the set without fault."""
    monkeypatch.chdir(film)
    (film / "05_prompts" / "S01.md").write_text(
        "# S01 · 2s · Clay→Video\n\n## Prompt\n\n```\nx\n```\n\n## Takes\n\n"
        "| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | US$0.100, trim 1.4s, trim to 1.5s |\n",
        encoding="utf-8")
    Image.fromarray(_background()[..., ::-1]).save(film / "clean.png")

    def make(**kwargs):
        clip = film / "06_generations" / "S01_T01_360p.mp4"
        video = film / "silent.mp4"
        media.write_frames(_frames(**kwargs), video, (W, H), 24, options=["-crf", "12"])
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=1.5", "-c:v", "copy", "-c:a", "aac", str(clip)], check=True)
        video.unlink()
        return clip

    return make


def _patch(*args, plate="clean.png"):
    return main(["patch", "06_generations/S01_T01_360p.mp4", "--box", BOX, "--plate", plate, *args])


def _out(film):
    return film / "06_generations" / "S01_T02_360p.mp4"


def _audio(path):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-c", "copy", "-f", "md5", "-"],
                          capture_output=True, text=True, check=True).stdout


def _region_error(frame, i, drift=0.10):
    """How far the middle of the patched area is from the clean set in this frame's light."""
    clean = _background().astype(np.float32) * (1 + drift * i / (N - 1))
    return np.abs(frame[FAULT].astype(np.float32) - np.clip(clean, 0, 255)[FAULT]).mean()


def test_the_fault_goes_the_passer_stays_and_the_rest_is_untouched(take, film, capsys):
    clip = take()
    before = _sha(clip)
    assert _patch() == 0
    out = capsys.readouterr().out
    assert _sha(clip) == before and _out(film).is_file()
    source, patched = _read(clip), _read(_out(film))
    assert len(patched) == N
    for i in (0, 6, N - 1):  # the plate takes on each frame's light
        assert _region_error(source[i], i) > 40 and _region_error(patched[i], i) < 5
    i = 18  # the bar stands at x 148..162, across the fault
    assert np.abs(patched[i][75:95, 150:160].astype(int) - source[i][75:95, 150:160]).mean() < 6
    outside = np.ones((H, W), bool)
    outside[60:110, 120:180] = False
    assert abs(media.mean_luma(_out(film), mask=outside) - media.mean_luma(clip, mask=outside)) <= 0.3
    luma = lambda frames: np.stack(frames) @ np.array([0.114, 0.587, 0.299])  # of bgr
    assert np.percentile(np.abs(luma(patched) - luma(source))[:, outside], 99.9) <= 4
    assert _audio(_out(film)) == _audio(clip)
    assert media.colour_tags(_out(film)) == media.colour_tags(clip)
    assert "outside the mask: mean luma shift" in out and "warning" not in out
    assert (film / "qc" / "patch" / "S01_T02_360p.png").is_file()
    report = json.loads((film / "qc" / "patch" / "S01_T02_360p.json").read_text(encoding="utf-8"))
    assert abs(report["outside_luma_shift"]) <= 0.3 and report["outside_p999"] <= 4 and report["camera_shift_px"] < 1
    row = shotfile.takes(film, "S01")[-1]
    assert (row.take, row.kept, row.trim) == ("T02", False, 1.4) and "patch of T01" in row.notes
    assert shotfile.recorded_seconds(row.notes) == 1.5
    assert sorted(p.name for p in (film / "06_generations").glob("*") if p.name.startswith(("patch-", "S01"))) == [
        "S01_T01_360p.mp4", "S01_T02_360p.mp4"]


def _planes(path, pix_fmt):
    """The take's frames as it stores them: [(y, u, v), ...]."""
    w, h = media.clip_size(path)
    cw, ch = (w, h) if "444" in pix_fmt else (w // 2, h // 2 if "420" in pix_fmt else h)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt",
                          pix_fmt, "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, w * h + 2 * cw * ch)
    return [(f[:w * h].reshape(h, w).astype(int), f[w * h:w * h + cw * ch].reshape(ch, cw).astype(int),
             f[w * h + cw * ch:].reshape(ch, cw).astype(int)) for f in frames]


def _restore_range(clip, pix_fmt="yuv420p", vf="lutyuv=y=val*0.08", tags=()):
    """Write the take again with `vf`, as `pix_fmt`."""
    made = clip.with_name("made.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-vf", vf, "-c:v", "libx264", "-crf", "12",
                    "-pix_fmt", pix_fmt, *tags, "-c:a", "copy", str(made)], check=True)
    made.replace(clip)


@pytest.mark.parametrize("plate", ["clean.png", "frame:4"])
@pytest.mark.parametrize("pix_fmt, vf", [("yuv420p", "lutyuv=y=val*0.12"), ("yuv420p", "lutyuv=y=255-val*0.05"),
                                         ("yuvj420p", "scale=out_range=pc"), ("yuv444p", "lutyuv=y=val*0.12")])
def test_a_take_with_levels_outside_video_range_is_patched(take, film, pix_fmt, vf, plate):
    clip = take(mover=False, drift=0, fault_from=12 if plate == "frame:4" else 0)
    _restore_range(clip, pix_fmt, vf)
    assert _patch("--from", "0.5", plate=plate) == 0
    source, patched = _planes(clip, pix_fmt), _planes(_out(film), pix_fmt)
    assert len(patched) == N
    mask = np.zeros((H, W), bool)
    mask[60:110, 120:180] = True
    for i in (2, 20, N - 1):
        for plane, (a, b) in enumerate(zip(source[i], patched[i])):
            sub = (H // a.shape[0], W // a.shape[1])
            outside = ~mask[::sub[0], ::sub[1]]
            diff = np.abs(a - b)[outside]
            assert abs(diff.mean()) < 1.5 and np.percentile(diff, 99.9) <= 6, (i, plane)
    if plate == "frame:4":  # the take's own values go back, also those RGB cannot hold
        assert np.abs(patched[20][0][FAULT] - source[4][0][FAULT]).mean() < 4
    elif pix_fmt == "yuvj420p":  # a still plate is read at the take's range
        assert _region_error(_read(_out(film))[20], 20, drift=0) < 5
    assert media.colour_tags(_out(film)) == media.colour_tags(clip)
    assert media.clip_fps(_out(film)) == media.clip_fps(clip) and _audio(_out(film)) == _audio(clip)


def test_a_still_plate_goes_in_with_the_takes_matrix(take, film):
    clip = take(mover=False, drift=0)
    _restore_range(clip, vf="scale=out_color_matrix=smpte170m", tags=("-colorspace", "smpte170m"))
    assert media.colour_tags(clip)["matrix"] == "smpte170m"
    assert _patch() == 0
    assert _region_error(_read(_out(film))[10], 10, drift=0) < 5
    assert media.colour_tags(_out(film)) == media.colour_tags(clip)


def test_a_10_bit_take_is_patched_into_8_bit(take, film):
    _restore_range(take(mover=False), "yuv420p10le", "null")
    assert _patch() == 0
    assert media.clip_frames(_out(film)) == N and _region_error(_read(_out(film))[10], 10) < 5


def test_an_ntsc_rate_is_kept_exactly(take, film):
    clip = take(mover=False)
    _restore_range(clip, vf="setpts=N/(24000/1001)/TB,fps=24000/1001")
    assert _patch() == 0
    rate = lambda p: media._probe(["-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate", "-of",
                                   "csv=p=0", str(p)])
    assert rate(_out(film)) == rate(clip) and media.clip_frames(_out(film)) == media.clip_frames(clip)


def test_a_patch_that_moves_the_light_outside_the_mask_adds_no_take(take, film, monkeypatch, capsys):
    take()
    monkeypatch.setattr(patch_take, "_outside", lambda *args: (0.9, 3))
    assert _patch() == 2
    assert "no take was added" in capsys.readouterr().err and not _out(film).exists()


def test_a_chroma_sample_shared_with_a_pixel_outside_the_mask_is_the_takes_own():
    mask = np.zeros((8, 8), bool)
    mask[1:6, 1:6] = True  # odd edges: the samples along them are shared with pixels outside
    planes = [np.full((8, 8), 50, np.uint8), np.full((4, 4), 60, np.uint8), np.full((4, 4), 70, np.uint8)]
    plate = [np.full_like(p, 200) for p in planes]
    change = [np.zeros((8, 8))] * 3
    whole = patch_take._shared(mask.astype(np.float32), (2, 2)) == 1
    y, u, v = patch_take._lay(planes, plate, change, mask.astype(np.float32), whole, np.s_[0:8, 0:8], (2, 2))
    assert np.array_equal(y, np.where(mask, 200, 50))
    changed = np.zeros((4, 4), bool)
    changed[1:3, 1:3] = True
    assert np.array_equal(u, np.where(changed, 200, 60)) and np.array_equal(v, np.where(changed, 200, 70))


def test_from_and_to_patch_only_that_part(take, film):
    clip = take(mover=False)
    assert _patch("--from", "0.5", "--to", "1.0") == 0
    source, patched = _read(clip), _read(_out(film))
    for i in (0, 11, 24, N - 1):
        assert np.abs(patched[i][FAULT].astype(int) - source[i][FAULT]).mean() < 4
    assert _region_error(patched[18], 18) < 5


def test_a_frame_of_the_take_can_be_the_plate(take, film):
    take(fault_from=12, mover=False)
    assert _patch("--from", "0.5", plate="frame:4") == 0
    patched = _read(_out(film))
    assert _region_error(patched[20], 20) < 5 and _region_error(patched[N - 1], N - 1) < 5


def test_a_fault_there_for_only_part_of_the_take_is_said_to_be_held_back(take, film, capsys):
    """Most of the take is clean, so the fault reads as something passing: the run says so and names the way out."""
    take(fault_from=24, mover=False, drift=0)
    assert _patch() == 0
    out = capsys.readouterr().out
    assert "was replaced" in out and "--from/--to" in out
    assert _region_error(_read(_out(film))[30], 30, drift=0) > 40
    assert _patch("--from", "1.0") == 0
    assert _region_error(_read(film / "06_generations" / "S01_T03_360p.mp4")[30], 30, drift=0) < 5


def test_solid_replaces_what_moved_inside_the_mask(take, film, capsys):
    take(drift=0)
    assert _patch() == 0
    assert "--solid replaces it all" in capsys.readouterr().out  # the bar held part of the area back
    assert _patch("--solid") == 0
    patched = _read(film / "06_generations" / "S01_T03_360p.mp4")
    assert _region_error(patched[18], 18, drift=0) < 5  # the bar is gone from the mask


@pytest.mark.parametrize("move, how", [({"pan": 2}, "can no longer be followed"), ({"push": 0.05}, "shifts ")])
def test_a_moving_camera_is_refused(take, film, capsys, move, how):
    take(mover=False, **move)
    assert _patch() == 2
    err = capsys.readouterr().err
    assert "the camera moves" in err and how in err
    assert not _out(film).exists() and len(shotfile.takes(film, "S01")) == 1
    assert _patch("--allow-camera-move") == 0
    assert f"warning: the background {how}" in capsys.readouterr().out and _out(film).is_file()


@pytest.mark.parametrize("softness", [4, 12])
def test_grain_on_a_still_set_does_not_read_as_a_moving_camera(softness):
    """A 720p set of soft shading with film grain, the camera still."""
    import cv2

    rng = np.random.default_rng(3)
    noise = cv2.GaussianBlur(rng.integers(40, 215, (720, 1280, 3)).astype(np.float32), (0, 0), softness)
    base = 125 + (noise - noise.mean()) / noise.std() * 25
    frames = [np.clip(base + rng.normal(0, 4, (720, 1280, 1)), 0, 255).astype(np.uint8) for _ in range(4)]
    mask = np.zeros((720, 1280), bool)
    mask[270:450, 500:780] = True
    camera = patch_take._Camera(frames[0], mask)
    assert max(camera.shift(f) for f in frames[1:]) < 0.6
    moved = np.roll(frames[1], 2, axis=1)
    assert 1.7 < camera.shift(moved) < 2.3


def test_a_mask_across_the_middle_of_the_frame_still_leaves_a_camera_to_judge(take, film):
    take(mover=False)
    assert main(["patch", "S01_T01_360p.mp4", "--box", "50,30,270,150", "--plate", "clean.png"]) == 0
    assert _region_error(_read(_out(film))[10], 10) < 8


def test_a_take_without_sound_is_patched_without_sound(take, film):
    clip = take(mover=False)
    silent = film / "silent.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-an", "-c:v", "copy", str(silent)], check=True)
    silent.replace(clip)
    assert _patch() == 0
    assert media.has_audio(_out(film)) is False and len(_read(_out(film))) == N


def test_a_plates_file_name_is_not_read_as_a_cut_point(take, film):
    take(mover=False)
    md = film / "05_prompts" / "S01.md"
    md.write_text(md.read_text(encoding="utf-8").replace(", trim 1.4s, trim to 1.5s", ""), encoding="utf-8")
    Image.open(film / "clean.png").save(film / "retrim 2s head 1s.png")
    assert _patch(plate="retrim 2s head 1s.png") == 0
    row = shotfile.takes(film, "S01")[-1]
    assert (row.trim, row.head, shotfile.recorded_seconds(row.notes)) == (None, None, None)


def test_a_still_plate_that_sits_off_the_takes_background_is_said(take, film, capsys):
    take(mover=False)
    Image.fromarray(np.roll(_background(), 3, axis=1)[..., ::-1]).save(film / "off.png")
    assert _patch(plate="off.png") == 0
    assert "the plate sits 3.0 px off" in capsys.readouterr().out


def test_something_passing_does_not_read_as_a_moving_camera(take, film):
    take(mover=True)
    assert _patch() == 0


def test_a_mask_png_and_a_plate_of_the_same_shape_but_another_size(take, film):
    take(mover=False)
    mask = np.zeros((H, W), np.uint8)
    mask[60:110, 120:180] = 255
    Image.fromarray(mask).save(film / "mask.png")
    Image.open(film / "clean.png").resize((W * 2, H * 2), Image.LANCZOS).save(film / "big.png")
    assert main(["patch", "S01_T01_360p.mp4", "--mask", "mask.png", "--plate", "big.png"]) == 0
    assert _region_error(_read(_out(film))[10], 10) < 8


def test_from_a_subfolder_the_mask_and_the_plate_are_found_in_the_film_folder(take, film, monkeypatch):
    take(mover=False)
    mask = np.zeros((H, W), np.uint8)
    mask[60:110, 120:180] = 255
    Image.fromarray(mask).save(film / "mask.png")
    monkeypatch.chdir(film / "05_prompts")
    assert main(["patch", "S01_T01_360p.mp4", "--mask", "mask.png", "--plate", "clean.png"]) == 0


@pytest.mark.parametrize("args, plate, message", [
    ([], "frame:99", "frames 0 to 35"),
    ([], "nothing.png", "frame:N"),
    (["--from", "3"], "clean.png", "1.50 s long"),
    (["--box", "0,0,320,180"], "clean.png", "whole frame"),
])
def test_bad_arguments_are_refused(take, film, args, plate, message, capsys):
    take()
    assert _patch(*args, plate=plate) == 2
    assert message in capsys.readouterr().err
    assert not _out(film).exists()


def test_only_a_take_can_be_patched(take, film, capsys):
    take()
    assert main(["patch", "clean.png", "--box", BOX, "--plate", "clean.png"]) == 2
    assert "is not a take" in capsys.readouterr().err


def test_a_patched_take_is_recorded_as_a_free_take_of_its_source(take, film, monkeypatch, capsys):
    clip = take()
    spend.record(film, "shot", "S01_T01_360p", 0.5, "made")
    spend.record(film, "shot", "S01_T02_360p", 0.2, "billed, no video; no interaction id", extra={"no_video": True})
    held, real = [], shotfile.append_take

    def append_take(root, sid, tid, res, notes):
        held.append((tid, (film / ".story-shorts" / "held_takes" / f"{sid}_{tid}").is_file()))
        real(root, sid, tid, res, notes)

    monkeypatch.setattr(shotfile, "append_take", append_take)
    assert _patch() == 0
    out = capsys.readouterr().out
    assert held == [("T03", True)]  # past the id the call with no video holds, and held until the row is written
    assert not list((film / ".story-shorts" / "held_takes").glob("*"))
    patched = film / "06_generations" / "S01_T03_360p.mp4"
    made = edit_compare.load(film, "S01", "T03", patched)
    assert (made.take, made.source.resolve()) == ("T01", clip.resolve()) and "change nothing else" in made.asked
    assert len(spend.entries(film)) == 2  # free
    assert [v.item for v in paid_results.ledger(film).videos if v.path] == ["S01_T01_360p"]
    assert "story-shorts take keep S01 T03" in out and "check-clip S01 --take T03 (it compares it with T01)" in out
    take_cmd.keep_take(film, "S01", "T03")
    assert [t.take for t in shotfile.takes(film, "S01") if t.kept] == ["T03"]
    assert outcomes.Book(film).latest["S01_T01_360p"]["outcome"] == "superseded"


def test_a_small_patch_relights_only_around_its_mask(take, film, monkeypatch):
    """The wide blur is the slow part: over the whole frame of every frame, a small patch takes minutes."""
    import cv2

    take()
    real, blurred = cv2.GaussianBlur, []

    def spy(src, ksize, sigma, *args, **kwargs):
        if sigma == patch_take.RELIGHT_SIGMA:
            blurred.append(src.shape[0] * src.shape[1])
        return real(src, ksize, sigma, *args, **kwargs)

    monkeypatch.setattr(cv2, "GaussianBlur", spy)
    assert _patch() == 0
    assert blurred and max(blurred) < W * H / 2


@pytest.mark.parametrize("box", [(120, 60, 180, 110), (0, 0, 30, 20), (200, 100, 320, 180)])
def test_relighting_around_the_mask_gives_what_the_whole_frame_gives(box):
    frames = list(_frames())
    mask = np.zeros((H, W), bool)
    mask[box[1]:box[3], box[0]:box[2]] = True
    plate, frame, use = frames[0], frames[18], ~mask
    area = patch_take._around(mask)
    whole = patch_take._relit(plate, frame, use, np.s_[:, :])[mask]
    near = patch_take._relit(plate, frame, use, area)[mask[area]]
    assert np.abs(whole - near).max() < 0.01
