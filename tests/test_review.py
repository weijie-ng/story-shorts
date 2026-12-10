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


def test_a_close_up_a_hundredth_or_two_after_a_grid_still_is_the_next_frame_and_is_kept():
    """At 24 fps 1.0 s is frame 24 and 1.02 s is frame 25: two pictures, so the close-up stays."""
    from story_shorts.review import dense_times

    times, _ = dense_times([1.02], 3.0, exclude=[1.0], fps=24)
    assert 1.02 in times
    times, _ = dense_times([1.01], 3.0, exclude=[1.0], fps=24)
    assert 1.01 in times


@pytest.mark.ffmpeg
def test_no_close_up_of_a_real_clip_is_a_copy_of_a_plain_still(tmp_path, make_clip):
    from story_shorts.review import dense_times, stills_at

    clip = make_clip(tmp_path / "c.mp4", seconds=2.0, audio=False)
    plain = stills(clip)
    close, _ = dense_times([1.92], 2.0, exclude=[t for t, _ in plain])
    shots = stills_at(clip, close)
    assert 1.92 not in close and shots
    assert not {img for _, img in shots} & {img for _, img in plain}


def test_a_close_up_just_before_a_grid_still_is_the_same_frame_and_is_dropped():
    """`-ss t` returns the first frame at or after t: frame ceil(t * fps). At 24 fps 1.96 s is frame 48, which the
    plain still at 2.0 s shows too (the floor of 1.96 * 24 is 47)."""
    from story_shorts.review import dense_times

    times, _ = dense_times([1.96], 3.0, exclude=[2.0], fps=24)
    assert 1.96 not in times and 2.0 not in times
    times, _ = dense_times([0.97], 3.0, exclude=[1.0], fps=24)
    assert 0.97 not in times


def test_a_close_up_a_whole_frame_after_a_grid_still_is_kept():
    """1.0 s is frame 24; 1.04 s is frame 25, a different picture (the floor of both is 24)."""
    from story_shorts.review import dense_times

    times, _ = dense_times([1.04], 3.0, exclude=[1.0], fps=24)
    assert 1.04 in times and 1.0 not in times


def _numbered_clip(path, frames=48, fps=24):
    """A 24 fps clip with the frame number drawn on each frame, so that no two frames are one picture."""
    import subprocess

    import cv2
    import numpy as np

    data = bytearray()
    for i in range(frames):
        img = np.zeros((96, 160), np.uint8)
        cv2.putText(img, str(i), (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 255, 3)
        data += img.tobytes()
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "160x96",
                        "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "12",
                        str(path)], input=bytes(data), capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-300:]
    return path


@pytest.mark.ffmpeg
def test_no_close_up_of_a_numbered_24_fps_clip_copies_a_plain_still_whatever_the_flag_time(tmp_path):
    from story_shorts.review import dense_times, stills_at

    clip = _numbered_clip(tmp_path / "n.mp4")
    plain = stills(clip)
    grid = [t for t, _ in plain]
    seen = {img for _, img in plain}
    centres = [0.5, 1.01, 1.02, 1.51, 1.52, 0.94, 0.95, 0.96, 0.97, 0.98, 1.04, 1.44, 1.46, 1.47, 1.48, 1.5, 1.94, 1.96, 1.97, 1.98]
    checked = 0
    for centre in centres:
        close, _ = dense_times([centre], 2.0, exclude=grid)
        for t, img in stills_at(clip, close):
            checked += 1
            assert img not in seen, f"the close-up at {t} s (flag at {centre} s) is a plain still"
    assert checked > 30


def test_a_report_written_again_keeps_a_paid_review_in_old(tmp_path):
    folder = tmp_path / "qc" / "clips"
    write_report(tmp_path, "clips", "S01_T01", [], {"review": {"verdict": "ok"}, "summary": "first"})
    write_report(tmp_path, "clips", "S01_T01", [], {"review": {"verdict": "bad"}, "summary": "second"})
    kept = sorted(p.name for p in (folder / "_old").iterdir())
    assert len(kept) == 2 and kept[0].startswith("S01_T01-") and {p.suffix for p in (folder / "_old").iterdir()} == {".json", ".md"}
    old = next((folder / "_old").glob("*.json"))
    assert json.loads(old.read_text(encoding="utf-8"))["review"] == {"verdict": "ok"}
    assert json.loads((folder / "S01_T01.json").read_text(encoding="utf-8"))["summary"] == "second"


def test_a_report_with_no_paid_result_or_the_same_one_keeps_nothing(tmp_path):
    write_report(tmp_path, "frames", "a", [], {"summary": "free"})
    write_report(tmp_path, "frames", "a", [], {"summary": "free again"})
    write_report(tmp_path, "clips", "b", [], {"review": {"verdict": "ok"}})
    write_report(tmp_path, "clips", "b", [], {"review": {"verdict": "ok"}, "notes": ["re-measured"]})
    assert not (tmp_path / "qc" / "frames" / "_old").exists() and not (tmp_path / "qc" / "clips" / "_old").exists()


def test_clip_and_group_reports_carry_the_suggested_fix_and_others_do_not(tmp_path):
    flags = [Flag("jump", "high", "sudden jump at 0.2s", 0.2), Flag("look", "medium", "x")]
    md = write_report(tmp_path, "clips", "S01_T01", flags, {"metrics": {"video_s": 5.0}})
    data = json.loads((tmp_path / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))
    assert [f["fix"] for f in data["flags"]] == ["trim", "edit"] and data["suggested_fix"] == "trim"
    assert "(suggested fix: trim)" in md.read_text(encoding="utf-8")
    write_report(tmp_path, "groups", "G01_R01", [Flag("identity", "high", "x")], {})
    assert json.loads((tmp_path / "qc" / "groups" / "G01_R01.json").read_text(encoding="utf-8"))["suggested_fix"] == "edit"
    write_report(tmp_path, "frames", "S01", [Flag("shape", "medium", "x")], {})
    other = json.loads((tmp_path / "qc" / "frames" / "S01.json").read_text(encoding="utf-8"))
    assert "suggested_fix" not in other and other["flags"][0]["fix"] is None
