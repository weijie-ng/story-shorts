import json

import pytest

from story_shorts.review import Flag, write_report, jpeg, stills


def test_write_report_files(tmp_path):
    md = write_report(tmp_path, "clips", "S01_T01",
                      [Flag("jump", "high", "sudden jump at 1.0s", 1.0), Flag("audio", "low", "quiet")],
                      {"clip": "x.mp4", "notes": ["a note"]})
    assert md == tmp_path / "qc" / "clips" / "S01_T01.md"
    data = json.loads((tmp_path / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))
    assert data["clip"] == "x.mp4" and data["flags"][0]["category"] == "jump" and data["flags"][0]["at"] == 1.0
    text = md.read_text(encoding="utf-8")
    assert "**HIGH**" in text and "a note" in text and text.index("HIGH") < text.index("LOW")


@pytest.mark.ffmpeg
def test_stills_and_jpeg(tmp_path, make_clip):
    clip = make_clip(tmp_path / "c.mp4", seconds=2.0)
    out = stills(clip)
    assert [t for t, _ in out] == [0.0, 0.5, 1.0, 1.5, 1.95]
    assert all(b[:2] == b"\xff\xd8" for _, b in out)
    png = tmp_path / "p.png"
    from PIL import Image
    Image.new("RGB", (900, 1600)).save(png)
    from PIL import Image as I
    import io
    assert max(I.open(io.BytesIO(jpeg(png, 768))).size) == 768


def test_mime_sniffs_jpeg_and_audio():
    from story_shorts.review import _mime

    assert _mime(b"\xff\xd8\xff\xe0abc") == "image/jpeg"
    assert _mime(b"ID3\x04") == "audio/mp3"


# ---- round 3: a close-up is not the same frame as a plain still ----

def test_a_close_up_on_the_frame_of_a_plain_still_is_left_out_at_24_fps():
    """1.92 and 1.95 s are both frame 46 at 24 fps (and 2.92 and 2.95 are frame 70): one picture under two times."""
    from story_shorts.review import dense_times

    times, _ = dense_times([1.92], 2.0, exclude=[1.95], fps=24)
    assert 1.92 not in times and 1.95 not in times
    times, _ = dense_times([2.92], 3.0, exclude=[2.95], fps=24)
    assert 2.92 not in times and 2.95 not in times
    times, _ = dense_times([2.5], 3.0, exclude=[2.5], fps=24)
    assert 2.42 in times and 2.58 in times  # frames further away stay


def test_a_time_within_half_a_frame_of_a_plain_still_is_left_out():
    from story_shorts.review import dense_times

    times, _ = dense_times([1.0], 3.0, exclude=[1.02], fps=24)  # 0.02 s: under half a frame (0.0208 s)
    assert 1.0 not in times


@pytest.mark.ffmpeg
def test_no_close_up_of_a_real_clip_is_a_copy_of_a_plain_still(tmp_path, make_clip):
    from story_shorts.review import dense_times, stills_at

    clip = make_clip(tmp_path / "c.mp4", seconds=2.0, audio=False)
    plain = stills(clip)
    close, _ = dense_times([1.92], 2.0, exclude=[t for t, _ in plain])
    shots = stills_at(clip, close)
    assert 1.92 not in close and shots
    assert not {img for _, img in shots} & {img for _, img in plain}
