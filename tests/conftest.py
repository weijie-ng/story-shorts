import json
import os
import shutil
from pathlib import Path

import pytest


def _have_blender() -> bool:
    from story_shorts.blender import find_blender
    from story_shorts.project import ProjectError

    try:
        find_blender(None)  # PATH, then the usual install folders, as `story-shorts` looks
        return True
    except ProjectError:
        return False


def pytest_collection_modifyitems(config, items):
    """Skip a marked test when what it needs is missing: `ffmpeg` (ffmpeg and ffprobe on PATH), `blender`
    (a Blender found) and `live` (paid calls, only with STORY_SHORTS_LIVE=1)."""
    missing = {}
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        missing["ffmpeg"] = "needs ffmpeg and ffprobe on PATH"
    if not _have_blender():
        missing["blender"] = "no Blender found"
    if os.environ.get("STORY_SHORTS_LIVE") != "1":
        missing["live"] = "calls paid APIs; set STORY_SHORTS_LIVE=1 to run it"
    for item in items:
        for marker, reason in missing.items():
            if item.get_closest_marker(marker):
                item.add_marker(pytest.mark.skip(reason=reason))
                break


def _find_bash():
    """A bash that runs the plugin's sh scripts: on Windows, Git for Windows' bash next to git, else a bash on PATH
    that is not WSL's launcher (System32 or WindowsApps), which reads Windows paths differently. None when there
    is no such bash."""
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            here = Path(git).resolve().parent  # Git\cmd or Git\mingw64\bin
            for base in (here.parent, here.parent.parent):
                for rel in ("bin/bash.exe", "usr/bin/bash.exe"):
                    if (base / rel).is_file():
                        return str(base / rel)
    bash = shutil.which("bash")
    if bash and os.name == "nt" and any(part in bash.lower() for part in ("\\system32\\", "\\windowsapps\\")):
        return None
    return bash


BASH = _find_bash()

@pytest.fixture(autouse=True)
def _no_local_comfyui(monkeypatch):
    """No test asks a ComfyUI that happens to run on this machine; one that needs a ComfyUI starts a fake and names it."""
    from story_shorts import comfy

    monkeypatch.setattr(comfy, "DEFAULT_URL", "off")


@pytest.fixture
def project(tmp_path):
    (tmp_path / "story-shorts.toml").write_text('title = "Test Film"\n', encoding="utf-8")
    (tmp_path / ".env").write_text("GEMINI_API_KEY=test-key\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def film(tmp_path):
    from story_shorts.init import init_project

    root = tmp_path / "film"
    init_project(root, title="Test Film")
    (root / ".env").write_text("GEMINI_API_KEY=test-key\n", encoding="utf-8")
    return root


@pytest.fixture
def film_with_shots(film):
    from helpers import build_film

    return build_film(film)


@pytest.fixture
def make_clip():
    from helpers import make_clip as _make_clip

    return _make_clip


def spend_lines(root):
    """The parsed lines of .story-shorts/spend.jsonl, or []."""
    path = Path(root) / ".story-shorts" / "spend.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "story-shorts"
# Skill folders vendored unchanged from upstream (scenario-labs/skills, EL4CTEO/blender-skills; both MIT)
VENDORED_PREFIXES = ("scenario-blender-", "blender-")


@pytest.fixture(autouse=True)
def _every_prompt_check_message_is_declared(monkeypatch):
    """A prompt-check message must be a Finding of a declared check (prompt_checks.DECLARED) in every test."""
    from story_shorts import prompt_checks

    monkeypatch.setattr(prompt_checks, "STRICT", True)
