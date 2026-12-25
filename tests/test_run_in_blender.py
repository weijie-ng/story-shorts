"""blender-core's run_in_blender.py: what it starts ends with it. A sleeping Python stands in for Blender."""
import importlib.util
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from story_shorts import progress

SCRIPT = Path(__file__).parents[1] / "plugins/story-shorts/skills/blender-core/scripts/run_in_blender.py"
LOAD = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('rib', sys.argv[1]); "
        "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
        "m.run_captured([sys._base_executable, '-c', sys.argv[2]])")


def _module():
    spec = importlib.util.spec_from_file_location("rib", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_tether_is_found_and_output_and_exit_code_come_through():
    rib = _module()
    assert os.path.isfile(rib.TETHER)
    code = "import sys, time; print('x' * 200000); print('caf\\u00e9', file=sys.stderr); time.sleep(1); sys.exit(3)"
    run = rib.run_captured([sys._base_executable, "-X", "utf8", "-c", code])
    assert (run.returncode, len(run.stdout.strip()), run.stderr.strip()) == (3, 200000, "caf\u00e9")


def test_without_the_tether_the_script_still_runs(monkeypatch):
    rib = _module()
    monkeypatch.setattr(rib, "TETHER", "missing.py")
    assert rib.run_captured([sys._base_executable, "-c", "print('ok')"]).stdout.strip() == "ok"


@pytest.mark.parametrize("tethered", [True, False])
def test_a_program_that_cannot_be_started_is_an_oserror(monkeypatch, tmp_path, tethered):
    rib = _module()
    if not tethered:
        monkeypatch.setattr(rib, "TETHER", "missing.py")
    with pytest.raises(OSError):
        rib.run_captured([str(tmp_path / "missing.exe")])


def test_a_killed_command_takes_what_it_started_with_it(tmp_path):
    pid_file = tmp_path / "pid.txt"
    sleeper = (f"import os, time; f = open({str(pid_file) + '.part'!r}, 'w'); f.write(str(os.getpid())); f.close(); "
               f"os.replace(f.name, {str(pid_file)!r}); time.sleep(120)")
    command = subprocess.Popen([sys._base_executable, "-c", LOAD, str(SCRIPT), sleeper], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
