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


def test_a_happywan_film_reads_frames_shots_with_its_rules_and_blender_shots_with_omnis(project):
    from helpers import _clay_shot

    (project / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "alibaba/happywan"\n', encoding="utf-8")
    spec = _spec(project, [_shot("S01", dur="50s", action="She never opens the door."),
                           _clay_shot("S02", action="She never opens the door.")])
    assert prompt_checks.family(project, "frames") == "HappyWan" and prompt_checks.family(project, "blender") == "Omni"
    out = prompt_checks.warnings(project, spec)
    s1 = [line for line in out if line.startswith("warn  S01:")]
    assert s1 == ["warn  S01: dur 50s is outside HappyWan's 2-45 s"]  # Omni's negative check did not read it
    assert any(line.startswith("warn  S02:") and "has a negative" in line for line in out)


def test_the_common_rule_set_runs_for_a_family_with_no_rule_set(project, monkeypatch):
    spec = _spec(project, [_shot("S01"), _shot("S02")])
    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Unknown")
    seen = []

    class Common:
        def __init__(self, root, spec):
            seen.append("built")

        def shot(self, raw, shot, texts, route):
            return [f"common read {raw['id']}"]

    monkeypatch.setattr(prompt_checks, "COMMON", Common)
    assert prompt_checks.warnings(project, spec) == ["warn  S01: common read S01", "warn  S02: common read S02"]
    assert seen == ["built"]  # built once, for every shot


def test_the_common_messages_follow_the_models_own(project, monkeypatch):
    spec = _spec(project, [_shot("S01", action="She never opens the door.")])
    monkeypatch.setattr(prompt_checks, "COMMON",
                        lambda root, spec: type("C", (), {"shot": lambda self, *a: ["common message"]})())
    out = prompt_checks.warnings(project, spec)
    assert out[-1] == "warn  S01: common message" and any("has a negative" in line for line in out[:-1])


def test_group_warnings_ask_the_rule_set_of_the_models_family(project, monkeypatch):
    class Other:
        def __init__(self, root, spec):
            pass

        def group(self, gid, prompt):
            return [f"read {len(prompt)} characters"]

    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Other")
    monkeypatch.setitem(prompt_checks.RULE_SETS, "Other", Other)
    assert prompt_checks.group_warnings(project, {}, {"G01": "abc"}) == ["warn  G01: read 3 characters"]
    assert prompt_checks.group_warnings(project, {}, {}) == []


def test_a_family_with_no_rule_set_gets_no_group_checks(project, monkeypatch):
    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Nobody")
    assert prompt_checks.group_warnings(project, {}, {"G01": "abc"}) == []
