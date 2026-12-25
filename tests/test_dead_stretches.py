import json
import subprocess

import numpy as np
import pytest

from story_shorts.cli import main
from story_shorts.dead_stretches import _picture as _picture_stretches
from story_shorts.dead_stretches import dead_stretches
from story_shorts.media import encode_args, feed

pytestmark = pytest.mark.ffmpeg

SIZE = (320, 180)


def _picture(kind, i, noise):
    """Frame i of a made-up shot: `move` slides a texture, `still` repeats one, `small` moves only a patch of it,
    `night` is a still dim one, `black` has nothing in it."""
    if kind == "black":
        return np.zeros((SIZE[1], SIZE[0], 3), np.uint8)
    frame = noise if kind != "move" else np.roll(noise, i * 3, axis=1)
    if kind == "night":
        return (frame // 8).astype(np.uint8)
    frame = frame.copy()
    if kind == "small":
        x = 10 + i * 4 % 280
        frame[80:96, x:x + 16] = 255
    return frame


def _film(root, shots, quiet=()):
    """A cut in 07_edit of `shots` (kind, seconds, what its edit-list row adds), with a hum that stops in each
    (from_s, to_s) of `quiet`, and its edit list."""
    noise = np.random.default_rng(1).integers(40, 220, (SIZE[1] // 4, SIZE[0] // 4, 3), np.uint8)
    noise = noise.repeat(4, axis=0).repeat(4, axis=1)
    frames, rows = [], []
    for k, (kind, seconds, extra) in enumerate(shots):
        n = round(seconds * 24)
        rows.append({"id": f"S{k + 1:02d}", "start_frame": len(frames), "frames": n, **extra})
        frames += [_picture(kind, i, noise) for i in range(n)]
    cut = root / "07_edit" / "roughcut_v1.mp4"
    cut.parent.mkdir(exist_ok=True)
    silent = cut.with_name("picture.mp4")
    feed([*encode_args(SIZE, 24), str(silent)], frames, "writing the picture")
    hum = "0.1*sin(2*PI*220*t)" + "".join(f"*not(between(t,{a},{b}))" for a, b in quiet)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-f", "lavfi", "-i",
                    f"aevalsrc='{hum}':s=48000:d={len(frames) / 24}", "-c:v", "copy", "-c:a", "aac", str(cut)],
                   check=True)
    cut.with_suffix(".edl.json").write_text(json.dumps({"shots": rows, "narration": []}), encoding="utf-8")
    return cut


def test_black_still_and_silent_stretches_are_named_with_their_time_and_shot(film):
    cut = _film(film, [("move", 2, {}), ("black", 1, {}), ("move", 1, {}), ("still", 3, {}), ("move", 2, {})],
                quiet=[(7.0, 8.5)])
    said = dead_stretches(cut, cut)
    assert [line.split(":")[0] for line in said] == [
        "warn  black picture 1.0s at 2.00s (S02)", "warn  still picture 3.0s at 4.00s (S04)",
        "warn  no sound at all 1.5s at 7.00s (S05)"]


def test_what_the_edit_list_shows_was_meant_is_not_reported(film):
    """A dip, fades at the ends, a dim shot, a small movement, a hold, a muted and a reversed shot, a last picture."""
    cut = _film(film, [("black", 1.5, {}), ("move", 1, {}), ("black", 0.5, {}), ("night", 3, {}), ("small", 3, {}),
                       ("still", 2.5, {"ops": [{"op": "hold", "frames": 60}]}), ("move", 2, {"audio": {"mute": True}}),
                       ("move", 2, {"ops": [{"op": "reverse"}]}), ("move", 1, {}), ("still", 3, {})],
                quiet=[(11.5, 15.5)])
    assert dead_stretches(cut, cut) == []
    cut.with_suffix(".edl.json").unlink()
    assert dead_stretches(cut, cut) == []


def test_export_prints_them(film, monkeypatch, capsys):
    _film(film, [("move", 1, {}), ("black", 1, {}), ("move", 1, {})])
    cfg = film / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('aspect = "9:16"', 'aspect = "16:9"'), encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["export"]) == 0
    out = capsys.readouterr().out
    assert out.index("saved") < out.index("warn  black picture 1.0s at 1.00s (S02)")


def test_silent_cards_and_fades_at_the_ends_are_not_reported(film):
    cut = _film(film, [("still", 3, {}), ("move", 2, {}), ("still", 3, {})], quiet=[(0, 3), (5, 8)])
    assert dead_stretches(cut, cut) == []
    cut = _film(film, [("black", 2, {}), ("move", 2, {})], quiet=[(0, 2)])
    assert dead_stretches(cut, cut) == []


def test_a_card_behind_a_fade_from_or_to_black_is_still_a_card():
    """Black, a fade in, the card, the film, the card, a fade out, black: all as the film was meant."""
    noise = np.random.default_rng(2).integers(40, 220, (SIZE[1] // 4, SIZE[0] // 4, 3), np.uint8)
    noise = noise.repeat(4, axis=0).repeat(4, axis=1)
    black = [_picture("black", 0, noise)] * 12
    fade = [(noise * (k / 13)).astype(np.uint8) for k in range(1, 13)]
    card = [noise] * 72
    move = [_picture("move", i, noise[::-1]) for i in range(48)]
    frames = black + fade + card + move + card + fade[::-1] + black * 2
    black_said, still, meant = _picture_stretches(frames, set())
    assert black_said == [] and still == []
    quiet = {i for a, b in meant for i in range(a, b)}
    assert quiet >= set(range(96)) | set(range(len(frames) - 108, len(frames)))  # silent there is meant too
    assert len(_picture_stretches(black + move + card + move, set())[1]) == 1  # a picture that stands mid-film


def test_an_uneven_fade_is_a_fade_and_something_moving_is_not():
    noise = np.random.default_rng(2).integers(40, 220, (SIZE[1] // 4, SIZE[0] // 4, 3), np.uint8)
    noise = noise.repeat(4, axis=0).repeat(4, axis=1)
    fade = [(noise * (k / 13)).astype(np.uint8) for k in range(1, 13)]
    for k, frame in enumerate(fade):  # one block a few levels off, as a coder leaves a saturated or detailed card
        frame[40:48, 40:48] = np.clip(noise[40:48, 40:48] * ((k + 1) / 13) + 6, 0, 255)
    move = [_picture("move", i, noise[::-1]) for i in range(48)]
    assert _picture_stretches(fade + [noise] * 72 + move, set())[1] == []
    moving = [noise.copy() for _ in range(48)]
    for i, frame in enumerate(moving):
        frame[80:96, 10 + i * 4 % 280:26 + i * 4 % 280] = 255  # a small object over the picture that then stands
    assert len(_picture_stretches(move + moving + [noise] * 72 + move, set())[1]) == 1
    assert len(_picture_stretches(moving + [noise] * 72 + move, set())[1]) == 1


def test_a_silent_stretch_under_a_music_track_is_not_blamed_on_the_take_alone(film, monkeypatch, capsys):
    cut = _film(film, [("move", 4, {})], quiet=[(2, 4)])
    assert dead_stretches(cut, cut)[0].endswith("(S01): the take may have no audio")
    assert dead_stretches(cut, cut, music=True)[0].endswith("(S01): neither the take nor the music has sound here")
    track = film / "music.wav"  # sounds for the first half only, so it is not repeated to fill the rest
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc='0.1*lt(t,2)':s=48000:d=4",
                    str(track)], check=True)
    monkeypatch.chdir(film)
    assert main(["export", "--music", str(track)]) == 0
    assert "neither the take nor the music has sound here" in capsys.readouterr().out


@pytest.mark.parametrize("colour, lettering, crf", [((255, 0, 255), (255, 255, 255), 18),
                                                    ((255, 0, 255), (255, 255, 255), 28),
                                                    ((0, 255, 255), (0, 0, 255), 28)])
def test_a_saturated_card_is_still_a_card_behind_an_encoded_fade(tmp_path, colour, lettering, crf):
    """A title in a colour at the edge of what the video can hold (B G R), faded from and to black, coded as a take and
    then again as a cut."""
    import cv2

    from story_shorts.look_light import read_small
    from story_shorts.media import read_frames, write_frames

    size = (360, 640)
    card = np.full((size[1], size[0], 3), colour, np.uint8)
    for text, y in (("THE LONG", 260), ("WAY HOME", 330)):
        cv2.putText(card, text, (30, y), cv2.FONT_HERSHEY_DUPLEX, 1.8, lettering, 3, cv2.LINE_AA)
    cv2.circle(card, (180, 450), 50, lettering, -1)
    still, take, cut = (tmp_path / f"{n}.mp4" for n in ("still", "take", "cut"))
    write_frames([card] * 120, still, size, 24)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(still), "-f", "lavfi", "-i",
                    "testsrc2=size=360x640:rate=24:duration=2", "-filter_complex",
                    "[0:v]fade=t=in:d=1,fade=t=out:st=4:d=1,format=yuv420p[a];[a][1:v]concat=n=2:v=1:a=0,format=yuv420p",
                    "-c:v", "libx264", "-crf", str(crf), str(take)], check=True)
    write_frames(read_frames(take), cut, size, 24)
    assert _picture_stretches(list(read_small(cut)), set())[1] == []
