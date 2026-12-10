"""HappyWan's rule set (story_shorts.happywan_checks), run through the prompt-check runner: advice only."""
from pathlib import Path

import pytest

from helpers import _clay_shot, _refs, _shot, _shots
from story_shorts import prompt_checks, prompts
from story_shorts.prompts import build_prompts


def _hw(root, model="alibaba/happywan"):
    (root / "story-shorts.toml").write_text(f'title = "T"\n[models]\nvideo = "{model}"\n', encoding="utf-8")


@pytest.fixture
def hw(project):
    _refs(project)
    _hw(project)
    return project


def _warn(root, *shots, route=None):
    """What the prompt-check runner says for these shots on the film at `root` (a HappyWan film)."""
    _shots(root, list(shots))
    spec = prompts._load(root, Path(prompts.SHOTS_FILE))
    if route:
        spec["defaults"]["route"] = route
    return prompt_checks.warnings(root, spec)


def _refshot(sid, n, action="Hero walks.", **kw):
    """A reference shot (no frames) with `n` attached images."""
    return _shot(sid, attach=[f"characters/c{i}/character-sheet" for i in range(n)], action=action, **kw)


def test_a_quiet_shot_earns_no_line(hw):
    assert _warn(hw, _shot("S01")) == []


def test_h1_a_prompt_over_25000_characters(hw):
    (line,) = _warn(hw, _shot("S01", action="x " * 13000))
    assert line.startswith("warn  S01: prompt is 26")
    assert "characters; other HappyWan providers document 25000 and OpenRouter none, so this is advice only" in line
    assert _warn(hw, _shot("S01", action="x " * 11000)) == []


def test_h2_dur_outside_2_to_45(hw):
    assert _warn(hw, _shot("S01", dur="50s")) == ["warn  S01: dur 50s is outside HappyWan's 2-45 s"]
    assert _warn(hw, _shot("S01", dur="1s")) == ["warn  S01: dur 1s is outside HappyWan's 2-45 s"]
    assert _warn(hw, _shot("S01", dur="45s"), _shot("S02", dur="2s")) == []


def test_h4_many_references_none_named(hw):
    (line,) = _warn(hw, _refshot("S01", 5))
    assert line.startswith("warn  S01: 5 reference images are attached but the prompt does not write 'Image N' for any of them; write")
    assert '("Image 1 is Mira: her face and costume only")' in line and '"attach" order' in line
    assert "story-shorts shot" in line


def test_h4_one_reference_is_exempt_and_two_need_names(hw):
    assert _warn(hw, _refshot("S01", 1)) == []
    assert len(_warn(hw, _refshot("S01", 2))) == 1


def test_h4_every_name_form_counts(hw):
    for action in ("Image 1 is Mira. Image 2 is Tom.", "@Image1 is Mira, @Image2 is Tom.",
                   "image 1 is Mira; image 2 is Tom."):
        assert _warn(hw, _refshot("S01", 2, action=action)) == [], action


def test_h4b_a_number_above_the_images_attached(hw):
    (line,) = _warn(hw, _refshot("S01", 5, action="Image 1, Image 2, Image 3, Image 4 and Image 5 are here, and Image 7 too."))
    assert line == "warn  S01: names Image 7 but only 5 are attached"


def test_h4c_fewer_names_than_images(hw):
    (line,) = _warn(hw, _refshot("S01", 5, action="Image 1 is Mira and Image 2 is Tom."))
    assert line == ("warn  S01: writes 'Image N' for 2 of 5 attached images (not for 3, 4, 5); "
                    "an image the prompt does not name is used loosely")


def test_a_shot_with_frames_gets_no_reference_advice(hw):
    shot = _shot("S01", mode="F2V", frames=["a", "b"], attach=[f"characters/c{i}/s" for i in range(5)])
    assert _warn(hw, shot) == []


def test_a_blender_shot_gets_no_happywan_line(hw):
    out = _warn(hw, _clay_shot("S04", dur="50s"))
    assert not any("HappyWan" in line for line in out)  # read by Omni's rules, a restyle


def test_defaults_route_is_read(hw):
    assert _warn(hw, _clay_shot("S04", dur="50s"), route="frames") == ["warn  S04: dur 50s is outside HappyWan's 2-45 s"]


# --- the hook in `story-shorts prompts` ---------------------------------------------------------

def test_prompts_prints_happywan_lines_on_a_happywan_film(project, capsys):
    _refs(project)
    _hw(project)
    _shots(project, [_shot("S01", dur="50s", camera="Slow push in.")])
    build_prompts(project)
    out = capsys.readouterr().out
    assert "warn  S01: dur 50s is outside HappyWan's 2-45 s" in out
    assert 'camera field does not say "One continuous shot' not in out  # an Omni check, off for HappyWan


def test_an_omni_film_gets_no_happywan_line(project, capsys):
    _refs(project)
    _shots(project, [_shot("S01", dur="50s", camera="Slow push in.")])
    build_prompts(project)
    out = capsys.readouterr().out
    assert "HappyWan" not in out and 'camera field does not say "One continuous shot' in out


def test_a_control_tag_warns_on_a_happywan_frames_shot_and_the_at_image_name_form_does_not(project, capsys):
    _refs(project)
    _hw(project)
    _shots(project, [_shot("S01", attach=["a", "b"], action="@Image1 is Mira, @Image2 is Tom.", location="A <FIRST_FRAME> room."),
                     _clay_shot("S04", action="@Image1 walks.")])
    for n in "ab":
        (project / "02_references" / f"{n}.png").write_bytes(b"x")
    build_prompts(project)
    out = capsys.readouterr().out
    control = [l for l in out.splitlines() if "has a control tag" in l]
    assert len(control) == 1 and control[0].startswith("warn  S01: location has a control tag (<FIRST_FRAME>)")
    names = [l for l in out.splitlines() if "a name form that only third-party sites use" in l]
    assert len(names) == 1 and names[0].startswith("warn  S04:")  # an Omni check: off for HappyWan's frames shot


# --- grouped shots ---

def test_a_grouped_shot_earns_no_reference_line(hw):
    two = [_refshot("S01", 2, group="G01")]
    assert _warn(hw, *two) == []
    assert _warn(hw, _refshot("S01", 2)) != []  # the same shot ungrouped is read


def test_h1_on_a_long_group_prompt(hw):
    spec = prompts._load(hw, Path(prompts.SHOTS_FILE)) if (hw / "05_prompts/shots.json").exists() else {"variables": {}}
    (line,) = prompt_checks.group_warnings(hw, spec, {"G01": "x" * 26000})
    assert line.startswith("warn  G01: prompt is 26000 characters; other HappyWan providers document 25000")
    assert prompt_checks.group_warnings(hw, spec, {"G01": "x" * 100}) == []


def test_a_rule_set_without_group_is_skipped(hw, monkeypatch):
    class Bare:
        def __init__(self, root, spec):
            pass

    monkeypatch.setitem(prompt_checks.RULE_SETS, "HappyWan", Bare)
    assert prompt_checks.group_warnings(hw, {"variables": {}}, {"G01": "x" * 99999}) == []
