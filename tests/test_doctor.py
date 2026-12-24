import shutil
import sys
from pathlib import Path

from story_shorts.cli import main
from story_shorts.doctor import run_checks


def test_doctor_missing_ffmpeg(film, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n: None if n == "ffmpeg" else "/x/" + n)
    c = {c.name: c for c in run_checks(film)}["ffmpeg"]
    assert not c.ok and "install ffmpeg" in c.fix


def test_doctor_outside_project_runs_machine_checks_only():
    names = [c.name for c in run_checks(None)]
    assert "ffmpeg" in names and "GEMINI_API_KEY" not in names


def test_doctor_cli_exit_code(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    monkeypatch.setattr(shutil, "which", lambda n: None if n == "ffmpeg" else "/x/" + n)
    assert main(["doctor"]) == 1
    assert "✗ ffmpeg" in capsys.readouterr().out


def test_doctor_cli_outside_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda n: "/x/" + n)
    main(["doctor"])
    assert "✓ ffmpeg" in capsys.readouterr().out


def test_doctor_checks_uv(film, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n: None if n == "uv" else "/x/" + n)
    c = {c.name: c for c in run_checks(film)}["uv"]
    assert not c.ok and "docs.astral.sh/uv" in c.fix
    monkeypatch.setattr(shutil, "which", lambda n: "/x/" + n)
    assert {c.name: c for c in run_checks(None)}["uv"].ok


def test_doctor_python_line_names_the_interpreter(capsys, tmp_path, monkeypatch):
    names = [c.name for c in run_checks(None)]
    assert any(n.startswith("python >= 3.10") and sys.executable in n for n in names)
    monkeypatch.chdir(tmp_path)
    main(["doctor"])
    assert f"✓ python >= 3.10 ({sys.executable})" in capsys.readouterr().out


# ---------------------------------------------------------------- doctor --live

import pytest

from conftest import spend_lines
from fakes import FakeImages, FakeTts, FakeVideo
from story_shorts import conformance, doctor


@pytest.fixture
def machine_ok(monkeypatch):
    """Every tool found, so the basics pass wherever the tests run."""
    real = shutil.which
    monkeypatch.setattr(doctor.shutil, "which", lambda n: real(n) or "/x/" + n)


def _fake_backends(monkeypatch, video, tts, images=None):
    monkeypatch.setattr("story_shorts.backends.video_backend_for", lambda cfg, root: video)
    monkeypatch.setattr("story_shorts.backends.tts_backend_for", lambda cfg, root: tts)
    monkeypatch.setattr("story_shorts.backends.image_backend_for", lambda model, root: images or FakeImages())


def _live(film, route=None, **backends):
    """doctor.live_probes with a good fake behind every route the test does not name; {route: Check} of the routes run."""
    backends.setdefault("restyle", FakeVideo(size=(360, 640)))
    backends.setdefault("frames", FakeVideo(size=(360, 640)))
    backends.setdefault("image", FakeImages())
    backends.setdefault("tts", FakeTts())
    routes = [route] if route else doctor.film_routes(film)
    return dict(zip(routes, doctor.live_probes(film, route=route, **backends)))


def _shots(film, *shots, defaults=None):
    """Write 05_prompts/shots.json with `shots` (dicts; an id is added)."""
    import json

    spec = {"defaults": defaults or {}, "shots": [{"id": f"S{i + 1:02d}", **s} for i, s in enumerate(shots)]}
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")


def test_plain_doctor_calls_no_backend(film, monkeypatch):
    video, tts = FakeVideo(), FakeTts()
    _fake_backends(monkeypatch, video, tts)
    monkeypatch.chdir(film)
    main(["doctor"])
    run_checks(film)
    assert video.calls == [] and tts.calls == []
    assert spend_lines(film) == []


def test_live_with_fakes_passes_and_writes_a_spend_line_per_route(film):
    restyle, frames, images, tts = FakeVideo(size=(360, 640)), FakeVideo(size=(360, 640)), FakeImages(), FakeTts()
    by = _live(film, restyle=restyle, frames=frames, image=images, tts=tts)
    assert list(by) == ["restyle", "frames", "image", "tts"]  # a film with no shots yet could use any route
    assert all(c.ok for c in by.values()), [(c.name, c.fix) for c in by.values()]
    assert "gemini-3.8-flash-tts" in by["tts"].name
    assert restyle.calls[0]["res"] == "360p" and "edit" in restyle.calls[0]
    assert frames.calls[0]["res"] == "360p" and "edit" not in frames.calls[0] and len(frames.calls[0]["images"]) == 1
    assert images.calls[0].refs == [] and "square" in images.calls[0].prompt
    assert tts.calls[0]["voice"] == "Sulafat"
    lines = spend_lines(film)
    assert [l["command"] for l in lines] == ["doctor"] * 4
    assert round(sum(l["usd"] for l in lines), 3) == 0.407


def test_live_probe_files_stay_out_of_the_film(film):
    before = {p for p in film.rglob("*") if p.is_file()}
    restyle, tts = FakeVideo(size=(360, 640)), FakeTts()
    _live(film, restyle=restyle, tts=tts)
    new = {p.name for p in film.rglob("*") if p.is_file()} - {p.name for p in before}
    assert new <= {"spend.jsonl", "spend.lock"}
    assert not restyle.calls[0]["clip"].exists() and not tts.calls[0]["out"].exists()


def test_live_wrong_shape_fails_the_restyle_line_with_the_size(film):
    by = _live(film, restyle=FakeVideo(size=(640, 360)))
    assert not by["restyle"].ok and "640x360" in by["restyle"].fix and "9:16" in by["restyle"].fix
    assert "may have changed" not in by["restyle"].fix and "does not show a change" in by["restyle"].fix
    assert by["tts"].ok
    assert len(spend_lines(film)) == 4  # money first: the wrong-shape video was paid for


def test_live_failed_edit_fails_the_restyle_line(film):
    by = _live(film, restyle=FakeVideo(fail=True))
    assert not by["restyle"].ok and "may have changed" in by["restyle"].fix


def test_live_tts_error_fails_the_tts_line_with_the_error(film):
    class Boom(FakeTts):
        def speak(self, *a):
            raise RuntimeError("400 bad speech_config")

    by = _live(film, tts=Boom())
    assert by["restyle"].ok and not by["tts"].ok
    assert "400 bad speech_config" in by["tts"].fix and "may have changed" in by["tts"].fix


def test_live_tts_backend_error_keeps_the_changed_hint(film):
    from story_shorts.project import ProjectError

    class Boom(FakeTts):
        def speak(self, *a):
            raise ProjectError("x could not complete the request (Interactions API): 400")

    assert "may have changed" in _live(film, tts=Boom())["tts"].fix


def test_live_omni_spend_line_carries_the_request_shape(film):
    _live(film, route="restyle")
    assert "edit task, uploaded clip" in spend_lines(film)[0]["detail"]


def test_live_gflow_skips_the_restyle_and_frames_probes(film):
    cfg = film / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('backend = "api"', 'backend = "gflow"'), encoding="utf-8")
    video = FakeVideo()
    by = _live(film, restyle=video, frames=video)
    assert video.calls == []
    assert by["restyle"].ok and "does not apply" in by["restyle"].name
    assert by["frames"].ok and "frames probe does not apply" in by["frames"].name
    assert len(spend_lines(film)) == 2  # the image and TTS probes
    assert "edit probe" not in doctor.live_estimate(film) and "frames probe" not in doctor.live_estimate(film)


# ---------------------------------------------------------------- one probe for each route the film uses

def test_a_film_with_only_frames_shots_probes_frames_image_and_tts(film):
    _shots(film, {"route": "frames"}, {"route": "frames"})
    restyle = FakeVideo(size=(360, 640))
    by = _live(film, restyle=restyle)
    assert list(by) == ["frames", "image", "tts"] and restyle.calls == []
    assert len(spend_lines(film)) == 3


def test_a_film_with_only_blender_shots_probes_restyle_image_and_tts(film):
    _shots(film, {}, {"route": "blender"})  # the default route is blender
    frames = FakeVideo(size=(360, 640))
    by = _live(film, frames=frames)
    assert list(by) == ["restyle", "image", "tts"] and frames.calls == []


def test_a_grouped_shot_is_a_frames_shot_and_a_default_route_applies(film):
    _shots(film, {"group": "G01"}, {"group": "G01"}, defaults={"route": "blender"})
    assert doctor.film_routes(film) == ["frames", "image", "tts"]
    _shots(film, {}, {}, defaults={"route": "frames"})
    assert doctor.film_routes(film) == ["frames", "image", "tts"]


def test_a_film_with_both_routes_probes_all_four(film):
    _shots(film, {"route": "frames"}, {})
    assert doctor.film_routes(film) == ["restyle", "frames", "image", "tts"]


@pytest.mark.parametrize("route", [["x"], {"a": 1}, 3, None])
def test_a_route_that_is_not_text_is_the_prompts_checks_to_refuse_not_a_crash(film, route):
    _shots(film, {"route": route}, {"route": "frames"})
    assert doctor.film_routes(film) == ["frames", "image", "tts"]


def test_a_new_probe_row_is_run_listed_and_always_used_by_its_own_declaration(film, monkeypatch):
    """A fifth route joins by one row: live_probes runs it with its injected backend, --route and the help name it, and
    `always` decides whether every film uses it."""
    ran = []
    row = doctor.Probe(lambda root, cfg, backend, tmp: ran.append(backend) or doctor.Check("extra", True, ""),
                       lambda cfg: None, "an extra call", always=True)
    monkeypatch.setitem(doctor.PROBES, "extra", row)
    _shots(film, {})
    assert doctor.film_routes(film) == ["restyle", "image", "tts", "extra"]
    (check,) = doctor.live_probes(film, route="extra", extra="backend")
    assert check.ok and ran == ["backend"]
    with pytest.raises(TypeError, match="no route 'nope'"):
        doctor.live_probes(film, nope=1)
    import argparse

    sub = argparse.ArgumentParser().add_subparsers()
    doctor.register(sub)
    helps = {a.dest: a.help for p in sub.choices.values() for a in p._actions}
    assert "extra: an extra call" in helps["route"]
    for r in doctor.PROBES:
        assert f"{r}: " in helps["route"]


@pytest.mark.parametrize("text", [None, "{not json", '{"shots": "x"}', '{"shots": []}', "[]", '{"shots": ["S01"]}', '{"shots": [5, null]}'])
def test_a_film_with_no_readable_shots_probes_every_route(film, text):
    if text is not None:
        (film / "05_prompts").mkdir(exist_ok=True)
        (film / "05_prompts" / "shots.json").write_text(text, encoding="utf-8")
    assert doctor.film_routes(film) == list(doctor.PROBES)


def test_route_probes_one_route_of_an_omni_film(film):
    frames, restyle = FakeVideo(size=(360, 640)), FakeVideo()
    by = _live(film, route="frames", frames=frames, restyle=restyle)
    assert list(by) == ["frames"] and by["frames"].ok and restyle.calls == []
    assert by["frames"].name == "omni frames (gemini-omni-1.2-flash, 3 s at 360p)"
    assert frames.calls[0]["duration"] == 3 and len(spend_lines(film)) == 1
    assert "edit" not in frames.calls[0]


def test_route_probes_one_route_of_a_happywan_film(film):
    _hw_film(film)
    hw = FakeVideo(size=(480, 854))
    by = _live(film, route="frames", frames=hw)
    assert by["frames"].ok and by["frames"].name == "happywan frames (alibaba/happywan, 2 s at 480p)"
    assert hw.calls[0]["duration"] == 2
    assert [l["item"] for l in spend_lines(film)] == ["happywan-probe_480p"]


def test_a_route_a_film_does_not_use_can_still_be_probed(film):
    _shots(film, {"route": "frames"})
    assert list(_live(film, route="restyle")) == ["restyle"]


def test_an_unknown_route_is_refused_with_the_known_ones(film):
    from story_shorts.project import ProjectError

    with pytest.raises(ProjectError, match="restyle, frames, image, tts"):
        doctor.live_probes(film, route="nope")
    with pytest.raises(ProjectError, match="restyle, frames, image, tts"):
        doctor.live_estimate(film, "nope")


def test_the_dry_run_and_the_real_run_list_the_same_routes(film):
    for shots in ([], [{"route": "frames"}], [{}], [{"route": "frames"}, {}]):
        _shots(film, *shots)
        for route in (None, "frames", "image"):
            estimate = doctor.live_estimate(film, route)
            by = _live(film, route)
            assert estimate.count("probe") == len(by), (shots, route, estimate)
            assert estimate.count("\n  ") == len(by)  # one line per probe


def test_the_frames_probe_on_an_omni_film_is_a_generation_not_an_edit(film):
    assert "omni frames probe, 3 s at 360p (gemini-omni-1.2-flash): US$0.07" in doctor.live_estimate(film, "frames")
    assert "omni edit probe, 3 s at 360p (gemini-omni-1.2-flash): US$0.11" in doctor.live_estimate(film, "restyle")


# ---------------------------------------------------------------- the image probe

def test_the_image_probe_makes_one_image_at_the_size_its_record_lists_pixels_for(film):
    images = FakeImages()
    by = _live(film, route="image", image=images)
    assert by["image"].ok and by["image"].name == "image (gemini-nano-banana-3, 2K)"
    (call,) = images.calls
    assert call.model == "gemini-nano-banana-3"
    (line,) = spend_lines(film)
    assert line["item"] == "image-probe" and line["usd"] == 0.13 and "90x160" in line["detail"]
    assert "image probe, one 2K image (gemini-nano-banana-3): US$0.07" in doctor.live_estimate(film, "image")


def test_the_image_probe_size_is_the_cheapest_one_with_a_pixel_list_else_the_cheapest(monkeypatch):
    import dataclasses

    from story_shorts import model_table

    rec = model_table.IMAGE_MODELS["gemini-nano-banana-3"]
    assert doctor.image_probe_size("gemini-nano-banana-3") == "2K"  # the one size the record lists pixels for
    both = dataclasses.replace(rec, sizes_px={"4K": {"9:16": ((1, 2),)}, "2K": {"9:16": ((3, 4),)}})
    monkeypatch.setitem(model_table.IMAGE_MODELS, "acme/both", both)
    assert doctor.image_probe_size("acme/both") == "2K"
    monkeypatch.setitem(model_table.IMAGE_MODELS, "acme/none", dataclasses.replace(rec, sizes_px={}))
    assert doctor.image_probe_size("acme/none") == "1K"  # no pixel list: the cheapest priced size
    assert doctor.image_probe_size("an-unknown-model") == "1K"


def test_the_image_probe_fails_on_a_wrong_shape_but_keeps_the_spend_line(film):
    class Wide(FakeImages):
        def generate(self, *a):
            import io

            from PIL import Image

            super().generate(*a)
            buf = io.BytesIO()
            Image.new("RGB", (160, 90)).save(buf, "PNG")
            return buf.getvalue(), 0.13

    by = _live(film, route="image", image=Wide())
    assert not by["image"].ok and "160x90" in by["image"].fix and "9:16" in by["image"].fix
    assert len(spend_lines(film)) == 1


def test_the_image_probe_fails_on_a_result_that_is_not_an_image_and_keeps_the_spend_line(film):
    class Junk(FakeImages):
        def generate(self, *a):
            return b"not an image", 0.13

    by = _live(film, route="image", image=Junk())
    assert not by["image"].ok and "not a readable image" in by["image"].fix
    assert "billed" in spend_lines(film)[0]["detail"]


def test_the_image_probe_fails_on_a_refused_call_and_writes_no_spend_line(film):
    by = _live(film, route="image", image=FakeImages(fail_on=["square"]))
    assert not by["image"].ok and "fake failure" in by["image"].fix and "may have changed" in by["image"].fix
    assert spend_lines(film) == []


def test_the_image_probe_of_a_model_with_no_record_uses_1k_and_the_flat_price(film):
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nimage = "plain-name"\n', encoding="utf-8")
    assert _live(film, route="image")["image"].name == "image (plain-name, 1K)"


def test_live_dry_run_prints_the_estimate_and_calls_nothing(film, machine_ok, monkeypatch, capsys):
    video, tts = FakeVideo(), FakeTts()
    images = FakeImages()
    _fake_backends(monkeypatch, video, tts, images)
    monkeypatch.chdir(film)
    main(["doctor", "--live", "--dry-run"])
    out = capsys.readouterr().out
    assert "Estimate (not a quote)" in out and "gemini-3.8-flash-tts" in out and "360p" in out
    assert "image probe" in out and "frames probe" in out and "edit probe" in out
    assert video.calls == [] and tts.calls == [] and images.calls == [] and spend_lines(film) == []


def test_live_dry_run_with_route_lists_only_that_route(film, machine_ok, monkeypatch, capsys):
    monkeypatch.chdir(film)
    main(["doctor", "--live", "--dry-run", "--route", "image"])
    out = capsys.readouterr().out
    assert "image probe" in out and "tts probe" not in out and "frames probe" not in out


def test_live_dry_run_with_a_missing_key_still_prints_the_estimate(film, machine_ok, monkeypatch, capsys):
    (film / ".env").unlink()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.chdir(film)
    main(["doctor", "--live", "--dry-run"])
    out = capsys.readouterr().out
    assert "Estimate (not a quote)" in out and "skipped" not in out


def test_live_unexpected_shape_check_error_keeps_the_spend_line(film, monkeypatch):
    def boom(*a, **k):
        raise OSError("probe vanished")

    monkeypatch.setattr("story_shorts.conformance.check_video", boom)
    by = _live(film)
    assert not by["restyle"].ok and "unreadable" in by["restyle"].fix
    assert not by["frames"].ok and "unreadable" in by["frames"].fix
    assert len(spend_lines(film)) == 4


# ---------------------------------------------------------------- doctor --live keeps to the budget cap

def _cap(film, usd):
    from test_budget import set_cap

    set_cap(film, usd)


def test_live_under_a_cap_every_probe_runs_and_writes_a_spend_line(film):
    _cap(film, 5)
    restyle, tts = FakeVideo(size=(360, 640)), FakeTts()
    by = _live(film, restyle=restyle, tts=tts)
    assert all(c.ok for c in by.values()), [(c.name, c.fix) for c in by.values()]
    assert len(restyle.calls) == 1 and len(tts.calls) == 1
    assert len(spend_lines(film)) == 4


def test_live_a_cap_that_fits_some_probes_refuses_the_rest_and_runs_the_cheap_one(film):
    # The restyle probe is estimated at US$0.108 and costs the fake US$0.138; the frames probe (US$0.069) and the image
    # probe (US$0.0532) then do not fit under 0.15, and the TTS line (US$0.003) does.
    _cap(film, 0.15)
    frames, images, tts = FakeVideo(size=(360, 640)), FakeImages(), FakeTts()
    by = _live(film, frames=frames, image=images, tts=tts)
    assert by["restyle"].ok and frames.calls == [] and images.calls == []
    for route in ("frames", "image"):
        assert not by[route].ok and "budget cap is US$0.15" in by[route].fix and "Nothing was paid" in by[route].fix
    assert by["tts"].ok and len(tts.calls) == 1
    assert len(spend_lines(film)) == 2


def test_live_a_cap_the_first_probe_does_not_fit_under_refuses_it_and_the_tts_probe_still_runs(film):
    _cap(film, 0.05)
    restyle, tts = FakeVideo(size=(360, 640)), FakeTts()
    by = _live(film, restyle=restyle, tts=tts)
    assert restyle.calls == []
    assert not by["restyle"].ok and "budget cap is US$0.05" in by["restyle"].fix and "Nothing was paid" in by["restyle"].fix
    assert by["tts"].ok and len(tts.calls) == 1
    assert len(spend_lines(film)) == 1


def test_live_a_cap_no_probe_fits_under_fails_every_line(film):
    _cap(film, 0.001)
    video, tts, images = FakeVideo(), FakeTts(), FakeImages()
    by = _live(film, restyle=video, frames=video, image=images, tts=tts)
    assert video.calls == [] and tts.calls == [] and images.calls == []
    assert [c.ok for c in by.values()] == [False] * 4
    assert all("budget cap" in c.fix for c in by.values())
    assert spend_lines(film) == []


def test_live_dry_run_shows_the_cap_line(film, machine_ok, monkeypatch, capsys):
    _cap(film, 5)
    monkeypatch.chdir(film)
    main(["doctor", "--live", "--dry-run"])
    assert "cap" in capsys.readouterr().out.lower().split("total", 1)[1]


def test_live_dry_run_without_a_cap_shows_no_cap_line(film, machine_ok, monkeypatch, capsys):
    monkeypatch.chdir(film)
    main(["doctor", "--live", "--dry-run"])
    assert "cap" not in capsys.readouterr().out.lower().split("total", 1)[1]


def test_live_an_edit_that_raises_after_it_was_billed_records_the_billed_failure(film, capsys):
    class Raises(FakeVideo):
        def edit(self, *a, **k):
            self.billed, self.last_id = 0.108, "int-9"
            raise RuntimeError("connection dropped")

    by = _live(film, route="restyle", restyle=Raises())
    out = capsys.readouterr().out
    assert not by["restyle"].ok and "connection dropped" in by["restyle"].fix
    assert "--recover" not in out and "story-shorts shot omni-edit-probe" not in out
    assert "billed" in by["restyle"].fix and "int-9" in by["restyle"].fix
    first = spend_lines(film)[0]
    assert round(first["usd"], 3) == 0.108 and "int-9" in str(first)


def test_live_a_billed_probe_with_no_video_prints_no_recover_command(film, capsys):
    class NoVideo(FakeVideo):
        def edit(self, *a, **k):
            self.billed, self.last_id = 0.108, "int-9"
            return None

    by = _live(film, route="restyle", restyle=NoVideo())
    out = capsys.readouterr().out
    assert not by["restyle"].ok
    assert "story-shorts shot omni-edit-probe" not in out and "--recover" not in out
    assert "billed" in by["restyle"].fix and "int-9" in by["restyle"].fix and "0.108" in by["restyle"].fix
    first = spend_lines(film)[0]
    assert round(first["usd"], 3) == 0.108 and "int-9" in str(first)


def test_a_wrong_shape_frames_probe_fails_its_line_on_an_omni_film(film):
    by = _live(film, frames=FakeVideo(size=(640, 360)))
    assert not by["frames"].ok and "640x360" in by["frames"].fix
    assert by["restyle"].ok and by["image"].ok and by["tts"].ok


def test_dry_run_without_live_is_an_error(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["doctor", "--dry-run"]) != 0
    assert "--live" in capsys.readouterr().err
    assert main(["doctor", "--dry-run", "--route", "restyle"]) != 0
    assert "`story-shorts doctor --live --dry-run --route restyle`" in capsys.readouterr().err


def test_route_without_live_is_an_error(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["doctor", "--route", "frames"]) != 0
    assert "--live" in capsys.readouterr().err


def test_an_unknown_route_on_the_command_line_is_refused(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    with pytest.raises(SystemExit):
        main(["doctor", "--live", "--route", "nope"])
    assert "restyle" in capsys.readouterr().err


def test_live_cli_runs_the_probes_of_the_routes_the_film_uses(film, machine_ok, monkeypatch, capsys):
    video, tts, images = FakeVideo(size=(360, 640)), FakeTts(), FakeImages()
    _fake_backends(monkeypatch, video, tts, images)
    _shots(film, {"route": "frames"})
    monkeypatch.chdir(film)
    main(["doctor", "--live"])
    out = capsys.readouterr().out
    assert "✓ omni frames" in out and "✓ image" in out and "✓ tts" in out and "omni edit" not in out
    assert len(video.calls) == 1 and len(tts.calls) == 1 and len(images.calls) == 1


def test_live_cli_route_probes_one_route(film, machine_ok, monkeypatch, capsys):
    video, tts, images = FakeVideo(size=(360, 640)), FakeTts(), FakeImages()
    _fake_backends(monkeypatch, video, tts, images)
    monkeypatch.chdir(film)
    main(["doctor", "--live", "--route", "restyle"])
    out = capsys.readouterr().out
    assert "✓ omni edit" in out and "tts" not in out.split("omni edit")[1].split("\n")[0]
    assert "edit" in video.calls[0] and len(video.calls) == 1 and tts.calls == [] and images.calls == []


# ---------------------------------------------------------------- the routes are one declared table

def test_every_task_has_a_route_and_every_route_a_probe():
    assert set(conformance.TASK_ROUTE) == set(conformance.TASKS)
    for task, route in conformance.TASK_ROUTE.items():
        assert route in doctor.PROBES, f"task {task!r} runs on route {route!r}, which doctor has no probe for"
        assert route in conformance.probe_command(task)
    for route, probe in doctor.PROBES.items():
        assert callable(probe.run) and callable(probe.estimate) and probe.what, route


def test_every_route_a_shot_can_take_names_a_probe():
    from story_shorts import video_models

    # the driver route has no paid probe: its take needs the driver video on a public URL
    assert set(video_models.ROUTE_ROLE.values()) - {"driver"} <= set(doctor.PROBES)


def test_the_retry_advice_of_a_frames_or_image_miss_names_its_own_probe():
    assert "doctor --live --route frames" in conformance.retry_note("frames")
    assert "doctor --live --route image" in conformance.retry_note("image")
    assert "doctor --live" not in conformance.retry_note("edit") and "by chance" in conformance.retry_note("restyle")


def test_live_missing_key_skips_the_probes(film, machine_ok, monkeypatch, capsys):
    (film / ".env").unlink()
    video, tts = FakeVideo(), FakeTts()
    _fake_backends(monkeypatch, video, tts)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.chdir(film)
    code = main(["doctor", "--live"])
    out = capsys.readouterr().out
    assert code == 1 and "live checks skipped: fix GEMINI_API_KEY first" in out
    assert "✗ GEMINI_API_KEY: add GEMINI_API_KEY" in out
    assert video.calls == [] and tts.calls == []


def test_live_outside_a_film_skips_the_probes(tmp_path, monkeypatch, capsys):
    # Every machine check passes, so exit 1 can only come from the skipped probes, on any machine.
    monkeypatch.setattr(doctor, "run_checks", lambda root: [doctor.Check("ffmpeg", True, "")])
    monkeypatch.chdir(tmp_path)
    assert main(["doctor", "--live"]) == 1  # no probe ran: not a pass
    out = capsys.readouterr().out
    assert "live checks skipped: this is not a film folder" in out
    assert "✓ ffmpeg" in out  # the machine checks are still printed


def test_live_missing_ffmpeg_skips_the_probes(film, monkeypatch, capsys):
    monkeypatch.setattr(shutil, "which", lambda n: None if n == "ffmpeg" else "/x/" + n)
    monkeypatch.chdir(film)
    assert main(["doctor", "--live"]) == 1
    assert "live checks skipped" in capsys.readouterr().out


def _stage_check(film):
    (c,) = [c for c in doctor.run_checks(film) if c.name.startswith("stage table matches")]
    return c

def test_a_current_table_with_one_unreadable_status_shows_the_real_error_not_the_older_table_message(film):
    p = film / "production.md"
    text = p.read_text(encoding="utf-8")
    assert "| 3 | Script | | todo |" in text
    p.write_text(text.replace("| 3 | Script | | todo |", "| 3 | Script | | done |"), encoding="utf-8")
    c = _stage_check(film)
    assert not c.ok
    assert "stage 3 Script has unknown status 'done'; use one of: todo, doing, approved" in c.fix
    assert "older story-shorts" not in c.fix


def test_a_really_older_table_still_gets_the_older_table_message(film):
    from story_shorts.status import OLD_TABLE

    old = ["Setup", "Brief", "Look and voice lock", "Script", "Shot list", "References",
           "Locations and floor plans", "Storyboard panels", "Start and end frames", "Prompts", "Takes",
           "Rough cut", "Assemble and export"]
    rows = "\n".join(f"| {i} | {n} | | {'done' if i == 2 else 'todo'} | | |" for i, n in enumerate(old))
    p = film / "production.md"
    head = p.read_text(encoding="utf-8").split("| # | Stage")[0]
    p.write_text(head + "| # | Stage | Location | Status | Date | Notes |\n|---|---|---|---|---|---|\n" + rows + "\n",
                 encoding="utf-8")
    c = _stage_check(film)
    assert not c.ok and c.fix == OLD_TABLE  # also with a bad word in an older table


def test_a_current_table_with_a_row_of_seven_cells_shows_the_real_error(film):
    p = film / "production.md"
    text = p.read_text(encoding="utf-8")
    row = "| 3 | Script | | todo | | |"
    assert row in text
    p.write_text(text.replace(row, row + " extra |"), encoding="utf-8")
    line = [x for x in p.read_text(encoding="utf-8").splitlines() if x.startswith("| 3 |")][0]
    assert len(line.strip().strip("|").split("|")) == 7
    c = _stage_check(film)
    assert not c.ok
    assert c.fix == "production.md: could not read the stage table"
    assert "older story-shorts" not in c.fix


def test_a_missing_production_md_shows_the_real_error_not_the_older_table_message(film):
    (film / "production.md").unlink()
    c = _stage_check(film)
    assert not c.ok and c.fix == "production.md not found"


def _unreadable(film, monkeypatch, how):
    if how == "denied":
        real = Path.read_text

        def deny(self, *a, **k):
            if self.name == "production.md":
                raise PermissionError(13, "Permission denied")
            return real(self, *a, **k)

        monkeypatch.setattr(Path, "read_text", deny)
        return "Permission denied"
    (film / "production.md").write_bytes(b"# Film\n\xff\xfe\x80 not utf-8\n")
    return "utf-8"


@pytest.mark.parametrize("how", ["denied", "binary"])
def test_an_unreadable_production_md_keeps_every_doctor_line_and_shows_the_message(film, monkeypatch, capsys, how):
    expected = _unreadable(film, monkeypatch, how)
    monkeypatch.chdir(film)
    main(["doctor"])
    out = capsys.readouterr().out
    assert "production.md could not be read (" in out and expected in out
    assert "ffmpeg" in out and "folder names match" in out
    assert "Traceback" not in out


@pytest.mark.parametrize("how", ["denied", "binary"])
def test_status_with_an_unreadable_production_md_gives_the_message_and_no_traceback(film, monkeypatch, capsys, how):
    expected = _unreadable(film, monkeypatch, how)
    monkeypatch.chdir(film)
    assert main(["status"]) == 2
    err = capsys.readouterr().err
    assert "production.md could not be read (" in err and expected in err
    assert "Traceback" not in err


# ---------------------------------------------------------------- a film on HappyWan

from story_shorts.backends import ROLES_ONE
from test_shot import happywan_film


def _hw_film(film, model="alibaba/happywan"):
    happywan_film(film, model)
    return film


def test_live_happywan_film_probes_its_own_clip_the_restyle_edit_the_image_and_tts(film):
    _hw_film(film)
    omni, hw, tts, images = FakeVideo(size=(360, 640)), FakeVideo(size=(480, 854)), FakeTts(), FakeImages()
    by = _live(film, restyle=omni, frames=hw, tts=tts, image=images)
    assert all(c.ok for c in by.values()), [(c.name, c.fix) for c in by.values()]
    assert [c.name.split(" (")[0] for c in by.values()] == ["omni edit", "happywan frames", "image", "tts"]
    assert by["frames"].name == "happywan frames (alibaba/happywan, 2 s at 480p)"
    assert by["restyle"].name == "omni edit (gemini-omni-1.2-flash, 3 s at 360p)"
    (call,) = hw.calls
    assert call["res"] == "480p" and call["duration"] == 2 and call["roles"] == ROLES_ONE and len(call["images"]) == 1
    assert "edit" in omni.calls[0] and len(tts.calls) == 1 and len(images.calls) == 1
    assert [l["command"] for l in spend_lines(film)] == ["doctor"] * 4
    assert not call["images"][0].exists() and not call["out"].exists()  # the probe files are gone


def test_live_happywan_probe_frame_is_in_the_films_shape(film, monkeypatch):
    from PIL import Image

    _hw_film(film)
    sizes = []

    class Looks(FakeVideo):
        def generate(self, prompt, images, roles, res, duration, out, audio=True):
            with Image.open(images[0]) as im:
                sizes.append(im.size)
            return super().generate(prompt, images, roles, res, duration, out, audio)

    _live(film, route="frames", frames=Looks(size=(480, 854)))
    assert sizes == [(480, 854)]


def test_live_happywan_wrong_shape_fails_its_line(film):
    _hw_film(film)
    by = _live(film, frames=FakeVideo(size=(640, 360)))
    assert not by["frames"].ok and "640x360" in by["frames"].fix and "9:16" in by["frames"].fix
    assert by["restyle"].ok and by["image"].ok and by["tts"].ok
    assert len(spend_lines(film)) == 4  # money first


def test_live_happywan_failed_call_has_the_changed_hint(film):
    _hw_film(film)
    assert "may have changed" in _live(film, frames=FakeVideo(fail=True))["frames"].fix


def test_live_happywan_billed_failure_is_recorded_without_a_recover_hint(film, capsys):
    _hw_film(film)

    class Billed(FakeVideo):
        recoverable = False

        def generate(self, *a, **k):
            super().generate(*a, **k)
            self.billed, self.last_id = 0.1, "job-5"
            return None

    by = _live(film, route="frames", frames=Billed(fail=True))
    assert not by["frames"].ok and "billed" in by["frames"].fix and "job-5" in by["frames"].fix
    assert "--recover" not in capsys.readouterr().out
    first = spend_lines(film)[0]
    assert first["usd"] == pytest.approx(0.1) and "job-5" in str(first)


def test_live_estimate_has_the_happywan_frames_line_and_the_omni_edit_line(film):
    _hw_film(film)
    assert "happywan frames probe, 2 s at 480p (alibaba/happywan): US$0.10" in doctor.live_estimate(film)
    _hw_film(film, "alibaba/happywan-prime")
    out = doctor.live_estimate(film)
    assert "happywan frames probe, 2 s at 480p (alibaba/happywan-prime): US$0.14" in out
    assert "omni edit probe, 3 s at 360p (gemini-omni-1.2-flash)" in out
    assert "happywan" not in doctor.live_estimate(_omni_film(film))


def _omni_film(film):
    (film / "story-shorts.toml").write_text('title = "Test Film"\n', encoding="utf-8")
    return film


def test_openrouter_key_check_appears_only_for_a_slash_model(film):
    assert "OPENROUTER_API_KEY" not in [c.name for c in run_checks(film)]
    _hw_film(film)
    (c,) = [c for c in run_checks(film) if c.name == "OPENROUTER_API_KEY"]
    assert not c.ok and "add OPENROUTER_API_KEY=... to the project's .env file" in c.fix
    (film / ".env").write_text("GEMINI_API_KEY=k\nOPENROUTER_API_KEY=or\n", encoding="utf-8")
    (c,) = [c for c in run_checks(film) if c.name == "OPENROUTER_API_KEY"]
    assert c.ok
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nimage = "google/some-image"\n', encoding="utf-8")
    assert "OPENROUTER_API_KEY" in [c.name for c in run_checks(film)]


def test_live_missing_openrouter_key_skips_the_probes(film, machine_ok, monkeypatch, capsys):
    _hw_film(film)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    video, tts = FakeVideo(), FakeTts()
    _fake_backends(monkeypatch, video, tts)
    monkeypatch.chdir(film)
    assert main(["doctor", "--live"]) == 1
    out = capsys.readouterr().out
    assert "live checks skipped: fix OPENROUTER_API_KEY first" in out
    assert "✗ OPENROUTER_API_KEY: add OPENROUTER_API_KEY=... to the project's .env file" in out
    assert video.calls == [] and tts.calls == []


def test_live_omni_edit_probe_names_the_edit_model_on_a_happywan_film(film, monkeypatch):
    _hw_film(film)
    seen = []
    monkeypatch.setattr("story_shorts.backends.video_backend_for",
                        lambda cfg, root: (seen.append(cfg.models["video"]), FakeVideo(size=(360, 640)))[1])
    doctor.live_probes(film, route="restyle")
    assert seen == ["gemini-omni-1.2-flash"]


def test_live_gflow_with_a_slash_model_fails_the_happywan_line(film):
    _hw_film(film)
    cfg = film / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('title = "Test Film"', 'title = "Test Film"\nbackend = "gflow"'),
                   encoding="utf-8")
    hw = FakeVideo()
    by = _live(film, restyle=hw, frames=hw)
    assert not by["frames"].ok and "runs Omni only" in by["frames"].fix and hw.calls == []
    assert by["restyle"].ok and "does not apply" in by["restyle"].name
    assert len(spend_lines(film)) == 2  # the image and TTS probes only


def test_the_key_checks_follow_the_records_of_the_films_models(film):
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nimage = "plain-name"\n', encoding="utf-8")
    names = [c.name for c in run_checks(film)]
    assert "OPENROUTER_API_KEY" not in names  # no record: the legacy record of a name without "/" is on Gemini
    assert any("no record" in n and "'plain-name'" in n for n in names)
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "gemini-omni-9"\n', encoding="utf-8")
    assert any("video = 'gemini-omni-9': no record: read as Omni" in c.name and c.ok for c in run_checks(film))
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "acme/none"\n', encoding="utf-8")
    (c,) = [c for c in run_checks(film) if c.name == "[models] video"]
    assert not c.ok and "use one of" in c.fix


def test_restyle_probe_reads_the_restyle_record_for_its_name_length_resolution_and_price(film, monkeypatch):
    import dataclasses

    from story_shorts import model_table

    rec = dataclasses.replace(model_table.OMNI, family="Zed", min_s=5, max_s=8, resolutions=("540p", "1080p"),
                              test_res="540p", keeper_res="1080p", price_slug="zed_", label="Zed",
                              prices={"540p": 0.5, "1080p": 1.0}, edit_prices={"540p": 0.7, "1080p": 1.4})
    monkeypatch.setitem(model_table.VIDEO_MODELS, "acme/zed", rec)
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "acme/zed"\n', encoding="utf-8")
    text = doctor.live_estimate(film, "restyle")
    assert "zed edit probe, 5 s at 540p (acme/zed)" in text and "3.50" in text

def test_the_image_probe_measures_the_size_the_record_lists_and_prints_the_entry_to_record(film, capsys):
    by = _live(film, route="image", image=FakeImages())
    assert by["image"].ok
    out = capsys.readouterr().out
    assert "the record lists 1530x2720 (unverified)" in out
    assert "sizes_px['2K']['9:16'] = ((90, 160),)" in out


def test_the_image_probe_of_a_record_with_no_pixel_list_says_the_record_lists_none(film, capsys, monkeypatch):
    import dataclasses

    from story_shorts import model_table

    rec = model_table.IMAGE_MODELS["gemini-nano-banana-3"]
    monkeypatch.setitem(model_table.IMAGE_MODELS, "gemini-nano-banana-3", dataclasses.replace(rec, sizes_px={}))
    assert _live(film, route="image", image=FakeImages())["image"].ok
    out = capsys.readouterr().out
    assert "lists no 1K 9:16 size; the probe measured 90x160" in out
    assert "sizes_px['1K']['9:16'] = ((90, 160),)" in out


@pytest.mark.parametrize("route", ["frames", "restyle"])
def test_a_video_probe_measures_the_size_the_record_lists_and_prints_the_entry_to_record(film, capsys, monkeypatch, route):
    import dataclasses

    from story_shorts import model_table

    omni = model_table.OMNI
    listed = dataclasses.replace(omni, sizes_px={"360p": {"9:16": ((640, 1136),)}}, px_source="measured on 3 videos")
    monkeypatch.setitem(model_table.VIDEO_MODELS, "gemini-omni-1.2-flash", listed)
    by = _live(film, route=route)
    assert by[route].ok  # a size is a note, never a failure
    out = capsys.readouterr().out
    assert "the 360p 9:16 result came back 360x640; the record lists 640x1136 (measured on 3 videos)" in out
    assert "sizes_px['360p']['9:16'] = ((360, 640),)" in out


@pytest.mark.parametrize("route", ["frames", "restyle"])
def test_a_video_probe_of_a_record_with_no_pixel_list_says_so_and_a_listed_size_says_nothing(film, capsys, monkeypatch, route):
    import dataclasses

    from story_shorts import model_table

    assert _live(film, route=route)[route].ok
    assert "lists no 360p 9:16 size; the probe measured 360x640" in capsys.readouterr().out
    listed = dataclasses.replace(model_table.OMNI, sizes_px={"360p": {"9:16": ((360, 640),)}}, px_source="measured on 3 videos")
    monkeypatch.setitem(model_table.VIDEO_MODELS, "gemini-omni-1.2-flash", listed)
    assert _live(film, route=route)[route].ok
    assert "note:" not in capsys.readouterr().out
