import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import BASH, PLUGIN

ROOT = PLUGIN.parents[1]


def _bash_path(path):
    """A path bash can open: Git Bash wants /c/... where Windows gives C:/..."""
    posix = Path(path).as_posix()
    if os.name == "nt" and posix[1:3] == ":/":
        return "/" + posix[0].lower() + posix[2:]
    return posix


def test_manifests_parse():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert market["name"] == "story-shorts"
    entry = market["plugins"][0]
    assert entry["name"] == "story-shorts"
    assert (ROOT / entry["source"] / ".claude-plugin" / "plugin.json").is_file()
    assert plugin["name"] == "story-shorts"


def test_versions_match():
    import story_shorts

    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["version"] == story_shorts.__version__ == "0.17.0"


def test_launchers_exist_with_lf():
    sh = (PLUGIN / "bin" / "story-shorts").read_bytes()
    assert b"\r\n" not in sh
    assert sh.startswith(b"#!/usr/bin/env sh")
    assert (PLUGIN / "bin" / "story-shorts.cmd").is_file()


def test_python_launchers_exist_with_lf():
    sh = (PLUGIN / "bin" / "story-shorts-python").read_bytes()
    assert b"\r\n" not in sh
    assert sh.startswith(b"#!/usr/bin/env sh")
    assert sh.rstrip().endswith(b' python "$@"')
    cmd = (PLUGIN / "bin" / "story-shorts-python.cmd").read_bytes()
    assert b" python %*" in cmd


@pytest.mark.skipif(BASH is None or not shutil.which("uv"), reason="needs bash and uv")
def test_launcher_runs_from_spaced_cwd(tmp_path):
    cwd = tmp_path / "my film"
    cwd.mkdir()
    r = subprocess.run(
        [BASH, _bash_path(PLUGIN / "bin" / "story-shorts"), "--version"],
        cwd=cwd, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
    assert "story-shorts 0.17.0" in r.stdout


@pytest.mark.skipif(BASH is None or not shutil.which("uv"), reason="needs bash and uv")
def test_python_launcher_has_the_plugin_environment_from_spaced_cwd(tmp_path):
    cwd = tmp_path / "my film"
    cwd.mkdir()
    r = subprocess.run(
        [BASH, _bash_path(PLUGIN / "bin" / "story-shorts-python"), "-c", "import numpy, PIL, cv2, story_shorts"],
        cwd=cwd, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_launcher_without_uv(tmp_path):
    bash_dir = str(Path(BASH).parent)
    r = subprocess.run(
        [BASH, _bash_path(PLUGIN / "bin" / "story-shorts"), "--version"],
        cwd=tmp_path, capture_output=True, text=True,
        env={"PATH": bash_dir, "SystemRoot": os.environ.get("SystemRoot", "")},
    )
    assert r.returncode == 127
    assert "needs uv" in r.stderr
    assert "Traceback" not in r.stderr
