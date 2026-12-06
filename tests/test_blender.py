import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from story_shorts import blender as bl
from story_shorts.cli import main
from story_shorts.project import ProjectError

SPACED = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"


def test_argv_keeps_spaced_paths_whole():
    argv = bl.blender_argv(Path(SPACED), Path("C:/My Films/a b.py"), Path("C:/My Films/s.blend"), ["--x", "1"])
    assert argv[0] == str(Path(SPACED))
    assert str(Path("C:/My Films/a b.py")) in argv and str(Path("C:/My Films/s.blend")) in argv


def test_argv_order():
    argv = bl.blender_argv(Path("blender"), Path("s.py"), Path("f.blend"), ["--foo", "1"], [Path("/p")])
    assert argv.index("--python-expr") < argv.index("-P") < argv.index("--")
    assert argv[argv.index("--") + 1:] == ["--foo", "1"]
    assert argv[1] == "-b" and argv[2] == "f.blend" and "--factory-startup" in argv
    assert argv[argv.index("--python-exit-code") + 1] == "1"
    assert repr(str(Path("/p"))) in argv[argv.index("--python-expr") + 1]


def test_find_uses_config_path(tmp_path):
    exe = tmp_path / "blender.exe"
    exe.write_text("")
    cfg = SimpleNamespace(blender={"path": str(exe)})
    assert bl.find_blender(cfg) == exe


def test_find_none_raises(monkeypatch):
    monkeypatch.setattr(bl.shutil, "which", lambda n: None)
    monkeypatch.setattr(bl, "_standard_candidates", lambda: [])
    with pytest.raises(ProjectError, match=r"\[blender\] path"):
        bl.find_blender(None)


def test_version_parse():
    out = SimpleNamespace(stdout="Blender 5.3.0\n\tbuild date: x\n", returncode=0)
    assert bl.blender_version(Path("b"), runner=lambda *a, **k: out) == (5, 3)


def test_script_paths_include_package_parent():
    assert Path(bl.__file__).resolve().parent.parent in [p.resolve() for p in bl.script_paths()]


def test_script_paths_cover_the_vendored_scenario_skills():
    names = {p.parent.name for p in bl.script_paths()[1:]}
    assert {"scenario-blender-blockout", "scenario-blender-previs-storyboard", "scenario-blender-rigging",
            "scenario-blender-animation", "scenario-blender-expert", "scenario-blender-lighting-rendering"} <= names


def test_cli_passes_args_after_dashes(monkeypatch):
    seen = {}

    def fake(root, script, blend=None, args=(), **k):
        seen.update(script=script, blend=blend, args=list(args))
        return 0

    monkeypatch.setattr(bl, "run_blender", fake)
    assert main(["blender", "run", "s.py", "f.blend", "--", "--foo", "1"]) == 0
    assert seen["args"] == ["--foo", "1"] and seen["blend"] == "f.blend"
    assert main(["blender", "run", "s.py", "--", "--foo", "1"]) == 0
    assert seen["blend"] is None and seen["args"] == ["--foo", "1"]
    assert main(["--help"]) == 0


def _have_blender():
    try:
        bl.find_blender(None)
        return True
    except ProjectError:
        return False


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_blender_run_live(tmp_path):
    out = tmp_path / "result.txt"
    script = tmp_path / "w.py"
    script.write_text(
        "import sys, bpy\n"
        "p = sys.argv[sys.argv.index('--') + 1]\n"
        "open(p, 'w').write(bpy.app.version_string)\n",
        encoding="utf-8",
    )
    assert bl.run_blender(None, script, None, [str(out)]) == 0
    assert out.read_text().startswith("5.")


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_blender_scripts_importable(tmp_path):
    """The vendored bx_* scripts and our blender_lib import inside Blender (script_paths is on sys.path)."""
    out = tmp_path / "imported.txt"
    script = tmp_path / "imp.py"
    script.write_text(
        "import sys\n"
        "import bx_audit\n"
        "import story_shorts.blender_lib.scene\n"
        "open(sys.argv[sys.argv.index('--') + 1], 'w').write('ok')\n",
        encoding="utf-8",
    )
    assert bl.run_blender(None, script, None, [str(out.resolve())]) == 0
    assert out.read_text() == "ok"


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_vendored_scenario_modules_import(tmp_path):
    out = tmp_path / "imported.txt"
    script = tmp_path / "imp.py"
    script.write_text(
        "import sys\n"
        "import bx_blockout, bx_kits, bx_previs, bx_rig\n"
        "open(sys.argv[sys.argv.index('--') + 1], 'w').write('ok')",
        encoding="utf-8",
    )
    assert bl.run_blender(None, script, None, [str(out.resolve())]) == 0
    assert out.read_text() == "ok"


def test_find_config_path_that_does_not_exist_names_the_key(tmp_path):
    cfg = SimpleNamespace(blender={"path": str(tmp_path / "no" / "blender.exe")})
    with pytest.raises(ProjectError, match=r"\[blender\] path.*does not exist"):
        bl.find_blender(cfg)


def test_no_module_name_repeats_on_the_script_path():
    """Two folders on the script path must not offer the same module or package name."""
    names = []
    for folder in bl.script_paths():
        names += [p.stem for p in folder.glob("*.py")]
        names += [p.parent.name for p in folder.glob("*/__init__.py")]
    assert [n for n in set(names) if names.count(n) > 1] == []
    for own in ("bx_blockout", "bx_kits", "bx_previs", "bx_rig"):
        assert names.count(own) == 1, own
