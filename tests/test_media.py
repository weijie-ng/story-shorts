import subprocess

import pytest
from helpers import make_clip

from story_shorts import media
from story_shorts.clay_values import PALETTE
from story_shorts.project import ProjectError

pytestmark = pytest.mark.ffmpeg


def test_clip_frames_and_audio(tmp_path):
    a = make_clip(tmp_path / "a.mp4", seconds=2.0)
    b = make_clip(tmp_path / "b.mp4", seconds=2.0, audio=False)
    assert media.clip_frames(a) == 48
    assert media.has_audio(a) is True
    assert media.has_audio(b) is False


def test_cut_frame_matches_frame_at(tmp_path):
    from PIL import Image

    clip = make_clip(tmp_path / "a.mp4", seconds=3.0)
    one = media.cut_frame(clip, 1.5, tmp_path / "one.png")
    two = media.frame_at(clip, tmp_path / "two.png", 1.5 - 1 / 24)
    assert Image.open(one).tobytes() == Image.open(two).tobytes()
    assert media.cut_frame(clip, 0.0, tmp_path / "z.png").exists()


def test_last_frame(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=2.0)
    out = media.last_frame(clip, tmp_path / "last.png")
    assert out.stat().st_size > 0


def test_last_frame_raises_when_nothing_written(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    with pytest.raises(ProjectError, match="could not extract"):
        media.last_frame(tmp_path / "a.mp4", tmp_path / "last.png")


def test_ffmpeg_failure_is_project_error(tmp_path):
    with pytest.raises(ProjectError, match="ffmpeg failed"):
        media.frame_at(tmp_path / "missing.mp4", tmp_path / "o.png", 0.0)


def test_missing_ffmpeg_is_one_line_error(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(ProjectError, match="ffmpeg not found on PATH"):
        media.clip_frames(tmp_path / "a.mp4")


def test_clip_frames_audio_only_is_project_error(tmp_path):
    audio = tmp_path / "tone.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                    "-c:a", "aac", str(audio)], check=True, capture_output=True)
    with pytest.raises(ProjectError, match="no video stream"):
        media.clip_frames(audio)


def test_clip_frames_non_media_file_is_project_error(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(ProjectError, match="ffprobe failed"):
        media.clip_frames(bad)


def test_make_clip_freeze_tail_lengthens_clip(tmp_path):
    plain = make_clip(tmp_path / "a.mp4", seconds=2.0)
    frozen = make_clip(tmp_path / "b.mp4", seconds=2.0, freeze_tail=1.0)
    assert media.clip_frames(frozen) - media.clip_frames(plain) == 24


@pytest.mark.ffmpeg
def test_no_ffmpeg_or_ffprobe_call_inherits_stdin(film, monkeypatch, tmp_path):
    import json
    from pathlib import Path

    from fakes import FakeReviewer
    from story_shorts.check_clip import check_clip
    from story_shorts.check_cuts import check_cuts
    from story_shorts.cut import build_cut

    (film / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [{"id": "S01", "scene": "A"}, {"id": "S02", "scene": "A"}]}), encoding="utf-8")
    for sid in ("S01", "S02"):
        (film / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 1s · x\n\n## Prompt (1 words)\n\n```\nx\n```\n\n## Takes\n\n| Take | Res | Kept | Notes |\n"
            "|---|---|---|---|\n| T01 | 360p | ✓ | trim 0.5s |\n", encoding="utf-8")
        make_clip(film / "06_generations" / f"{sid}_T01_360p.mp4", seconds=1.0)

    seen = []

    class Spy(subprocess.Popen):
        def __init__(self, args, *a, **k):
            if Path(str(args[0])).stem in ("ffmpeg", "ffprobe"):
                seen.append((" ".join(map(str, args[:4])), k.get("stdin")))
            super().__init__(args, *a, **k)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    clip = film / "06_generations" / "S01_T01_360p.mp4"
    media.clip_frames(clip), media.has_audio(clip), media.clip_size(clip)
    media.last_frame(clip, tmp_path / "last.png"), media.cut_frame(clip, 0.5, tmp_path / "cut.png")
    check_clip(film, "S02", reviewer=FakeReviewer({"verdict": "keep", "score": 9, "summary": "ok", "issues": []}))
    for smooth in (True, False):
        out = build_cut(film, film / "07_edit" / f"s{int(smooth)}.mp4", smooth=smooth)
    check_cuts(film, out, listen=True, reviewer=FakeReviewer({"shots": [], "overall": "ok"}))
    assert len(seen) > 20
    assert [c for c in seen if c[1] is None] == []


def test_frame_size():
    assert media.frame_size("9:16", "360p") == (360, 640)
    assert media.frame_size("9:16", "720p") == (720, 1280)
    assert media.frame_size("16:9", "360p") == (640, 360)
    assert media.frame_size("16:9", "720p") == (1280, 720)


def test_aspect_ok():
    assert media.aspect_ok(480, 854, "9:16") and media.aspect_ok(854, 480, "16:9")
    assert media.aspect_ok(180, 320, "9:16") and media.aspect_ok(1920, 1080, "16:9")
    assert not media.aspect_ok(856, 480, "16:9")  # 2 px off
    assert not media.aspect_ok(640, 360, "9:16") and not media.aspect_ok(360, 640, "16:9")


@pytest.mark.ffmpeg
def test_matches_aspect(tmp_path):
    from helpers import make_clip

    tall = make_clip(tmp_path / "t.mp4", size=(180, 320))
    wide = make_clip(tmp_path / "w.mp4", size=(320, 180))
    assert media.matches_aspect(tall, "9:16") and not media.matches_aspect(wide, "9:16")
    assert media.matches_aspect(wide, "16:9") and not media.matches_aspect(tall, "16:9")
    hw = make_clip(tmp_path / "h.mp4", size=(854, 480))  # HappyWan's 480p: 854 is 853.3 rounded up
    assert media.matches_aspect(hw, "16:9") and not media.matches_aspect(hw, "9:16")


# What the test protects: a flat clay colour keeps its identity through the clay's H.264 encode. The clay tells roles
# apart by brightness, and the closest two palette colours (green and orange) are about 14.4 levels of 255 apart.
# Measured on the ffmpeg here: the shift is at most 3, so 5 leaves room for another ffmpeg or x264 build.
H264_TOLERANCE = 5


@pytest.mark.parametrize("name", list(PALETTE))
def test_colour_survives_the_h264_encode(tmp_path, name):
    """Every flat palette colour keeps each channel and its brightness within H264_TOLERANCE through the clay's
    H.264 encode. Measured: orange's blue channel moves 3 (204, 120, 13 came back 202, 119, 10), blue, purple,
    red and green move 2, yellow 1; every brightness moves 2 or less."""
    from PIL import Image

    want = tuple(round(255 * c) for c in PALETTE[name])
    src = tmp_path / "flat.png"
    Image.new("RGB", (64, 64), want).save(src)
    mp4 = media.encode_images([src], tmp_path / "flat.mp4")
    got = Image.open(media.frame_at(mp4, tmp_path / "got.png", 0.0)).convert("RGB")
    px = got.getpixel((32, 32))
    assert all(abs(g - w) <= H264_TOLERANCE for g, w in zip(px, want)), (name, want, px)
    assert abs(got.convert("L").getpixel((32, 32)) - Image.new("RGB", (1, 1), want).convert("L").getpixel((0, 0))) <= H264_TOLERANCE


def test_cut_segment_length_in_frames_and_audio_kept(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=4.0)
    out = media.cut_segment(clip, tmp_path / "seg.mp4", 1.0, 3.5)
    assert media.clip_frames(out) == 60 and media.has_audio(out)


def test_cut_segment_refuses_an_empty_or_backwards_range(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=2.0)
    for start, end in ((1.0, 1.0), (1.5, 1.0)):
        with pytest.raises(ProjectError, match="must end after it starts"):
            media.cut_segment(clip, tmp_path / "seg.mp4", start, end)


def test_clip_fps_reads_the_average_rate(tmp_path):
    assert media.clip_fps(make_clip(tmp_path / "a.mp4")) == pytest.approx(24)
    assert media.clip_fps(make_clip(tmp_path / "b.mp4", fps=12)) == pytest.approx(12)


def test_clip_fps_audio_only_is_project_error(tmp_path):
    sound = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1", str(sound)], check=True)
    with pytest.raises(ProjectError, match="no video stream"):
        media.clip_fps(sound)


def test_a_rate_that_cannot_be_read_is_zero():
    assert media._rate("24/1") == 24 and media._rate("0/0") == 0.0 and media._rate("N/A") == 0.0


def test_clip_fps_reads_the_average_of_a_variable_rate_clip(tmp_path):
    out = tmp_path / "vfr.mp4"
    src = make_clip(tmp_path / "src.mp4", seconds=3.0, fps=30, audio=False)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf",
                    "select='lt(mod(n,5),3)'", "-fps_mode", "vfr", "-c:v", "libx264",
                    str(out)], check=True)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=avg_frame_rate,r_frame_rate", "-of", "default=nw=1", str(out)],
                           capture_output=True, text=True, check=True).stdout
    fields = dict(line.split("=") for line in probe.split())
    if fields["avg_frame_rate"] == fields["r_frame_rate"]:
        pytest.skip("this ffmpeg wrote a constant rate")
    assert media.clip_fps(out) == pytest.approx(media._rate(fields["avg_frame_rate"]))
    assert media.clip_fps(out) != pytest.approx(media._rate(fields["r_frame_rate"]))


def test_a_restyle_model_that_needs_whole_seconds_names_itself_and_one_that_does_not_measures_to_the_second(tmp_path):
    import dataclasses

    from story_shorts import model_table, video_models

    clip = make_clip(tmp_path / "odd.mp4", seconds=3.5, size=(64, 64))
    zed = dataclasses.replace(model_table.OMNI, family="Zed", whole_seconds_in=True)
    with pytest.raises(ProjectError, match="Zed takes whole seconds only"):
        video_models.input_seconds(zed, clip)
    assert video_models.input_seconds(dataclasses.replace(zed, whole_seconds_in=False), clip) in (3, 4)
    assert video_models.input_seconds(model_table.OMNI, make_clip(tmp_path / "w.mp4", seconds=3.0, size=(64, 64))) == 3


# Exact colour: a smooth mid-gamut picture, so nothing clips and every level lost is the conversion's own. Its chroma
# sits off grey, so converting it with another matrix moves the luma too.
SIZE = (320, 180)


def _yuv_clip(path, tags=None, lumas=None, frames=8, size=SIZE):
    """A lossless yuv420p H.264 written from raw planes (no conversion), tagged with `tags` or not at all. `lumas`
    gives each frame a flat Y (the left half 20 levels brighter) instead of the smooth picture."""
    import numpy as np

    w, h = size
    if lumas is None:
        x, y = np.linspace(0, 1, w), np.linspace(0, 1, h)
        planes = [(70 + 110 * (x[None, :] + y[:, None]) / 2),
                  np.tile(100 + 32 * x[::2], (h // 2, 1)), np.tile(100 + 32 * y[::2, None], (1, w // 2))]
        raw = b"".join(np.rint(p).astype(np.uint8).tobytes() for p in planes) * frames
    else:
        pictures = []
        for value in lumas:
            luma = np.full((h, w), value, np.uint8)
            luma[:, :w // 2] += 20
            pictures.append(luma.tobytes() + bytes([128]) * (w * h // 2))
        raw = b"".join(pictures)
    tag = []
    if tags:
        tag = ["-vf", f"setparams=colorspace={tags['matrix']}:color_primaries={tags['primaries']}:"
                      f"color_trc={tags['transfer']}:range={tags['range']}"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r",
                    "24", "-i", "-", *tag, "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(path)],
                   input=raw, check=True, capture_output=True)
    return path


def _round_trip(decode, encode, out):
    frames = subprocess.run(decode, stdin=subprocess.DEVNULL, check=True, capture_output=True).stdout
    subprocess.run([*encode, str(out)], input=frames, check=True, capture_output=True)
    return out


PROVIDER = {"range": "tv", "primaries": "bt709", "transfer": "iec61966-2-1"}
CLIPS = {"bt709": {**PROVIDER, "matrix": "bt709"}, "smpte170m": {**PROVIDER, "matrix": "smpte170m"},
         "untagged": None, "full range": {**PROVIDER, "matrix": "bt709", "range": "pc"}}


@pytest.mark.parametrize("name", list(CLIPS))
def test_the_exact_round_trip_keeps_the_luma_that_default_flags_lose(tmp_path, name):
    source = _yuv_clip(tmp_path / "in.mp4", CLIPS[name])
    tags = media.colour_tags(source)
    assert tags == (CLIPS[name] or media.BT709)
    # the range is checked on the command: a newer ffmpeg's `scale` also reads it off the frame
    assert f":in_range={tags['range']}:" in " ".join(media.decode_args(source))
    w, h = SIZE
    plain = _round_trip(
        ["ffmpeg", "-v", "error", "-i", str(source), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", "24", "-i", "-",
         "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"], tmp_path / "plain.mp4")
    exact = _round_trip(media.decode_args(source), media.encode_args(SIZE, 24, tags), tmp_path / "exact.mp4")
    before = media.mean_luma(source)
    if name != "full range":  # the plain pipe turns a full-range picture into a limited one: far more than a level
        assert abs(media.mean_luma(plain) - before) > 1
    assert abs(media.mean_luma(exact) - before) < 0.3
    assert media.colour_tags(exact) == tags


def test_exact_flags_on_one_side_only_are_not_enough(tmp_path):
    source = _yuv_clip(tmp_path / "in.mp4", CLIPS["bt709"])
    plain_decode = ["ffmpeg", "-v", "error", "-i", str(source), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    out = _round_trip(plain_decode, media.encode_args(SIZE, 24), tmp_path / "half.mp4")
    assert abs(media.mean_luma(out) - media.mean_luma(source)) > 0.3


def test_decode_args_scales_after_the_callers_filters(tmp_path):
    source = _yuv_clip(tmp_path / "in.mp4")
    args = media.decode_args(source, (160, 90), "rgb24", filters="trim=start_frame=2:end_frame=5,setpts=PTS-STARTPTS")
    out = subprocess.run(args, stdin=subprocess.DEVNULL, check=True, capture_output=True).stdout
    assert len(out) == 3 * 160 * 90 * 3


def test_a_matrix_is_given_to_scale_by_a_name_every_ffmpeg_knows_and_tagged_as_it_was(tmp_path):
    for matrix, known in (("bt470bg", "smpte170m"), ("bt2020nc", "bt2020")):
        tags = {**media.BT709, "matrix": matrix}
        source = _yuv_clip(tmp_path / f"{matrix}.mp4", tags)
        assert f"in_color_matrix={known}:" in " ".join(media.decode_args(source))
        chain = media.encode_filter(tags)
        assert f"out_color_matrix={known}:" in chain and f"setparams=colorspace={matrix}:" in chain
        out = _round_trip(media.decode_args(source), media.encode_args(SIZE, 24, tags), tmp_path / "out.mp4")
        assert media.colour_tags(out) == tags and abs(media.mean_luma(out) - media.mean_luma(source)) < 0.3


def test_colour_tags_of_no_video_is_project_error(tmp_path):
    sound = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1", str(sound)], check=True)
    with pytest.raises(ProjectError, match="no video stream"):
        media.colour_tags(sound)


def test_mean_luma_reads_the_stored_plane_over_the_frames_and_mask_asked_for(tmp_path):
    import numpy as np

    clip = _yuv_clip(tmp_path / "a.mp4", lumas=[60, 80, 100])
    assert media.mean_luma(clip) == pytest.approx(90)  # 60, 80, 100 and half of each 20 brighter
    assert media.mean_luma(clip, frames=[0]) == pytest.approx(70)
    assert media.mean_luma(clip, frames=range(1, 3)) == pytest.approx(100)
    left = np.zeros((180, 320), bool)
    left[:, :160] = True
    assert media.mean_luma(clip, frames=[2], mask=left) == pytest.approx(120)
    assert media.mean_luma(clip, mask=(~left).astype(np.uint8) * 255) == pytest.approx(80)
    with pytest.raises(ProjectError, match="the mask is"):
        media.mean_luma(clip, mask=left.T)
    with pytest.raises(ProjectError, match="no pixels"):
        media.mean_luma(clip, frames=[99])


def test_mean_luma_of_a_non_media_file_is_project_error(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(ProjectError):
        media.mean_luma(bad)


def test_encode_images_converts_exactly_and_tags_bt709(tmp_path):
    from PIL import Image

    src = tmp_path / "flat.png"
    Image.new("RGB", (64, 64), (200, 40, 40)).save(src)
    mp4 = media.encode_images([src], tmp_path / "flat.mp4")
    assert media.colour_tags(mp4) == media.BT709
    # BT.709 limited range: Y = 16 + 219 * (0.2126 R + 0.7152 G + 0.0722 B) / 255; with BT.601 it would be near 91
    assert media.mean_luma(mp4) == pytest.approx(16 + 219 * (0.2126 * 200 + 0.7874 * 40) / 255, abs=1)


@pytest.mark.parametrize("matrix,tagged", [("bt709", False), ("bt709", True), ("smpte170m", True)])
def test_a_still_is_read_with_the_clips_own_matrix_and_an_untagged_clip_as_bt709(tmp_path, matrix, tagged):
    from PIL import Image

    clip = tmp_path / "a.mp4"
    vf = f"format=rgb24,scale=out_color_matrix={matrix}:out_range=tv:flags={media.EXACT},format=yuv420p"
    if tagged:
        vf += f",setparams=colorspace={matrix}:color_primaries=bt709:color_trc=bt709:range=tv"
    else:
        vf += ",setparams=colorspace=unknown:color_primaries=unknown:color_trc=unknown:range=unknown"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xc86428:size=64x64:rate=24:d=0.5",
                    "-vf", vf, "-c:v", "libx264", "-crf", "10", str(clip)], check=True, capture_output=True)
    for still in (media.frame_at(clip, tmp_path / "at.png", 0.0), media.last_frame(clip, tmp_path / "last.png")):
        got = Image.open(still).convert("RGB").getpixel((32, 32))
        assert all(abs(g - w) <= 2 for g, w in zip(got, (200, 100, 40))), got
