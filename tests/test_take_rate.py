"""A take that is not at 24 fps is read by time: each frame of a made-up take has its own grey level, so a frame of a
cut tells which frame of the take it shows, and so which second of it."""
import json
import subprocess

import numpy as np
import pytest

from story_shorts import media
from story_shorts.media import encode_args, feed
from story_shorts.shotfile import kept_take

pytestmark = pytest.mark.ffmpeg

SIZE = (180, 320)
A_FRAME = 1.001 / 24 + 1e-6  # one frame of the slowest take here, 24000/1001
RATES = ["30", "25", "24000/1001", "60", "variable"]


def _take(path, rate, seconds=2.0) -> list:
    """Write a take whose frame n is grey 10 + 2n, with a tone; returns the second each frame starts at. "variable" is
    30 fps with every other frame of the second half second and a third of a second of the third one left out."""
    path.parent.mkdir(parents=True, exist_ok=True)
    num, _, den = ("30" if rate == "variable" else rate).partition("/")
    fps = float(num) / float(den or 1)
    n = round(seconds * fps)
    left_out = {k for k in range(n) if 15 <= k < 30 and k % 2} | set(range(36, 46)) if rate == "variable" else set()
    picture = path.with_name("picture.mp4")
    feed([*encode_args(SIZE, "30" if rate == "variable" else rate), str(picture)],
         (np.full((SIZE[1], SIZE[0], 3), 10 + 2 * k, np.uint8) for k in range(n)), "writing the take")
    pick = []
    if left_out:
        pick = ["-vf", "select='" + "*".join(f"not(eq(n\\,{k}))" for k in sorted(left_out)) + "'", "-fps_mode", "vfr"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(picture), "-f", "lavfi", "-i",
                    f"sine=frequency=440:d={seconds}", *pick, "-c:v", "libx264", "-qp", "0" if left_out else "18",
                    "-c:a", "aac", str(path)], check=True)
    picture.unlink()
    return [k / fps for k in range(n) if k not in left_out]


def _numbers(clip) -> list:
    """The take frame each frame of `clip` shows, read from its grey level."""
    return [round((float(f.mean()) - 10) / 2) for f in media.read_frames(clip)]


def _seconds_of(shown, rate) -> list:
    num, _, den = ("30" if rate == "variable" else rate).partition("/")
    return [k * float(den or 1) / float(num) for k in shown]


def _film(root, rate, shots, notes=None):
    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(json.dumps({"shots": shots}), encoding="utf-8")
    for s in shots:
        if (s.get("edit") or {}).get("from"):
            continue
        (root / "05_prompts" / f"{s['id']}.md").write_text(
            f"# {s['id']} · 2s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"
            f"| T01 | 360p | ✓ | {(notes or {}).get(s['id'], '')} |\n", encoding="utf-8")
        _take(root / "06_generations" / f"{s['id']}_T01_360p.mp4", rate)


def _expected(times, film_times) -> list:
    """The seconds of the take on screen at each of `film_times`, `times` being where its frames start."""
    return [max((t for t in times if t <= want + 1 / 48), default=times[0]) for want in film_times]


@pytest.mark.parametrize("smooth", [True, False])
@pytest.mark.parametrize("rate", RATES)
def test_head_and_trim_are_seconds_of_a_take_at_any_frame_rate(film, rate, smooth):
    from story_shorts.cut import build_cut

    _film(film, rate, [{"id": "S01", "scene": "A"}, {"id": "S02", "scene": "B"}], {"S01": "head 0.5s trim 1.5s"})
    times = _take(film / "06_generations" / "S01_T01_360p.mp4", rate)
    out = build_cut(film, film / "07_edit" / "c.mp4", smooth=smooth)
    rows = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))["shots"]
    assert [r["frames"] for r in rows] == [24, 48] and media.clip_frames(out) == 72
    wanted = _expected(times, [0.5 + k / 24 for k in range(24)] + [k / 24 for k in range(48)])
    got = _seconds_of(_numbers(out), rate)
    assert np.abs(np.array(got) - np.array(wanted)).max() <= A_FRAME


@pytest.mark.parametrize("smooth", [True, False])
@pytest.mark.parametrize("rate", ["30", "variable"])
def test_edits_that_pick_frames_work_on_a_take_at_any_frame_rate(film, rate, smooth):
    from story_shorts.cut import build_cut

    _film(film, rate, [{"id": "S01", "edit": {"drop": [[0.5, 1.5]], "hold_s": 0.25}},
                       {"id": "S02", "scene": "B", "edit": {"from": {"shot": "S01", "start_s": 1.25, "end_s": 1.75}}}])
    out = build_cut(film, film / "07_edit" / "c.mp4", smooth=smooth)
    times = _take(film / "take.mp4", rate)
    kept = [k / 24 for k in range(48) if not 12 <= k < 36]
    wanted = _expected(times, kept + [kept[-1]] * 6 + [1.25 + k / 24 for k in range(12)])
    got = _seconds_of(_numbers(out), rate)
    assert len(got) == len(wanted) and np.abs(np.array(got) - np.array(wanted)).max() <= A_FRAME


@pytest.mark.parametrize("rate", RATES)
def test_the_frame_a_chained_shot_starts_from_is_the_last_one_the_cut_shows(film, rate):
    from PIL import Image

    from story_shorts.check_clip import chain_picture
    from story_shorts.cut import build_cut

    for notes, edit in (("trim 1.5s", None), ("", None), ("", {"drop": [[1.0, 2.0]]})):
        _film(film, rate, [{"id": "S01", **({"edit": edit} if edit else {})}], {"S01": notes})
        shown = _numbers(build_cut(film, film / "07_edit" / "c.mp4", smooth=False))[-1]
        clip, take = kept_take(film, "S01")
        still = np.array(Image.open(chain_picture(film, "S01", clip, take, film / "qc" / "last.png")))
        assert round((still.mean() - 10) / 2) == shown, (notes, edit)


@pytest.mark.parametrize("rate", ["30", "variable"])
def test_the_last_second_of_a_take_is_its_last_second(film, rate):
    from story_shorts.look_light import read_small

    times = _take(film / "take.mp4", rate)
    first = media.film_frames(film / "take.mp4") - 24
    shown = [round((float(f.mean()) - 10) / 2) for f in read_small(film / "take.mp4", first)]
    wanted = _expected(times, [1 + k / 24 for k in range(24)])
    assert first == 24 and np.abs(np.array(_seconds_of(shown, rate)) - np.array(wanted)).max() <= A_FRAME


def test_a_frozen_tail_is_looked_for_between_the_takes_own_seconds(film):
    """A 60 fps take that moves for 1 s and then stands: trimmed at 1 s, nothing frozen is left in the film."""
    from story_shorts.check_clip import local_checks

    clip = film / "take.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=180x320:rate=60:duration=1",
                    "-vf", "tpad=stop_mode=clone:stop_duration=1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(clip)], check=True)
    assert "frozen" in [f.category for f in local_checks(clip, 2, audio_wanted=False)[0]]
    flags, _ = local_checks(clip, 2, audio_wanted=False, trim=1.0)
    assert "frozen" not in [f.category for f in flags]
    assert "24 fps" in next(f.text for f in flags if f.category == "fps")


def test_a_variable_rate_take_is_flagged_and_its_times_are_its_own(film):
    """A take with every other frame left out of its first 1.5 s, where the picture changes to another: counting frames
    at the average rate puts that change near 1.0 s."""
    from story_shorts.check_clip import local_checks

    clip = film / "take.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=180x320:rate=24:duration=1.5",
                    "-f", "lavfi", "-i", "smptebars=size=180x320:rate=24:duration=1.5", "-filter_complex",
                    "[0:v]select='not(mod(n\\,2))'[a];[a][1:v]concat=n=2:v=1:a=0", "-fps_mode", "vfr", "-c:v",
                    "libx264", "-pix_fmt", "yuv420p", str(clip)], check=True)
    flags, metrics = local_checks(clip, 3, audio_wanted=False)
    said = [f.text for f in flags if f.category == "fps"]
    assert said and "variable" in said[0]
    assert metrics["jumps_s"] == pytest.approx([1.5], abs=0.05)
