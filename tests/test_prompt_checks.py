"""The runner that reads each shot with its model's rule set (story_shorts.prompt_checks)."""
from pathlib import Path

from helpers import _refs, _shot, _shots
from story_shorts import prompt_checks, prompts


def _spec(project, shots):
    _refs(project)
    _shots(project, shots)
    return prompts._load(project, Path(prompts.SHOTS_FILE))


def test_a_shot_is_read_by_the_rule_set_of_its_models_family(project, monkeypatch):
    spec = _spec(project, [_shot("S01", action="She never opens the door.")])
    seen = []

    class Other:
        def __init__(self, root, spec):
            seen.append("built")

        def shot(self, raw, shot, texts, route):
            return [f"other model read {raw['id']} on {route}"]

    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Other")
    monkeypatch.setitem(prompt_checks.RULE_SETS, "Other", Other)
    out = prompt_checks.warnings(project, spec)
    assert out == ["warn  S01: other model read S01 on frames"]  # Omni's negative check did not run on it
    assert seen == ["built"]


def test_a_family_with_no_rule_set_gets_no_checks(project, monkeypatch):
    spec = _spec(project, [_shot("S01", action="She never opens the door.")])
    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Unknown")
    assert prompt_checks.warnings(project, spec) == []


def test_omni_is_the_default_and_keeps_its_checks(project):
    spec = _spec(project, [_shot("S01", action="She never opens the door.")])
    out = prompt_checks.warnings(project, spec)
    assert any("has a negative" in line for line in out)
