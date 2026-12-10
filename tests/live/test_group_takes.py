"""Live comparison of one grouped take with the same shots made one by one (item 7 of #79). PAID.

It never runs in the normal suite. It is skipped unless every one of these is set:

  STORY_SHORTS_LIVE=1            the switch for all live tests
  OPENROUTER_API_KEY             the video model's key
  GEMINI_API_KEY                 the review's key
  STORY_SHORTS_LIVE_FILM         a film folder with one group (3 to 4 shots, a reference group), every reference
                                 and frame made, and `[budget] cap_usd` set in its story-shorts.toml
  STORY_SHORTS_LIVE_MAX_USD      optional: the most the whole test may estimate (default 8)

It spends the estimate of the group (its dry run's total, which holds the review of each piece and of the group)
and of each member alone (its lone video price, plus the review `shot` runs after it), at the test resolution. It asserts only that the
run happened and the comparison table exists, never a quality number. The procedure, who reads the result and
the decision rules are in skills/camera/references/grouped-takes-test.md.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from story_shorts.project import load_config

HERE = Path(__file__).parent
FILM = os.environ.get("STORY_SHORTS_LIVE_FILM", "")
KEYS = ("OPENROUTER_API_KEY", "GEMINI_API_KEY")
MAX_USD = float(os.environ.get("STORY_SHORTS_LIVE_MAX_USD", "8"))
TIMEOUT_S = 60 * 60  # a 45 s take took 10 to 12 minutes; a run of members alone takes as long again

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("STORY_SHORTS_LIVE") != "1", reason="calls paid APIs; set STORY_SHORTS_LIVE=1"),
    pytest.mark.skipif(not all(os.environ.get(k) for k in KEYS), reason=f"needs {' and '.join(KEYS)}"),
    pytest.mark.skipif(not FILM or not Path(FILM).is_dir(), reason="STORY_SHORTS_LIVE_FILM names no film folder"),
]


def _compare_module():
    spec = importlib.util.spec_from_file_location("group_compare", HERE / "group_compare.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _story_shorts(film: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "story_shorts", *args], cwd=film, capture_output=True, text=True,
                          timeout=TIMEOUT_S, encoding="utf-8")


def _total(out: str) -> float:
    m = re.search(r"^Total US\$([\d.]+)", out, re.M)
    assert m, f"no estimate in the dry run:\n{out}"
    return float(m.group(1))


def _alone_prices(out: str, ids: list) -> dict:
    """Each member's lone price, from the 'If a shot needs a retake: S01 alone US$0.20 (7 s); ...' line."""
    prices = {}
    for sid in ids:
        m = re.search(rf"{sid} alone US\$([\d.]+)", out)
        assert m, f"no lone price for {sid} in the dry run:\n{out}"
        prices[sid] = float(m.group(1))
    return prices


def _keep_newest_take(film: Path, sid: str) -> None:
    """Tick the Kept column of the shot's newest take (the one just made alone), as the camera does when the
    director picks it. The group's piece of the same shot stays unticked, so the chain follows the one-by-one arm."""
    f = film / "05_prompts" / f"{sid}.md"
    lines = f.read_text(encoding="utf-8").splitlines()
    rows = [i for i, ln in enumerate(lines) if re.match(r"^\|\s*T\d+\s*\|", ln)]
    assert rows, f"{sid}.md has no take row"
    lines[rows[-1]] = re.sub(r"^(\|\s*T\d+\s*\|\s*\S+\s*\|)\s*\|", r"\1 ✓ |", lines[rows[-1]])
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _group(film: Path) -> tuple:
    """(group id, member ids): the film must hold exactly one group of 3 or 4 shots."""
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    members: dict = {}
    for shot in spec.get("shots", []):
        if shot.get("group"):
            members.setdefault(shot["group"], []).append(shot["id"])
    assert len(members) == 1, f"the film must hold one group, it holds {sorted(members)}"
    gid, ids = next(iter(members.items()))
    assert 3 <= len(ids) <= 4, f"{gid} has {len(ids)} shots; the test needs 3 or 4"
    return gid, ids


def test_grouped_take_against_the_same_shots_one_by_one():
    film = Path(FILM)
    config = tomllib.loads((film / "story-shorts.toml").read_text(encoding="utf-8"))
    assert config.get("budget", {}).get("cap_usd"), "set [budget] cap_usd in the film's story-shorts.toml first"
    gid, ids = _group(film)

    # every estimate first: nothing is sent until the whole test fits the limit. A chained shot cannot be estimated
    # alone before the piece ahead of it is kept, so each lone price comes from the group's own retake line. That
    # price is video only; `shot` also reviews each take it makes (unless told not to), so one review is added per shot.
    dry = _story_shorts(film, "shot", gid, "--dry-run")
    assert dry.returncode == 0, dry.stdout + dry.stderr
    review = load_config(film).prices["review_call"]
    estimates = {gid: _total(dry.stdout),
                 **{sid: price + review for sid, price in _alone_prices(dry.stdout, ids).items()}}
    assert sum(estimates.values()) <= MAX_USD, (
        f"estimated US${sum(estimates.values()):.2f} is over STORY_SHORTS_LIVE_MAX_USD ({MAX_USD:g}): {estimates}")

    grouped = _story_shorts(film, "shot", gid)
    assert grouped.returncode == 0, grouped.stdout + grouped.stderr
    sidecars = sorted((film / "06_generations" / "_groups").glob(f"{gid}_R*.json"))
    assert sidecars, "the group run left no sidecar"
    run = sidecars[-1].name.split("_")[1]

    for sid in ids:  # the first with the group's references and map, the rest chained from the piece before it: today's way
        alone = _story_shorts(film, "shot", sid, "--alone")
        assert alone.returncode == 0, alone.stdout + alone.stderr
        _keep_newest_take(film, sid)  # the next shot chains from this one, so its take must be kept

    # No check-clip step: `shot` already reviewed every take above (the pieces, the group, each lone take), and
    # `check-clip --all` would also review every other pending take in the film, which the estimate does not hold.

    result = _compare_module().compare(film, gid, run)
    table = film / "qc" / "groups" / f"{gid}_comparison.md"
    assert table.is_file() and "| Measure | Grouped | Alone |" in table.read_text(encoding="utf-8")
    assert result["shots"] == ids
