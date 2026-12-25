"""The repository passes its lint rules (ruff.toml at the root)."""
import importlib.util
import subprocess
import sys

import pytest

from conftest import PLUGIN


def test_ruff_finds_nothing():
    if importlib.util.find_spec("ruff") is None:
        pytest.skip("ruff is not installed: run `uv sync --project plugins/story-shorts --frozen --inexact`")
    got = subprocess.run([sys.executable, "-m", "ruff", "check", "--no-cache", "."], cwd=PLUGIN.parents[1],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert got.returncode == 0, got.stdout + got.stderr
