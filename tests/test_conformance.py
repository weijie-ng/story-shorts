import pytest
from helpers import make_clip

from story_shorts import conformance, media

pytestmark = pytest.mark.ffmpeg


def test_aspect_ok_allows_one_pixel_of_rounding():
    assert media.aspect_ok(360, 640, "9:16") and media.aspect_ok(854, 480, "16:9")
    assert not media.aspect_ok(640, 360, "9:16") and not media.aspect_ok(360, 640, "16:9")


def test_right_video_is_not_off_and_records_what_was_asked_and_got(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=2.0, size=(180, 320))
    r = conformance.check_video(clip, "9:16", 2)
    assert r.off == [] and r.refused is None
    assert r.fields("frames", "m", "360p") == {
        "task": "frames", "model": "m", "res": "360p", "asked": {"aspect": "9:16", "seconds": 2},
        "got": {"size": "180x320", "seconds": r.got["seconds"]}, "off": []}
    assert r.detail("base") == "base"


def test_wrong_shape_is_refused_with_the_legacy_detail(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=2.0, size=(320, 180))
    r = conformance.check_video(clip, "9:16")
    assert r.off == ["shape"] and r.refused == "320x180"
    assert r.detail("b") == "b; video was 320x180, not 9:16: wrong shape, no take logged"


def test_wrong_length_is_recorded_and_never_refused(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=2.0)
    r = conformance.check_video(clip, "9:16", 5)
    assert r.off == ["length"] and r.refused is None and r.detail("b") == "b"
    assert conformance.check_video(clip, "9:16", 2.3).off == []  # within the tolerance


def test_unreadable_is_refused_unless_lenient(tmp_path, monkeypatch, capsys):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    r = conformance.check_video(bad, "9:16", 2)
    assert r.off == ["unreadable"] and r.refused == "unreadable" and r.got == {}
    monkeypatch.setattr(media, "clip_size", lambda c: (_ for _ in ()).throw(conformance.ProjectError("no ffprobe")))
    lenient = conformance.check_video(bad, "9:16", lenient=True)
    assert lenient.off == [] and "no ffprobe" in capsys.readouterr().out


def test_image_shape_is_recorded_not_refused():
    ok = conformance.check_image(1152, 2048, "9:16")
    off = conformance.check_image(2048, 2048, "9:16")
    assert ok.off == [] and off.off == ["shape"] and off.refused is None
    assert off.fields("image", "m")["got"] == {"size": "2048x2048"}


def test_image_shape_allows_the_native_sizes_check_frame_accepts():
    for size, aspect in [((572, 1024), "9:16"), ((768, 1376), "9:16"), ((1376, 768), "16:9")]:
        assert conformance.check_image(*size, aspect).off == []
    assert conformance.check_image(1024, 1024, "9:16").off == ["shape"]
