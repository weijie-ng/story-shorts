import json
import shutil
import subprocess

import pytest

from conftest import BASH, PLUGIN
from test_plugin_layout import _bash_path

pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash (Git for Windows' bash on Windows)")


def run_hook(cwd):
    return subprocess.run(
        [BASH, _bash_path(PLUGIN / "hooks" / "session-start")],
        cwd=cwd, capture_output=True, text=True,
    )


def test_hook_silent_outside_project(tmp_path):
    r = run_hook(tmp_path)
    assert r.returncode == 0
    assert r.stdout == ""


def test_hook_in_project_root(tmp_path):
    (tmp_path / "story-shorts.toml").write_text("", encoding="utf-8")
    r = run_hook(tmp_path)
    assert r.returncode == 0
    assert "story-shorts:director" in r.stdout
    assert "story-shorts status" in r.stdout


def test_hook_from_subfolder(tmp_path):
    (tmp_path / "story-shorts.toml").write_text("", encoding="utf-8")
    sub = tmp_path / "03_blender" / "shots"
    sub.mkdir(parents=True)
    r = run_hook(sub)
    assert r.returncode == 0
    assert "story-shorts:director" in r.stdout


def test_hooks_json_valid():
    data = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    entry = data["hooks"]["SessionStart"][0]
    assert entry["matcher"] == "startup|resume|clear|compact"
    assert "run-hook.cmd" in entry["hooks"][0]["command"]
    assert (PLUGIN / "hooks" / "run-hook.cmd").is_file()


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_scripts_are_executable_in_git():
    """hooks.json runs run-hook.cmd directly, so macOS and Linux need the exec bit."""
    paths = [
        "plugins/story-shorts/hooks/run-hook.cmd",
        "plugins/story-shorts/hooks/session-start",
        "plugins/story-shorts/bin/story-shorts",
        "plugins/story-shorts/bin/story-shorts-python",
    ]
    r = subprocess.run(["git", "ls-files", "-s", *paths], cwd=PLUGIN.parents[1], capture_output=True, text=True)
    modes = {line.split("\t")[1]: line.split()[0] for line in r.stdout.splitlines()}
    assert modes == {p: "100755" for p in paths}
