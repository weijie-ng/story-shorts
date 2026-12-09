import io
import sys

import pytest

from story_shorts import __version__
from story_shorts.cli import main
from story_shorts.project import force_utf8


def test_version_flag(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"story-shorts {__version__}"


def test_unknown_command_exits_2():
    with pytest.raises(SystemExit) as e:
        main(["nope"])
    assert e.value.code == 2


def test_force_utf8_prints_check_mark_on_cp1252(monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    force_utf8()
    print("✓")
    sys.stdout.flush()
    assert raw.getvalue().decode("utf-8").strip() == "✓"


def test_shot_takes_a_group_id_and_dry_runs(film, monkeypatch, capsys):
    from helpers_group import build_group_film

    build_group_film(film)
    monkeypatch.chdir(film)
    assert main(["shot", "G01", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "G01: group of 3 shots" in out and "dry run: nothing sent" in out


def test_alone_and_with_refs_are_for_one_shot_and_skip_test_for_a_group(film, monkeypatch, capsys):
    from helpers_group import build_group_film

    build_group_film(film)
    monkeypatch.chdir(film)
    assert main(["shot", "G01", "--alone"]) == 2
    assert "--alone and --with-refs are for one shot; G01 is a group" in capsys.readouterr().err
    assert main(["shot", "G01", "--with-refs"]) == 2
    assert main(["shot", "S01", "--skip-test"]) == 2
    assert "--skip-test is for a group; S01 is a shot" in capsys.readouterr().err
    assert main(["shot", "X01"]) == 2
    assert "is not a shot or group id (expected something like S01, S10a or G01)" in capsys.readouterr().err
