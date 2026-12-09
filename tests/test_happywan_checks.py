"""HappyWan's own advisory checks (story_shorts.happywan_checks): advice only, for Frames-route shots."""
import pytest

from helpers import _clay_shot, _refs, _shot, _shots
from story_shorts import happywan_checks
from story_shorts.prompts import build_prompts


def _spec(*shots):
    return {"variables": {}, "defaults": {"style": "STY", "voice": "No dialogue.", "text": "none"},
            "shots": list(shots)}


def _warn(*shots):
    return happywan_checks.warnings(None, _spec(*shots))


def _refshot(sid, n, action="Hero walks.", **kw):
    """A reference shot (no frames) with `n` attached images."""
    return _shot(sid, attach=[f"characters/c{i}/character-sheet" for i in range(n)], action=action, **kw)


def test_a_quiet_shot_earns_no_line():
    assert _warn(_shot("S01")) == []


def test_h1_a_prompt_over_25000_characters():
    (line,) = _warn(_shot("S01", action="x " * 13000))
    assert line.startswith("warn  S01: prompt is 26")
    assert "characters; other HappyWan providers document 25000 and OpenRouter none, so this is advice only" in line
    assert _warn(_shot("S01", action="x " * 11000)) == []


def test_h2_dur_outside_2_to_45():
    assert _warn(_shot("S01", dur="50s")) == ["warn  S01: dur 50s is outside HappyWan's 2-45 s"]
    assert _warn(_shot("S01", dur="1s")) == ["warn  S01: dur 1s is outside HappyWan's 2-45 s"]
    assert _warn(_shot("S01", dur="45s"), _shot("S02", dur="2s")) == []


def test_h4_many_references_none_named():
    (line,) = _warn(_refshot("S01", 5))
    assert line.startswith("warn  S01: 5 reference images are attached but the prompt does not write 'Image N' for any of them; write")
    assert '("Image 1 is Mira: her face and costume only")' in line and '"attach" order' in line
    assert "story-shorts shot" in line


def test_h4_one_reference_is_exempt_and_two_need_names():
    assert _warn(_refshot("S01", 1)) == []
    assert len(_warn(_refshot("S01", 2))) == 1


def test_h4_every_name_form_counts():
    for action in ("Image 1 is Mira. Image 2 is Tom.", "@Image1 is Mira, @Image2 is Tom.",
                   "image 1 is Mira; image 2 is Tom."):
        assert _warn(_refshot("S01", 2, action=action)) == [], action


def test_h4b_a_number_above_the_images_attached():
    (line,) = _warn(_refshot("S01", 5, action="Image 1, Image 2, Image 3, Image 4 and Image 5 are here, and Image 7 too."))
    assert line == "warn  S01: names Image 7 but only 5 are attached"


def test_h4c_fewer_names_than_images():
    (line,) = _warn(_refshot("S01", 5, action="Image 1 is Mira and Image 2 is Tom."))
    assert line == ("warn  S01: writes 'Image N' for 2 of 5 attached images (not for 3, 4, 5); "
                    "an image the prompt does not name is used loosely")


def test_a_shot_with_frames_gets_no_reference_advice():
    shot = _shot("S01", mode="F2V", frames=["a", "b"], attach=[f"characters/c{i}/s" for i in range(5)])
    assert _warn(shot) == []


def test_a_blender_shot_gets_no_happywan_line():
    assert _warn(_clay_shot("S04", dur="50s")) == []


def test_defaults_route_is_read():
    spec = _spec(_clay_shot("S04", dur="50s"))
    spec["defaults"]["route"] = "frames"
    assert happywan_checks.warnings(None, spec) == ["warn  S04: dur 50s is outside HappyWan's 2-45 s"]


# --- the hook in `story-shorts prompts` ---------------------------------------------------------

def _hw(root, model="alibaba/happywan"):
    (root / "story-shorts.toml").write_text(f'title = "T"\n[models]\nvideo = "{model}"\n', encoding="utf-8")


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


def test_deprecated_tag_warning_is_off_for_happywan_frames_shots_only(project, capsys):
    _refs(project)
    _hw(project)
    _shots(project, [_shot("S01", attach=["a", "b"], action="@Image1 is Mira, @Image2 is Tom."),
                     _clay_shot("S04", action="@Image1 walks.")])
    for n in "ab":
        (project / "02_references" / f"{n}.png").write_bytes(b"x")
    build_prompts(project)
    out = capsys.readouterr().out
    tags = [l for l in out.splitlines() if "deprecates" in l]
    assert len(tags) == 1 and tags[0].startswith("warn  S04:")
