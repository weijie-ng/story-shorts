import json
import os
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


def _no_empty_python(command, system="Windows_NT"):
    return subprocess.run([BASH, _bash_path(PLUGIN / "hooks" / "no-empty-python")], capture_output=True, text=True,
                          input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                          env={**os.environ, "OS": system})


@pytest.mark.parametrize("command", [
    "python - <<'EOF'\nEOF",
    "python -I - <<'EOF'\nEOF\necho done",
    "cd x && python3 - <<'E' 2>/dev/null || sed -i s/a/b/ f\nE\nls",
    'python - <<"E" 2>&1 | tail -3\nE',
    "python -I - a.json <<EOF\nEOF",
    "story-shorts-python - <<'EOF'\nEOF",
    "python",
    "ls; python - 2>/dev/null </dev/null; ls",
    "PYTHONUTF8=1 python3 - 2>/dev/null; ls",
])
def test_a_python_with_nothing_to_run_is_refused_on_windows(command):
    """It opens its prompt on the null device and loops at full processor load."""
    r = _no_empty_python(command)
    assert r.returncode == 2 and "nothing to run" in r.stderr, command
    assert _no_empty_python(command, system="").returncode == 0  # elsewhere it ends by itself


@pytest.mark.parametrize("command", [
    "python - <<'EOF'\nprint(1)\nEOF",
    "X=1 python - > a.txt <<'EOF'\nprint(1)\nEOF",
    "python -I - a.json <<'EOF'\n\nimport json\nEOF",
    "echo 'print(1)' | python -",
    "python - < a.py",
    "python -c 'print(1)'; python -m pytest -q && python a.py",
    "which python; command -v python && python --version",
    "cat > a.sh <<'EOF'\nEOF",
    "git commit -m 'use python'",
])
def test_a_python_with_something_to_run_is_let_through(command):
    r = _no_empty_python(command)
    assert (r.returncode, r.stderr) == (0, ""), command


def test_hooks_json_valid():
    data = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    entry = data["hooks"]["SessionStart"][0]
    assert entry["matcher"] == "startup|resume|clear|compact"
    assert "run-hook.cmd" in entry["hooks"][0]["command"]
    assert (PLUGIN / "hooks" / "run-hook.cmd").is_file()
    guard = data["hooks"]["PreToolUse"][0]
    assert guard["matcher"] == "Bash" and "hooks/no-empty-python" in guard["hooks"][0]["command"]


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_scripts_are_executable_in_git():
    """hooks.json runs run-hook.cmd directly, so macOS and Linux need the exec bit."""
    paths = [
        "plugins/story-shorts/hooks/run-hook.cmd",
        "plugins/story-shorts/hooks/session-start",
        "plugins/story-shorts/hooks/no-empty-python",
        "plugins/story-shorts/bin/story-shorts",
        "plugins/story-shorts/bin/story-shorts-python",
    ]
    r = subprocess.run(["git", "ls-files", "-s", *paths], cwd=PLUGIN.parents[1], capture_output=True, text=True)
    modes = {line.split("\t")[1]: line.split()[0] for line in r.stdout.splitlines()}
    assert modes == {p: "100755" for p in paths}
