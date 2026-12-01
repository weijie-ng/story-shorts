"""`story-shorts doctor`: check the machine and the project setup."""
import importlib.util
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from story_shorts import __version__
from story_shorts.project import ProjectError, find_root, load_config, load_key

_IMPORTS = (
    ("google.genai", "pip install google-genai"),
    ("PIL", "pip install pillow"),
    ("numpy", "pip install numpy"),
    ("cv2", "pip install opencv-python-headless"),
)


@dataclass
class Check:
    name: str
    ok: bool
    fix: str


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _stage_table_check(root: Path) -> Check:
    from story_shorts.status import OLD_TABLE, parse_production, table_matches

    ok = False
    try:
        ok = table_matches(parse_production((root / "production.md").read_text(encoding="utf-8")))
    except (ProjectError, OSError):
        pass
    return Check(f"stage table matches story-shorts {__version__}", ok, OLD_TABLE)


def _blender_check(root: Path | None) -> Check:
    from story_shorts import blender

    fix = "install Blender 5.2 or newer, or set [blender] path in story-shorts.toml"
    ok = False
    try:
        cfg = load_config(root) if root is not None else None
        ok = blender.blender_version(blender.find_blender(cfg)) >= (5, 2)
    except Exception:
        pass
    return Check("blender >= 5.2", ok, fix)


def run_checks(root: Path | None) -> list[Check]:
    checks = [Check(f"python >= 3.10 ({sys.executable})", sys.version_info >= (3, 10), "install Python 3.10 or newer"),
              Check("uv", shutil.which("uv") is not None,
                    "install uv (https://docs.astral.sh/uv/getting-started/installation/); the plugin's "
                    "story-shorts command runs through it")]
    for tool in ("ffmpeg", "ffprobe"):
        checks.append(Check(tool, shutil.which(tool) is not None, f"install ffmpeg (it provides {tool}) and put it on PATH"))
    for mod, fix in _IMPORTS:
        checks.append(Check(f"import {mod}", _has_module(mod), fix))
    checks.append(_blender_check(root))
    if root is not None:
        try:
            load_key(root)
            key = Check("GEMINI_API_KEY", True, "")
        except ProjectError:
            key = Check("GEMINI_API_KEY", False, "add GEMINI_API_KEY=... to the project's .env file")
        checks.append(key)
        checks.append(_stage_table_check(root))
    return checks


def register(sub) -> None:
    sub.add_parser("doctor", help="Check uv, ffmpeg, Blender, Python packages, API key and project files.")


def run(args) -> int:
    try:
        root = find_root()
    except ProjectError:
        root = None
    checks = run_checks(root)
    for c in checks:
        print(f"✓ {c.name}" if c.ok else f"✗ {c.name}: {c.fix}")
    return 0 if all(c.ok for c in checks) else 1
