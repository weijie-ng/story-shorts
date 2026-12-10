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
from fakes import FakeTts, FakeVideo
from story_shorts import doctor


@pytest.fixture
def machine_ok(monkeypatch):
    """Every tool found, so the basics pass wherever the tests run."""
    real = shutil.which
    monkeypatch.setattr(doctor.shutil, "which", lambda n: real(n) or "/x/" + n)


def _fake_backends(monkeypatch, video, tts):
    monkeypatch.setattr("story_shorts.backends.video_backend_for", lambda cfg, root: video)
    monkeypatch.setattr("story_shorts.backends.tts_backend_for", lambda cfg, root: tts)


def test_plain_doctor_calls_no_backend(film, monkeypatch):
    video, tts = FakeVideo(), FakeTts()
    _fake_backends(monkeypatch, video, tts)
    monkeypatch.chdir(film)
    main(["doctor"])
    run_checks(film)
    assert video.calls == [] and tts.calls == []
    assert spend_lines(film) == []


def test_live_with_fakes_passes_and_writes_two_spend_lines(film):
    video, tts = FakeVideo(size=(360, 640)), FakeTts()
    checks = doctor.live_probes(film, video=video, tts=tts)
    assert all(c.ok for c in checks), [(c.name, c.fix) for c in checks]
    assert len(checks) == 2
    assert "gemini-3.8-flash-tts" in checks[1].name
    assert video.calls[0]["res"] == "360p" and "edit" in video.calls[0]
    assert tts.calls[0]["voice"] == "Sulafat"
    lines = spend_lines(film)
    assert [l["command"] for l in lines] == ["doctor", "doctor"]
    assert round(sum(l["usd"] for l in lines), 3) == 0.139


def test_live_probe_files_stay_out_of_the_film(film):
    before = {p for p in film.rglob("*") if p.is_file()}
    video, tts = FakeVideo(size=(360, 640)), FakeTts()
    doctor.live_probes(film, video=video, tts=tts)
    new = {p.name for p in film.rglob("*") if p.is_file()} - {p.name for p in before}
    assert new <= {"spend.jsonl", "spend.lock"}
    assert not video.calls[0]["clip"].exists() and not tts.calls[0]["out"].exists()


def test_live_wrong_shape_fails_the_omni_line_with_the_size(film):
    checks = doctor.live_probes(film, video=FakeVideo(size=(640, 360)), tts=FakeTts())
    assert not checks[0].ok and "640x360" in checks[0].fix and "9:16" in checks[0].fix
    assert "may have changed" not in checks[0].fix and "does not show a change" in checks[0].fix
    assert checks[1].ok
    assert len(spend_lines(film)) == 2  # money first: the wrong-shape video was paid for


def test_live_failed_edit_fails_the_omni_line(film):
    checks = doctor.live_probes(film, video=FakeVideo(fail=True), tts=FakeTts())
    assert not checks[0].ok and "may have changed" in checks[0].fix


def test_live_tts_error_fails_the_tts_line_with_the_error(film):
    class Boom(FakeTts):
        def speak(self, *a):
            raise RuntimeError("400 bad speech_config")

    checks = doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=Boom())
    assert checks[0].ok and not checks[1].ok
    assert "400 bad speech_config" in checks[1].fix and "may have changed" in checks[1].fix


def test_live_tts_backend_error_keeps_the_changed_hint(film):
    from story_shorts.project import ProjectError

    class Boom(FakeTts):
        def speak(self, *a):
            raise ProjectError("x could not complete the request (Interactions API): 400")

    checks = doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=Boom())
    assert not checks[1].ok and "may have changed" in checks[1].fix


def test_live_omni_spend_line_carries_the_request_shape(film):
    doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=FakeTts())
    assert "edit task, uploaded clip" in spend_lines(film)[0]["detail"]


def test_live_gflow_skips_the_omni_probe(film):
    cfg = film / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('backend = "api"', 'backend = "gflow"'), encoding="utf-8")
    video = FakeVideo()
    checks = doctor.live_probes(film, video=video, tts=FakeTts())
    assert video.calls == []
    assert checks[0].ok and "does not apply" in checks[0].name
    assert len(spend_lines(film)) == 1


def test_live_dry_run_prints_the_estimate_and_calls_nothing(film, machine_ok, monkeypatch, capsys):
    video, tts = FakeVideo(), FakeTts()
    _fake_backends(monkeypatch, video, tts)
    monkeypatch.chdir(film)
    main(["doctor", "--live", "--dry-run"])
    out = capsys.readouterr().out
    assert "Estimate (not a quote)" in out and "gemini-3.8-flash-tts" in out and "360p" in out
    assert video.calls == [] and tts.calls == [] and spend_lines(film) == []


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
    checks = doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=FakeTts())
    assert not checks[0].ok and "unreadable" in checks[0].fix
    assert len(spend_lines(film)) == 2


# ---------------------------------------------------------------- doctor --live keeps to the budget cap

def _cap(film, usd):
    from test_budget import set_cap

    set_cap(film, usd)


def test_live_under_a_cap_both_probes_run_and_write_spend_lines(film):
    _cap(film, 5)
    video, tts = FakeVideo(size=(360, 640)), FakeTts()
    checks = doctor.live_probes(film, video=video, tts=tts)
    assert all(c.ok for c in checks), [(c.name, c.fix) for c in checks]
    assert len(video.calls) == 1 and len(tts.calls) == 1
    assert len(spend_lines(film)) == 2


def test_live_a_cap_the_omni_probe_does_not_fit_under_refuses_it_and_the_tts_probe_still_runs(film):
    _cap(film, 0.05)  # the Omni probe is estimated at US$0.108, the TTS line at US$0.003
    video, tts = FakeVideo(size=(360, 640)), FakeTts()
    checks = doctor.live_probes(film, video=video, tts=tts)
    assert video.calls == []
    assert not checks[0].ok and "budget cap is US$0.05" in checks[0].fix and "Nothing was paid" in checks[0].fix
    assert checks[1].ok and len(tts.calls) == 1
    assert len(spend_lines(film)) == 1


def test_live_a_cap_neither_probe_fits_under_fails_both_lines(film):
    _cap(film, 0.001)
    video, tts = FakeVideo(), FakeTts()
    checks = doctor.live_probes(film, video=video, tts=tts)
    assert video.calls == [] and tts.calls == []
    assert [c.ok for c in checks] == [False, False]
    assert all("budget cap" in c.fix for c in checks)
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

    checks = doctor.live_probes(film, video=Raises(), tts=FakeTts())
    out = capsys.readouterr().out
    assert not checks[0].ok and "connection dropped" in checks[0].fix
    assert "--recover" not in out and "story-shorts shot omni-edit-probe" not in out
    assert "billed" in checks[0].fix and "int-9" in checks[0].fix
    first = spend_lines(film)[0]
    assert round(first["usd"], 3) == 0.108 and "int-9" in str(first)


def test_live_a_billed_probe_with_no_video_prints_no_recover_command(film, capsys):
    class NoVideo(FakeVideo):
        def edit(self, *a, **k):
            self.billed, self.last_id = 0.108, "int-9"
            return None

    checks = doctor.live_probes(film, video=NoVideo(), tts=FakeTts())
    out = capsys.readouterr().out
    assert not checks[0].ok
    assert "story-shorts shot omni-edit-probe" not in out and "--recover" not in out
    assert "billed" in checks[0].fix and "int-9" in checks[0].fix and "0.108" in checks[0].fix
    first = spend_lines(film)[0]
    assert round(first["usd"], 3) == 0.108 and "int-9" in str(first)


def test_dry_run_without_live_is_an_error(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["doctor", "--dry-run"]) != 0
    assert "--live" in capsys.readouterr().err


def test_live_cli_runs_the_probes(film, machine_ok, monkeypatch, capsys):
    video, tts = FakeVideo(size=(360, 640)), FakeTts()
    _fake_backends(monkeypatch, video, tts)
    monkeypatch.chdir(film)
    main(["doctor", "--live"])
    out = capsys.readouterr().out
    assert "✓ omni edit" in out and "✓ tts" in out
    assert len(video.calls) == 1 and len(tts.calls) == 1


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


def test_live_happywan_film_runs_three_probes(film):
    _hw_film(film)
    omni, hw, tts = FakeVideo(size=(360, 640)), FakeVideo(size=(480, 854)), FakeTts()
    checks = doctor.live_probes(film, video=omni, tts=tts, happywan=hw)
    assert all(c.ok for c in checks), [(c.name, c.fix) for c in checks]
    assert [c.name.split(" (")[0] for c in checks] == ["happywan", "omni edit", "tts"]
    assert checks[0].name == "happywan (alibaba/happywan, 2 s at 480p)"
    assert checks[1].name == "omni edit (gemini-omni-1.2-flash, 3 s at 360p)"
    (call,) = hw.calls
    assert call["res"] == "480p" and call["duration"] == 2 and call["roles"] == ROLES_ONE and len(call["images"]) == 1
    assert "edit" in omni.calls[0] and len(tts.calls) == 1
    assert [l["command"] for l in spend_lines(film)] == ["doctor"] * 3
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

    doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=FakeTts(), happywan=Looks(size=(480, 854)))
    assert sizes == [(480, 854)]


def test_live_happywan_wrong_shape_fails_its_line(film):
    _hw_film(film)
    checks = doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=FakeTts(),
                                happywan=FakeVideo(size=(640, 360)))
    assert not checks[0].ok and "640x360" in checks[0].fix and "9:16" in checks[0].fix
    assert checks[1].ok and checks[2].ok
    assert len(spend_lines(film)) == 3  # money first


def test_live_happywan_failed_call_has_the_changed_hint(film):
    _hw_film(film)
    checks = doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=FakeTts(), happywan=FakeVideo(fail=True))
    assert not checks[0].ok and "may have changed" in checks[0].fix


def test_live_happywan_billed_failure_is_recorded_without_a_recover_hint(film, capsys):
    _hw_film(film)

    class Billed(FakeVideo):
        recoverable = False

        def generate(self, *a, **k):
            super().generate(*a, **k)
            self.billed, self.last_id = 0.1, "job-5"
            return None

    checks = doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=FakeTts(), happywan=Billed(fail=True))
    assert not checks[0].ok and "billed" in checks[0].fix and "job-5" in checks[0].fix
    assert "--recover" not in capsys.readouterr().out
    first = spend_lines(film)[0]
    assert first["usd"] == pytest.approx(0.1) and "job-5" in str(first)


def test_live_an_omni_film_has_no_happywan_probe(film):
    checks = doctor.live_probes(film, video=FakeVideo(size=(360, 640)), tts=FakeTts(), happywan=FakeVideo())
    assert len(checks) == 2 and "happywan" not in checks[0].name


def test_live_estimate_has_the_happywan_line(film):
    _hw_film(film)
    assert "happywan probe, 2 s at 480p (alibaba/happywan): US$0.10" in doctor.live_estimate(film)
    _hw_film(film, "alibaba/happywan-prime")
    out = doctor.live_estimate(film)
    assert "happywan probe, 2 s at 480p (alibaba/happywan-prime): US$0.14" in out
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
    doctor.live_probes(film, tts=FakeTts(), happywan=FakeVideo(size=(480, 854)))
    assert seen == ["gemini-omni-1.2-flash"]


def test_live_gflow_with_a_slash_model_fails_the_happywan_line(film):
    _hw_film(film)
    cfg = film / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('title = "Test Film"', 'title = "Test Film"\nbackend = "gflow"'),
                   encoding="utf-8")
    hw = FakeVideo()
    checks = doctor.live_probes(film, video=FakeVideo(), tts=FakeTts(), happywan=hw)
    assert not checks[0].ok and "runs Omni only" in checks[0].fix and hw.calls == []
    assert len(spend_lines(film)) == 1  # the TTS probe only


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
    text = doctor.live_estimate(film)
    assert "zed edit probe, 5 s at 540p (acme/zed)" in text and "3.50" in text
