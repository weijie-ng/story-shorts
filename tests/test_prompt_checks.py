"""The runner that reads each shot with its model's rule set (story_shorts.prompt_checks)."""
from pathlib import Path

import pytest

from helpers import _refs, _shot, _shots
from story_shorts import prompt_check_types, prompt_checks, prompts
from story_shorts.prompt_checks import Finding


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
            return [Finding(f"other model read {raw['id']} on {route}", "H2")]

    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Other")
    monkeypatch.setitem(prompt_checks.RULE_SETS, "Other", Other)
    out = prompt_checks.warnings(project, spec)
    assert out == ["warn  S01: other model read S01 on frames"]  # Omni's negative check did not run on it
    assert seen == ["built"]


def test_a_family_with_no_rule_set_gets_no_checks(project, monkeypatch):
    spec = _spec(project, [_shot("S01", action="She never opens the door.")])
    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Unknown")
    assert prompt_checks.warnings(project, spec) == []  # no model checks, and nothing for the common ones to say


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
            return [Finding(f"common read {raw['id']}", "W1")]

    monkeypatch.setattr(prompt_checks, "COMMON", Common)
    assert prompt_checks.warnings(project, spec) == ["warn  S01: common read S01", "warn  S02: common read S02"]
    assert seen == ["built"]  # built once, for every shot


def test_the_common_messages_follow_the_models_own(project, monkeypatch):
    spec = _spec(project, [_shot("S01", action="She never opens the door.")])
    monkeypatch.setattr(prompt_checks, "COMMON",
                        lambda root, spec: type("C", (), {"shot": lambda self, *a: [Finding("common message", "W1")]})())
    out = prompt_checks.warnings(project, spec)
    assert out[-1] == "warn  S01: common message" and any("has a negative" in line for line in out[:-1])


def test_group_warnings_ask_the_rule_set_of_the_models_family(project, monkeypatch):
    class Other:
        def __init__(self, root, spec):
            pass

        def group(self, gid, prompt):
            return [Finding(f"read {len(prompt)} characters", "H1")]

    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Other")
    monkeypatch.setitem(prompt_checks.RULE_SETS, "Other", Other)
    assert prompt_checks.group_warnings(project, {}, {"G01": "abc"}) == ["warn  G01: read 3 characters"]
    assert prompt_checks.group_warnings(project, {}, {}) == []


def test_a_family_with_no_rule_set_gets_no_model_group_checks(project, monkeypatch):
    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Nobody")
    assert prompt_checks.group_warnings(project, {"variables": {}, "shots": []}, {"G01": "abc"}) == []


def test_group_common_runs_for_a_family_with_no_rule_set(project, monkeypatch):
    monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Nobody")
    out = prompt_checks.group_warnings(project, {"variables": {}, "shots": []}, {"G01": "Start <FIRST_FRAME> here."})
    assert len(out) == 1 and out[0].startswith("warn  G01: the group prompt has a control tag (<FIRST_FRAME>)")


def test_every_check_declares_scope_and_source():
    families = {"video": set(prompt_checks.RULE_SETS), "image": set(prompt_checks.IMAGE_RULE_SETS),
                "tts": set(prompt_checks.TTS_RULE_SETS)}
    assert prompt_checks.DECLARED
    assert {c.kind for c in prompt_checks.DECLARED.values()} == set(prompt_check_types.KINDS)
    for check in prompt_checks.DECLARED.values():
        assert check.kind in prompt_check_types.KINDS and check.evidence in prompt_check_types.EVIDENCE, check.id
        assert check.scope in families[check.kind] | {"any"}, check.id
        assert check.source.strip() and check.trip, check.id


def test_a_check_id_is_declared_once():
    import importlib
    import pkgutil

    import story_shorts

    modules = [importlib.import_module(f"story_shorts.{m.name}") for m in pkgutil.iter_modules(story_shorts.__path__) if not m.name.startswith("__")]
    ids = [c.id for m in modules for c in getattr(m, "CHECKS", []) if hasattr(c, "trip")]  # a module with a CHECKS joins DECLARED
    assert len(ids) == len(set(ids)) == len(prompt_checks.DECLARED)


def test_a_message_with_no_declared_check_is_refused_under_strict(project, monkeypatch):
    spec = _spec(project, [_shot("S01")])

    class Plain:
        def __init__(self, root, spec):
            pass

        def shot(self, raw, shot, texts, route):
            return ["a plain string"]

    monkeypatch.setitem(prompt_checks.RULE_SETS, "Omni", Plain)
    with pytest.raises(ValueError, match="no declared check"):
        prompt_checks.warnings(project, spec)
    monkeypatch.setattr(prompt_checks, "STRICT", False)
    assert prompt_checks.warnings(project, spec) == ["warn  S01: a plain string"]


def test_a_finding_is_a_plain_string_with_its_check():
    f = Finding("text", "W1")
    assert f == "text" and f.check == "W1" and f"warn  S01: {f}" == "warn  S01: text"


def test_edit_instructions_are_read_by_omnis_wording_checks_and_the_common_ones(project):
    spec = _spec(project, [_shot("S01", edits={"fix": "Remove the <IMAGE_REF_1> lamp and never show the door.",
                                                "ok": "Make the lamp blue."})])
    out = prompt_checks.instruction_warnings(project, spec)
    assert len(out) == 2 and all(line.startswith("warn  S01: ") for line in out)
    assert "has a negative" in out[0] and 'edit "fix"' in out[0] and "control tag (<IMAGE_REF_)" in out[1]
    assert not any('"ok"' in line for line in out)


@pytest.mark.parametrize("check_id", sorted(c.id for c in prompt_checks.DECLARED.values() if c.kind == "video" and not c.fixture))
def test_every_declared_check_fires_on_its_own_sample(project, check_id):
    """The sample a check declares trips it, on a film whose model is in the check's family."""
    check = prompt_checks.DECLARED[check_id]
    if check.scope == "HappyWan":
        (project / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "alibaba/happywan"\n', encoding="utf-8")
    spec = _spec(project, [_shot("S01", **check.trip)])
    messages = []
    orig = prompt_checks._declared
    prompt_checks._declared = lambda ms: (messages.extend(ms), orig(ms))[1]
    try:
        prompt_checks.warnings(project, spec)
    finally:
        prompt_checks._declared = orig
    assert check_id in {m.check for m in messages}


@pytest.mark.parametrize("model", ["google/gemini-omni", "alibaba/happywan"])
def test_an_attach_of_an_image_made_for_review_is_warned_on_every_model(project, model):
    """V1 reads a shot's attach, a group's own attach and a member's attach, whatever the model."""
    (project / "story-shorts.toml").write_text(f'title = "T"\n[models]\nvideo = "{model}"\n', encoding="utf-8")
    key = "style/colour-script/cold-night"
    spec = _spec(project, [_shot("S01", attach=["characters/a/sheet", key], group="G01"), _shot("S02", group="G01")])
    spec["groups"] = {"G01": {"attach": ["locations/attic/color-keys"]}}
    out = [line for line in prompt_checks.warnings(project, spec) if line.startswith("warn  S01:") and "attach lists" in line]
    assert len(out) == 1 and f"attach lists {key}, a colour-script key image" in out[0]
    assert "`story-shorts shot` leaves it out" in out[0] and "STYLE and LIGHTING" in out[0]
    (group,) = [m for m in prompt_checks.group_warnings(project, spec, {"G01": "A prompt."}) if "attach lists" in m]
    assert "locations/attic/color-keys, a location's colour keys" in group
    assert not [m for m in prompt_checks.warnings(project, spec) if "attach lists" in m and "S02" in m]


def test_an_edit_instruction_is_read_by_the_rule_set_of_the_restyle_models_family(project, monkeypatch):
    import dataclasses

    from story_shorts import model_table

    spec = _spec(project, [_shot("S01")])
    spec["shots"][0]["edits"] = {"fix": "Never show the door."}
    assert prompt_checks.edit_family(project) == "Omni"
    assert "has a negative" in "\n".join(prompt_checks.instruction_warnings(project, spec))
    rec = dataclasses.replace(model_table.OMNI, family="Zed")
    monkeypatch.setitem(model_table.VIDEO_MODELS, "acme/zed", rec)
    (project / "story-shorts.toml").write_text('title = "Test Film"\n[models]\nvideo = "acme/zed"\n', encoding="utf-8")
    assert prompt_checks.edit_family(project) == "Zed"  # a family with no rule set: no model checks, the common ones still run
    assert "has a negative" not in "\n".join(prompt_checks.instruction_warnings(project, spec))
    spec["shots"][0]["edits"] = {"fix": "Remove the <IMAGE_REF_1> lamp."}
    assert "control tag" in "\n".join(prompt_checks.instruction_warnings(project, spec))
