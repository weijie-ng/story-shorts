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
