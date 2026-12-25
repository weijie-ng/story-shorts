"""Find and run Blender headless."""
import contextlib
import glob
import re
import shutil
import subprocess
import sys
from pathlib import Path

from story_shorts import project, tether
from story_shorts.project import ProjectError

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def _standard_candidates() -> list[Path]:
    if sys.platform == "win32":
        found = glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe")

        def key(p: str):
            m = re.search(r"Blender (\d+)\.(\d+)", p)
            return (int(m[1]), int(m[2])) if m else (0, 0)

        return [Path(p) for p in sorted(found, key=key, reverse=True)]
    if sys.platform == "darwin":
        return [Path("/Applications/Blender.app/Contents/MacOS/Blender")]
    return []


def find_blender(cfg) -> Path:
    if cfg is not None and cfg.blender.get("path"):
        exe = Path(cfg.blender["path"])
        if not exe.is_file():
            raise ProjectError(f"story-shorts.toml [blender] path = {str(exe)!r} does not exist: fix it, or set it to "
                               '"" to look on PATH and in the usual install folders')
        return exe
    on_path = shutil.which("blender")
    if on_path:
        return Path(on_path)
    for p in _standard_candidates():
        if p.is_file():
            return p
    raise ProjectError("Blender not found: install Blender 5.2 or newer, or set [blender] path in story-shorts.toml")


def blender_version(exe: Path, *, runner=subprocess.run) -> tuple[int, int]:
    out = runner([str(exe), "--version"], capture_output=True, text=True, timeout=60)
    m = re.search(r"Blender (\d+)\.(\d+)", out.stdout or "")
    if not m:
        raise ProjectError(f"could not read the Blender version from {exe}")
    return int(m[1]), int(m[2])


_SKILL_FORM = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]*)/([A-Za-z0-9_-]+\.py)")


def resolve_skill_script(script: str, plugin_root: Path = PLUGIN_ROOT) -> str:
    """`skill:<skill>/<script>.py` -> the bundled script's path; any other text is returned unchanged."""
    if not script.startswith("skill:"):
        return script
    m = _SKILL_FORM.fullmatch(script[len("skill:"):])
    if not m:
        raise ProjectError(f"{script}: expected skill:<skill>/<script>.py, with a plain skill name and script file name")
    path = plugin_root / "skills" / m[1] / "scripts" / m[2]
    if not path.is_file():
        raise ProjectError(f"{script}: no such bundled script, looked for {path}")
    return str(path)


def script_paths() -> list[Path]:
    paths = [Path(__file__).resolve().parent.parent]
    paths += sorted(PLUGIN_ROOT.glob("skills/scenario-blender-*/scripts"))
    return [p for p in paths if p.is_dir()]


def blender_argv(exe, script, blend=None, args=(), paths=()) -> list[str]:
    argv = [str(exe), "-b"]
    if blend:
        argv.append(str(blend))
    expr = "import sys; sys.path[:0] = [%s]" % ", ".join(repr(str(p)) for p in paths)
    argv += ["--factory-startup", "--python-exit-code", "1", "--python-expr", expr, "-P", str(script), "--", *map(str, args)]
    return argv


def _run_tethered(argv, log=None) -> subprocess.CompletedProcess:
    """`subprocess.run`, except that Blender ends when this process does, however it ends: tether.py runs it, and
    this process holds the other end of the tether's stdin. Blender writes straight to this process's output, or all of
    it to the open file `log`."""
    with subprocess.Popen([sys.executable, "-I", "-S", tether.__file__, *argv], stdin=subprocess.PIPE, stdout=log,
                          stderr=None if log is None else subprocess.STDOUT) as tethered:
        while tethered.poll() is None:  # a wait with a limit lets Ctrl+C in on Windows; it ends with Blender
            with contextlib.suppress(subprocess.TimeoutExpired):
                tethered.wait(0.5)
    return subprocess.CompletedProcess(argv, tethered.returncode)


def run_blender(root, script, blend=None, args=(), *, runner=_run_tethered) -> int:
    cfg = project.load_config(root) if root is not None else None
    exe = find_blender(cfg)
    argv = blender_argv(exe, script, blend, args, script_paths())
    return runner(argv).returncode


def register(sub) -> None:
    p = sub.add_parser("blender", help="Find and run Blender headless.")
    bsub = p.add_subparsers(dest="blender_command", metavar="<run|path>")
    r = bsub.add_parser("run", help="Run a Python script in headless Blender, or skill:<skill>/<script>.py for a bundled skill's script; args after -- go to the script.")
    r.add_argument("script")
    r.add_argument("blend", nargs="?")
    bsub.add_parser("path", help="Print the Blender executable and version.")


def run(args) -> int:
    try:
        root = project.find_root(layout=False)  # only the config is read: no film paths are built
    except ProjectError:
        root = None
    if args.blender_command == "path":
        cfg = project.load_config(root) if root is not None else None
        exe = find_blender(cfg)
        major, minor = blender_version(exe)
        print(f"{exe}  (Blender {major}.{minor})")
        return 0
    if args.blender_command == "run":
        return run_blender(root, resolve_skill_script(args.script), args.blend, args.passthrough)
    raise ProjectError("usage: story-shorts blender <run|path>")
