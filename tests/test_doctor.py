import shutil
import sys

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
