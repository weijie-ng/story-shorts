"""The wording checks that fit every video model (story_shorts.wording_checks), and the table that scopes all checks."""
from pathlib import Path

import pytest

from helpers import _refs, _shot, _shots
from story_shorts import prompt_checks, prompts


def _film(project, model):
    if model:
        (project / "story-shorts.toml").write_text(f'title = "T"\n[models]\nvideo = "{model}"\n', encoding="utf-8")


def _spec(project, shots):
    _refs(project)
    _shots(project, shots)
    return prompts._load(project, Path(prompts.SHOTS_FILE))


def _ids(lines):
    return [line.split(": ", 1)[0].split()[-1] for line in lines]


def _fired(project, shots):
    """The (shot, check id) pairs the runner earns for these shots."""
    from story_shorts import prompt_checks as pc

    seen = []
    orig = pc._declared

    def spy(messages):
        seen.extend(m.check for m in messages)
        return orig(messages)

    pc._declared = spy
    try:
        pc.warnings(project, _spec(project, shots))
    finally:
        pc._declared = orig
    return seen


FAMILIES = [("Omni", None), ("HappyWan", "alibaba/happywan"), ("Unknown", "other/model-v1")]


@pytest.mark.parametrize("name,model", FAMILIES)
def test_every_any_scope_video_check_fires_for_every_family(project, monkeypatch, name, model):
    """A check declared "any" with a sample that needs no files must fire on a frames shot of every family."""
    _film(project, model)
    if name == "Unknown":
        monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Unknown")
    checks = [c for c in prompt_checks.DECLARED.values() if c.kind == "video" and c.scope == "any" and not c.fixture]
    assert {c.id for c in checks} >= {"W1", "W3"}
    for check in checks:
        fired = _fired(project, [_shot("S01", **check.trip)])
        assert check.id in fired, (name, check.id)


@pytest.mark.parametrize("field", ["camera", "lighting", "location", "action", "voice", "sound", "style"])
@pytest.mark.parametrize("tag", ["<FIRST_FRAME>", "<LAST_FRAME>", "<IMAGE_REF_0>", "<VIDEO_REF_0>", "[# Sources: 1]"])
def test_a_control_tag_is_named_in_any_field(project, field, tag):
    spec = _spec(project, [_shot("S01", **{field: f"Plain {tag} words."})])
    out = prompt_checks.warnings(project, spec)
    assert [l for l in out if "has a control tag" in l and l.split(": ", 1)[1].startswith(f"{field} ")]


@pytest.mark.parametrize("name,model", FAMILIES)
def test_a_control_tag_warns_on_a_frames_shot_of_every_family(project, monkeypatch, name, model):
    _film(project, model)
    if name == "Unknown":
        monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Unknown")
    out = prompt_checks.warnings(project, _spec(project, [_shot("S01", location="A room <FIRST_FRAME>.")]))
    assert any("location has a control tag (<FIRST_FRAME>)" in l for l in out)


def test_a_control_tag_warns_on_a_blender_shot_of_a_happywan_film(project):
    from helpers import _clay_shot

    _film(project, "alibaba/happywan")
    out = prompt_checks.warnings(project, _spec(project, [_clay_shot("S01", action="He <VIDEO_REF_1> walks.")]))
    assert any("action has a control tag (<VIDEO_REF_)" in l for l in out)


def test_the_message_names_no_model(project):
    out = prompt_checks.warnings(project, _spec(project, [_shot("S01", location="<LAST_FRAME>", sound="")]))
    text = " ".join(out)
    assert "control tag" in text and "SOUND is empty" in text
    assert "Omni" not in text and "HappyWan" not in text


@pytest.mark.parametrize("name,model", FAMILIES)
@pytest.mark.parametrize("sound,warns", [("", True), ("   ", True), ("No music.", False), ("Wind.", False)])
def test_an_empty_sound_warns_for_every_family(project, monkeypatch, name, model, sound, warns):
    _film(project, model)
    if name == "Unknown":
        monkeypatch.setattr(prompt_checks, "family", lambda root, route: "Unknown")
    out = prompt_checks.warnings(project, _spec(project, [_shot("S01", sound=sound)]))
    assert any("SOUND is empty" in l for l in out) is warns


def test_a_control_tag_in_a_group_prompt_warns(project, monkeypatch):
    spec = {"variables": {}, "shots": []}
    out = prompt_checks.group_warnings(project, spec, {"G01": "REFERENCES: Image 1 is Mira <IMAGE_REF_1>."})
    assert out == ["warn  G01: the group prompt has a control tag (<IMAGE_REF_) that a video model reads as plain words "
                   'or ignores; say it in plain words ("the red figure is Mira")']
    assert prompt_checks.group_warnings(project, spec, {"G01": "REFERENCES: Image 1 is Mira."}) == []


def test_a_group_reference_map_and_setup_are_read_through_the_built_prompt(project):
    """The built group prompt holds the map and the setup, so a tag written in either is found."""
    from story_shorts import grouping

    shots = [_shot("S01", group="G01", attach=["a"], dur="3s"), _shot("S02", group="G01", dur="3s")]
    spec = _spec(project, shots)
    (project / "02_references" / "a.png").write_bytes(b"x")
    spec["groups"] = {"G01": {"map": "Image 1 is Mira <IMAGE_REF_1>.", "setup": "Room <FIRST_FRAME>."}}
    prompt = grouping.build_prompt(project, spec, "G01")
    out = prompt_checks.group_warnings(project, spec, {"G01": prompt})
    assert len(out) == 1 and "(<IMAGE_REF_, <FIRST_FRAME>)" in out[0]
