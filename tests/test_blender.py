import _thread
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import PLUGIN
from story_shorts import blender as bl
from story_shorts import progress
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


def _command_running_blender(script: str) -> list:
    """A command whose `run_blender` runs `script` with this Python where Blender would be."""
    return [sys.executable, "-c", "import sys\n"
            "from story_shorts import blender as bl\n"
            "bl.find_blender = lambda cfg: 'blender'\n"
            f"bl.blender_argv = lambda *a, **k: [sys._base_executable, '-c', {script!r}]\n"
            "sys.exit(bl.run_blender(None, 'script.py'))\n"]


def test_blender_output_and_exit_code_come_through():
    run = subprocess.run(_command_running_blender("print('frame 1 done'); raise SystemExit(3)"),
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    assert run.returncode == 3 and "frame 1 done" in run.stdout, run.stderr


def test_a_killed_command_takes_blender_with_it(tmp_path):
    """A kill runs no `finally`: Blender, here a script that sleeps, must end anyway."""
    pid_file = tmp_path / "pid.txt"
    script = (f"import os, time; f = open({str(pid_file) + '.part'!r}, 'w'); f.write(str(os.getpid())); f.close(); "
              f"os.replace(f.name, {str(pid_file)!r}); time.sleep(120)")
    command = subprocess.Popen(_command_running_blender(script), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 60
        while not pid_file.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        pid = int(pid_file.read_text())
        assert progress._alive(pid)
    finally:
        command.kill()
        command.wait(30)
    deadline = time.monotonic() + 30
    while progress._alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    left = progress._alive(pid)
    if left:
        os.kill(pid, signal.SIGTERM)
    assert not left


def test_ctrl_c_does_not_wait_for_blender_to_finish():
    """Blender may take a Ctrl+C between two frames for nothing: the command raises it, which closes the tether."""
    threading.Timer(1.0, _thread.interrupt_main).start()
    start = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        bl._run_tethered([sys._base_executable, "-c", "import time; time.sleep(60)"])
    assert time.monotonic() - start < 30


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


def _spy(monkeypatch):
    seen = {"calls": 0}

    def fake(root, script, blend=None, args=(), **k):
        seen.update(script=script, blend=blend, args=list(args))
        seen["calls"] += 1
        return 0

    monkeypatch.setattr(bl, "run_blender", fake)
    return seen


def test_skill_form_resolves_to_the_bundled_script(monkeypatch):
    seen = _spy(monkeypatch)
    assert main(["blender", "run", "skill:blender-asset-qa/qa_check.py", "f.blend", "--", "--x", "1"]) == 0
    assert seen["script"] == str(bl.PLUGIN_ROOT / "skills" / "blender-asset-qa" / "scripts" / "qa_check.py")
    assert seen["blend"] == "f.blend" and seen["args"] == ["--x", "1"]


def test_plain_script_paths_are_unchanged(monkeypatch):
    seen = _spy(monkeypatch)
    assert main(["blender", "run", "03_blender/a.py"]) == 0
    assert seen["script"] == "03_blender/a.py"
    assert main(["blender", "run", "03_blender/a.py", "--", "skill:blender-core/env_report.py"]) == 0
    assert seen["args"] == ["skill:blender-core/env_report.py"]


MISSING_QA = Path(bl.PLUGIN_ROOT) / "skills" / "blender-asset-qa" / "scripts" / "no_such.py"
MISSING_SKILL = Path(bl.PLUGIN_ROOT) / "skills" / "no-such-skill" / "scripts" / "qa_check.py"


@pytest.mark.parametrize("script,named", [
    ("skill:../x/a.py", "skill:../x/a.py"),
    ("skill:blender-asset-qa/../qa_check.py", "skill:blender-asset-qa/../qa_check.py"),
    ("skill:blender-asset-qa/sub/qa_check.py", "skill:blender-asset-qa/sub/qa_check.py"),
    ("skill:/etc/a.py", "skill:/etc/a.py"),
    ("skill:C:/x/a.py", "skill:C:/x/a.py"),
    ("skill:blender-asset-qa\\qa_check.py", "skill:blender-asset-qa\\qa_check.py"),
    ("skill:blender-asset-qa", "skill:blender-asset-qa"),
    ("skill:blender-asset-qa/qa_check.txt", "skill:blender-asset-qa/qa_check.txt"),
    ("skill:", "skill:"),
    ("skill:no-such-skill/qa_check.py", str(MISSING_SKILL)),
    ("skill:blender-asset-qa/no_such.py", str(MISSING_QA)),
])
def test_skill_form_refusals(monkeypatch, capsys, script, named):
    seen = _spy(monkeypatch)
    assert main(["blender", "run", script]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:") and named in err
    assert seen["calls"] == 0


def test_every_bundled_script_resolves():
    files = sorted(PLUGIN.glob("skills/*/scripts/*.py"))
    assert files
    for f in files:
        assert Path(bl.resolve_skill_script(f"skill:{f.parent.parent.name}/{f.name}")) == f


@pytest.mark.blender
def test_skill_form_runs_a_vendored_script_live():
    path = bl.resolve_skill_script("skill:blender-core/env_report.py")
    done = {}

    def capture(argv):
        done["p"] = subprocess.run(argv, capture_output=True, text=True)
        return done["p"]

    bl.run_blender(None, path, None, [], runner=capture)
    assert done["p"].returncode == 0 and "@@JSON@@" in done["p"].stdout


def _set_template() -> str:
    text = (PLUGIN / "skills" / "layout" / "references" / "scripts.md").read_text(encoding="utf-8")
    block = text.split("## Set blockout: `build_set.py`")[1].split("```python")[1].split("```")[0]
    return block


def _build_set(tmp_path, monkeypatch, *extra):
    """Run the set template headless on a synthetic plan and return the names of the objects it built."""
    import json
    plan = tmp_path / "02_references" / "locations" / "attic" / "floor-plan.json"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(json.dumps({
        "room": {"width": 800, "depth": 600},
        "cameras": [{"label": "C1", "x": 400, "y": 550, "aim": 0, "fov": 50},
                    {"label": "C2", "x": 50, "y": 300, "aim": 90, "fov": 50},
                    {"label": "S04", "x": 100, "y": 100, "aim": 90, "fov": 30}],
        "items": [{"key": "chest", "x": 350, "y": 100, "w": 100, "d": 60},        # ahead of C1
                  {"key": "shelf", "x": 700, "y": 400, "w": 60, "d": 150}],      # far right, outside C1's view
    }), encoding="utf-8")
    script = tmp_path / "build_set.py"
    script.write_text(_set_template(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    code = bl.run_blender(None, script, None, ["attic", *extra])
    out = tmp_path / "03_blender" / "locations" / "attic.blend"
    if code != 0 or not out.is_file():
        return code, None
    probe = tmp_path / "probe.py"
    probe.write_text("import sys, bpy, json\n"
                     "open(sys.argv[sys.argv.index('--') + 1], 'w').write(json.dumps(sorted(o.name for o in bpy.data.objects)))\n",
                     encoding="utf-8")
    names = tmp_path / "names.json"
    assert bl.run_blender(None, probe, out, [str(names)]) == 0
    return code, json.loads(names.read_text(encoding="utf-8"))


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_set_template_builds_a_single_camera_blockout_for_a_camera_list(tmp_path, monkeypatch):
    _, every = _build_set(tmp_path, monkeypatch)
    assert {"C1", "C2", "set_attic_chest", "set_attic_shelf"} <= set(every) and "S04" not in every
    _, one = _build_set(tmp_path, monkeypatch, "C1")
    assert "C1" in one and "C2" not in one
    assert "set_attic_chest" in one and "set_attic_shelf" not in one  # the shelf is outside C1's view
    assert "set_attic_floor" in one and "set_attic_wall_top" in one
    _, both = _build_set(tmp_path, monkeypatch, "C1,C2")
    assert {"C1", "C2", "set_attic_chest"} <= set(both)
    _, shot = _build_set(tmp_path, monkeypatch, "S04")  # a frames shot's own camera is built and culls like a view
    assert "S04" in shot and "C1" not in shot and "set_attic_chest" in shot and "set_attic_shelf" not in shot


@pytest.mark.blender
@pytest.mark.skipif(not _have_blender(), reason="no Blender found")
def test_set_template_refuses_a_camera_the_plan_does_not_have(tmp_path, monkeypatch):
    code, names = _build_set(tmp_path, monkeypatch, "C9")
    assert code != 0 and names is None
