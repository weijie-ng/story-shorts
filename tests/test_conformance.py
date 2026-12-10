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
        "task": "frames", "model": "m", "res": "360p", "asked": {"aspect": "9:16", "seconds": 2, "fps": 24},
        "got": {"size": "180x320", "seconds": r.got["seconds"], "fps": 24.0}, "off": []}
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


def test_every_task_declares_every_property():
    """A new task or property must say whether the request can set it, so it cannot skip being judged."""
    for task in conformance.TASKS:
        assert set(conformance.SETTABLE[task]) == set(conformance.PROPS), task
    assert set(conformance.SETTABLE) == set(conformance.TASKS)
    for task in conformance.TASKS:
        for prop in conformance.PROPS:
            assert isinstance(conformance.settable(task, prop), bool)
            assert conformance.retry_note(task, prop)


def test_only_the_shape_refuses():
    assert [k for k, p in conformance.PROPS.items() if p.refuse] == ["shape"]


def test_frame_rate_off_is_recorded_not_refused(tmp_path):
    slow = make_clip(tmp_path / "s.mp4", seconds=2.0, fps=12)
    r = conformance.check_video(slow, "9:16", 2)
    assert r.off == ["fps"] and r.refused is None and r.got["fps"] == 12.0 and r.asked["fps"] == 24
    near = make_clip(tmp_path / "n.mp4", seconds=2.0, fps=24)
    assert conformance.check_video(near, "9:16", 2).off == []


def test_frame_rate_tolerance_leaves_a_variable_rate_average_alone(monkeypatch, tmp_path):
    clip = make_clip(tmp_path / "a.mp4")
    monkeypatch.setattr(media, "clip_fps", lambda c: 23.82)
    assert conformance.check_video(clip, "9:16").off == []
    monkeypatch.setattr(media, "clip_fps", lambda c: 23.4)
    assert conformance.check_video(clip, "9:16").off == ["fps"]


def test_wanted_sound_that_is_missing_is_off_and_never_refused(tmp_path):
    silent = make_clip(tmp_path / "s.mp4", audio=False)
    r = conformance.check_video(silent, "9:16", 2, audio=True)
    assert r.off == ["audio"] and r.refused is None and r.got["audio"] is False and r.asked["audio"] is True
    assert conformance.check_video(silent, "9:16", 2, audio=False).off == []


def test_unwanted_sound_is_off_only_when_the_request_could_set_it(tmp_path):
    from story_shorts import video_models

    loud = make_clip(tmp_path / "l.mp4")
    assert conformance.check_video(loud, "9:16", audio=False, task="frames", model=video_models.HAPPYWAN).off == ["audio"]
    assert conformance.check_video(loud, "9:16", audio=False, task="frames", model=video_models.OMNI).off == []
    assert conformance.check_video(loud, "9:16", audio=False, task="restyle", model=video_models.OMNI).off == []
    assert conformance.check_video(loud, "9:16", audio=False).off == []


def test_a_call_that_names_no_sound_asks_nothing_about_it(tmp_path):
    silent = make_clip(tmp_path / "s.mp4", audio=False)
    r = conformance.check_video(silent, "9:16", 2)
    assert r.off == [] and "audio" not in r.asked and "audio" not in r.got


def test_lenient_asks_neither_frame_rate_nor_sound(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", fps=12)
    r = conformance.check_video(clip, "9:16", lenient=True, audio=True)
    assert r.off == []
    assert set(r.asked) == {"aspect"}


def test_a_probe_that_fails_for_frame_rate_alone_is_not_unreadable(monkeypatch, tmp_path):
    clip = make_clip(tmp_path / "a.mp4")
    monkeypatch.setattr(media, "clip_fps", lambda c: (_ for _ in ()).throw(conformance.ProjectError("odd")))
    r = conformance.check_video(clip, "9:16", 2)
    assert r.off == [] and "fps" not in r.got and r.refused is None


def test_retry_note_follows_the_table():
    assert "by chance" in conformance.retry_note("edit", "shape")
    assert "do not retry" in conformance.retry_note("frames", "shape")
    for task in conformance.TASKS:
        assert "never refused or retried" in conformance.retry_note(task, "fps")
        assert "recorded only" in conformance.retry_note(task, "audio")


def _record(px_source="measured on 3 images", sizes_px=None):
    from story_shorts import model_table
    return model_table.ImageModel("gemini-images", "K", "F", 14, ("9:16",), {"2K": 0.07},
                                  sizes_px={"2K": {"9:16": ((1536, 2752),)}} if sizes_px is None else sizes_px,
                                  px_source=px_source)


def test_an_image_size_in_the_records_list_is_not_off_and_one_a_few_pixels_away_is_not_either():
    for w, h in ((1536, 2752), (1538, 2750), (1534, 2754)):
        r = conformance.check_image(w, h, "9:16", _record(), "2K")
        assert r.off == [] and r.asked["expected_px"] == ["1536x2752"] and r.asked["size"] == "2K"
    assert conformance.check_image(1536, 2752, "9:16", _record(), "2K").fields("image", "m", "2K")["asked"]["size"] == "2K"


def test_an_image_size_outside_the_list_is_off_size_and_never_refused():
    r = conformance.check_image(1530, 2720, "9:16", _record(), "2K")
    assert r.off == ["size"] and r.refused is None and r.refuse is False
    assert conformance.check_image(1536, 2757, "9:16", _record(), "2K").off == ["size"]  # one side past the slack
    import json
    assert json.loads(json.dumps(r.fields("image", "m", "2K")))["off"] == ["size"]


def test_a_size_the_record_lists_nothing_for_is_not_known_and_not_judged():
    r = conformance.check_image(768, 1376, "9:16", _record(), "1K")
    assert r.off == [] and r.got["size_known"] is False


def test_a_miss_against_an_unverified_list_is_a_note_not_off():
    r = conformance.check_image(1530, 2720, "9:16", _record("unverified"), "2K")
    assert r.off == [] and r.got["size_unverified"] is True


def test_a_record_with_no_list_and_a_name_with_no_record_keep_the_shape_only_check():
    from story_shorts import model_table
    for rec in (_record(sizes_px={}), model_table.image_model("some-unknown-image-model"), None):
        r = conformance.check_image(100, 177, "9:16", rec, "2K")
        assert r.off == [] and r.asked == {"aspect": "9:16"} and "size_known" not in r.got


def test_a_wrong_shape_is_still_off_shape_with_a_list():
    assert conformance.check_image(1536, 1536, "9:16", _record(), "2K").off == ["shape", "size"]


def test_a_video_is_judged_against_the_records_list_when_it_has_one(tmp_path):
    from dataclasses import replace
    clip = make_clip(tmp_path / "a.mp4", seconds=2.0, size=(180, 320))
    rec = replace(video_models_omni(), sizes_px={"360p": {"9:16": ((360, 640),)}}, px_source="measured on 3 videos")
    r = conformance.check_video(clip, "9:16", 2, res="360p", model=rec)
    assert r.off == ["size"] and r.refused is None and r.asked["expected_px"] == ["360x640"]
    assert conformance.check_video(clip, "9:16", 2, res="720p", model=rec).got["size_known"] is False
    assert "size" not in conformance.check_video(clip, "9:16", 2, res="360p", model=video_models_omni()).asked


def video_models_omni():
    from story_shorts import model_table
    return model_table.OMNI


def test_the_size_miss_advice_names_the_probe_of_the_route_and_says_do_not_retry():
    for task in conformance.TASKS:
        for prop in conformance.PROPS:
            assert conformance.retry_note(task, prop)
    assert "do not retry" in conformance.retry_note("image", "size")
    assert conformance.probe_command("image") in conformance.retry_note("image", "size")


def test_only_a_refused_property_the_request_cannot_set_is_retried():
    for task in conformance.TASKS:
        for prop in conformance.PROPS:
            expect = task in ("restyle", "edit") and prop == "shape"
            assert conformance.can_retry(task, prop) is expect, (task, prop)
    assert "--retry-shape" in conformance.retry_note("restyle")
    assert "do not retry" in conformance.retry_refusal("frames")
