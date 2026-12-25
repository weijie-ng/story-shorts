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


def _no_empty_python(command, system="Windows_NT", **change):
    payload = {"cwd": "C:\\dev\\npython", "tool_name": "Bash",
               "tool_input": {"command": command, "description": "run it; python"}}
    return subprocess.run([BASH, _bash_path(PLUGIN / "hooks" / "no-empty-python")], capture_output=True, text=True,
                          encoding="utf-8", input=json.dumps(payload), env={**os.environ, "OS": system, **change})


NOTHING_TO_RUN = [
    'for i in 1; do ls; done; python -',
    'x=$(ls | wc -l); python -',
    "python - <<'EOF'\nEOF",
    "python -I - <<'EOF'\nEOF\necho hi",
    "cd x && python3 - <<'EOF' 2>/dev/null || sed -i s/a/b/ f\nEOF\nls",
    'python - <<"E" 2>&1 | tail -3\nE',
    'python -I - a.json <<EOF\nEOF',
    'python',
    'python -I -',
    'ls; python - < /dev/null',
    'ls; python - 2>/dev/null </dev/null; ls',
    "story-shorts-python - <<'EOF'\nEOF",
    'x=1\npython -\necho',
    'PYTHONUTF8=1 python3 - 2>/dev/null; ls',
    "python3 - <<'EOF' 2>/dev/null || story-shorts-python - <<'EOF2'\nEOF\nimport re\nEOF2",
    '.venv/Scripts/python.exe -',
    "python3.13 - <<'E'\nE",
    'py -',
    'uv run python -',
    'env X=1 python -',
    'timeout 5 python -',
    'python - "$x" <<\'EOF\'\nEOF',
    'python | tail',
    'python - 2>&1 | tail',
    'for i in 1; do python - <<E\nE\ndone',
    "python - <<'EOF'\r\nEOF\r\n",
    'python - <<\\EOF\nEOF',
    "python - <<'A-B'\nA-B",
    "x=$(python - <<'E'\nE\n)",
    'ls && \\\n python -',
]
SOMETHING_TO_RUN = [  # or unclear, which passes too
    'if true; then python -; fi',
    '{ python -; }',
    '(cd x; python -) < a.py',
    "python - <<'EOF'\nprint(1)\nEOF",
    "python -I -c 'print(1)'",
    "echo 'print(1)' | python -",
    'cat a.py | python -I -',
    'which python',
    'command -v python; ls',
    'python -m pytest -q',
    'python a.py && ls',
    'python --version',
    "cat > a.sh <<'EOF'\nEOF",
    'python - < a.py',
    "python -I - x.json <<'EOF'\n\nimport json\nEOF",
    "git commit -m 'use python'",
    'ls | grep python',
    'for p in python python3; do $p -V; done',
    "python3 - <<'EOF' 2>&1 | tail\nx=1\nEOF",
    "X=1 python - > a.txt <<'EOF'\nprint(1)\nEOF",
    "python - 2>/dev/null <<'EOF'\nprint(1)\nEOF",
    'ls',
    'cat a.py |\n  python -',
    'for i in 1; do echo 1; done |\npython',
    'cat a.py | { cd x && python -; }',
    'cat a.py | (cd x; python -)',
    "cat > list.txt <<'EOF'\nnumpy\npython\nEOF",
    "cat > a.md <<'EOF'\nDo not run `python - <<E`\npython -\nEOF",
    "python tool.py <<'EOF'\nEOF",
    'git commit -m "$(cat <<\'EOF\'\nfix: a "quoted\n\npython -\nEOF\n)"',
    "git commit -m 'one\npython -\ntwo'",
    'git commit -m "one\npython\ntwo"',
    "python - <<< 'print(1)'",
    "python - $(ls) <<'EOF'\nprint(1)\nEOF",
    "python <(echo 'print(1)')",
    'python() { ls; }',
    'a=(python python3); ls',
    '# python -\nls',
    'echo done # python',
    'python -X utf8 a.py',
    'python -W ignore -m x',
    'python -Im http.server',
    'x=$((1+2)); python a.py',
    'py -3 a.py',
    'case $a in python) ls;; esac',
    "echo it's python -",
    'python -c "$(cat a.py)"',
    "python - <<-'E'\n\tprint(1)\n\tE",
    "tee a.py <<'E' | python -\nprint(1)\nE",
    'uv run --quiet python a.py',
    'xargs python < a',
    'echo python -',
    "sed -n '1p' a; story-shorts-python - <<'EOF'\nimport os\nEOF",
    'for f in *; do\n  case "${f##*.}" in\n    py) echo "script $f";;\n    md) echo "doc $f";;\n  esac\ndone',
    'case "$lang" in\n  python)\n    ext=py\n    ;;\n  node)\n    ext=js\n    ;;\nesac\necho $ext',
    'case "$lang" in node) ext=js;; python) ext=py;; esac; echo $ext',
    'case "$lang" in python) ext=py;; node) ext=js;; esac; echo $ext',
    'case "$1" in\n  py|python3) echo yes;;\n  *) echo no;;\nesac',
    'case "$1" in\n  python|py) echo yes;;\nesac',
    'case "$1" in\n  (python) echo yes;;\nesac',
    'case "$1" in\n  python*) echo yes;;\nesac',
    'x=$(case "$1" in\n  py) echo 1;;\nesac)\necho $x',
    'py() { ./.venv/Scripts/python.exe "$@"; }\npy -c "print(1)"',
    'py () { ./.venv/Scripts/python.exe "$@"; }\npy -c "print(1)"',
    'function py { ./.venv/Scripts/python.exe "$@"; }\npy -c "print(1)"',
    'python () { command python3 "$@"; }; python --version',
    '(cd src && python -) < build.py',
    '{ cd src; python -; } < build.py',
    "(cd src && python -) <<'EOF'\nprint(1)\nEOF",
    "{ cd src; python -; } <<'EOF'\nprint(1)\nEOF",
    'cat build.py | while true; do python -; break; done',
    'cat build.py | if [ -d src ]; then python -; else python3 -; fi',
    'for d in a b; do python -; done < build.py',
    'while read -r n; do\n  python - "$n"\ndone <<\'EOF\'\nprint(1)\nEOF',
    'if [[ "$name" =~ (py|python)$ ]]; then echo yes; fi',
    'if [[ "$name" =~ ^(python|py)$ ]]; then echo yes; fi',
    'for f in *; do [[ $f =~ \\.(py|js)$ ]] && echo "$f"; done',
    "echo $'it\\'s done'; echo 'next: a; python; b'",
    "git commit -m $'fix: don\\'t start\\npython\\nwith nothing'",
    'curl -s https://example.com/x.py | tee >(python -) > /dev/null',
    'git commit -m "$(cat <<\'EOF\'\nfix: refuse python - <<EOF with nothing\n\npython\nEOF\n)"',
    "cat > notes.md <<'EOF'\nNever write:\npython - <<'PY'\nPY\nor\npython\nEOF",
    "cat > pkgs.txt <<'EOF'\ngit\npython\nffmpeg\nEOF",
    'printf "%s\\n" "git\npython\nffmpeg" > pkgs.txt',
    "echo 'git\npython\nffmpeg' > pkgs.txt",
    'tools=(\n  python\n  node\n)\nfor t in "${tools[@]}"; do command -v "$t"; done',
    'cmd=(python -m pytest -q); "${cmd[@]}"',
    'for t in \\\n  python \\\n  python3; do\n  command -v $t\ndone',
    "# don't run this yet\npython script.py  # it's fine; python\nls",
    '# python - <<EOF hangs\nls',
    'cat a.py \\\n  | python -',
    'for f in a b; do\n  echo "print(\'$f\')"\ndone |\npython',
    "cat <<'EOF' | python -\nprint(1)\nEOF",
    "cat <<'A' <<'B'; python - <<'C'\na\nA\nb\nB\nprint(1)\nC",
    'python -c "$(cat <<\'EOF\'\nprint(1)\nEOF\n)"',
    'python - "$x" <<EOF\nimport sys\nprint(sys.argv)\nEOF',
    "python - \\\n  --flag <<'EOF'\nprint(1)\nEOF",
    'if true; then\n\tpython - <<-EOF\n\tprint(1)\n\tEOF\nfi',
    'python <(echo "print(1)")',
    'python - < <(cat a.py)',
    'cd x && python < a.py',
    'v=`python --version 2>&1`; echo "$v"; x=`cd a; python -c "print(1)"`',
    'x=`echo "print(1)" | python -`',
    'out=$(echo "$code" | python -); echo "$out"',
    'n=$((1 << 4)); echo $(( n > 3 ? 1 : 0 )); (( n++ )); python script.py',
    'for ((i=0; i<3; i++)); do python script.py $i; done',
    'if [ "$x" = python ] || [[ $y == py ]]; then which python; type py; fi',
    'for p in python python3 py; do command -v $p; done; echo python; ls py; cd python && ls',
    'PY=python; PYTHON=${PYTHON:-python}; export PY\n"$PY" script.py; $PYTHON -m pytest',
    'bash -c \'cd x && python -\' < a.py; ssh host "cd x; python -" < a.py',
    'docker exec -i box python - < a.py',
    'python -u -X utf8 -W ignore script.py; python -Ic "print(1)"; python -um pytest; python -V; python --version; py -3 script.py; py -0p',
    'uv run --project plugins/story-shorts python -m pytest -q; timeout 60 python script.py; env X=1 python script.py; time python script.py; nohup python server.py &',
    'exec python "$@"',
    "find . -name '*.py' -exec python {} \\; ; ls | xargs -I{} python {}",
    'cd "C:/proj" && source .venv/Scripts/activate 2>/dev/null; export PYTHONUTF8=1\nif ! command -v python >/dev/null 2>&1; then\n  echo "no python" >&2; exit 1\nfi\nfor f in tests/test_*.py; do\n  name=$(basename "$f" .py)\n  python -m pytest "$f" -q 2>&1 | tail -3 || { echo "failed: $name"; break; }\ndone\npython - "$name" <<\'EOF\'\nimport sys\nprint("it\'s", sys.argv[1])\nEOF\necho "done: $(date +%H:%M)"',
    'jq -r \'.[] | select(.lang == "python") | .name\' x.json | awk \'{ if ($1 == "python") print }\'; sed -n \'/^python$/p\' f',
    'C:/Python314/python.exe -c "print(1)"; "C:\\Python314\\python.exe" --version',
    'python script.py > out.txt 2>&1 < /dev/null; python -c "print(1)" 2>/dev/null >&2; exec 3<&0; python script.py <&3',
    'echo {a,b}.py; ls !(python); cp x.{py,txt} d/; find . -name "*.py" -exec wc -l {} +',
    'echo "version: $(python -c "import sys; print(\'%d.%d\' % sys.version_info[:2])") on $(uname)"',
    'select t in python node; do echo $t; break; done < /dev/null',
]


@pytest.mark.parametrize("command", NOTHING_TO_RUN)
def test_a_python_with_nothing_to_run_is_refused_on_windows(command):
    """It opens its prompt on the null device and loops at full processor load."""
    r = _no_empty_python(command)
    assert r.returncode == 2 and "nothing to run" in r.stderr


def test_elsewhere_such_a_python_is_let_through():
    assert _no_empty_python("python -", system="").returncode == 0  # it ends by itself there


@pytest.mark.parametrize("command", SOMETHING_TO_RUN)
def test_a_command_that_ends_by_itself_is_let_through(command):
    r = _no_empty_python(command)
    assert (r.returncode, r.stderr) == (0, "")


@pytest.mark.parametrize("payload", ["", "python -", '{"tool_input": {"py": 1}}', '{"tool_input": {"command": "python -'])
def test_input_it_cannot_read_never_blocks(payload):
    r = subprocess.run([BASH, _bash_path(PLUGIN / "hooks" / "no-empty-python")], capture_output=True, text=True,
                       input=payload, env={**os.environ, "OS": "Windows_NT"})
    assert r.returncode == 0


def test_a_very_long_command_is_not_read():
    assert _no_empty_python("echo '" + "py " * 20000 + "'; python -").returncode == 0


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
