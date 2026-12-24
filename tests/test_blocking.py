"""Negated lens wording, the missing eyeline, and the findings that block: negatives and an over-long Omni prompt."""
import pytest
from cast import write_character
from conftest import spend_lines
from fakes import FakeVideo
from helpers import _refs, _shot, _shots
from PIL import Image

from story_shorts import prompt_checks, prompts
from story_shorts.cli import main
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts
from story_shorts.shot import run_shot

MODELS = [None, "alibaba/happywan", "other/model-v1"]  # Omni, HappyWan and a model with no rule set


def _referenced(root, **fields):
    """One Omni shot with a reference to send, built in `root`."""
    (root / "02_references").mkdir(exist_ok=True)
    Image.new("RGB", (90, 160), (80, 90, 100)).save(root / "02_references" / "hero.png")
    _refs(root)
    _shots(root, [_shot("S01", attach=["hero"], **fields)])
    build_prompts(root)


def _film(project, shots, model=None):
    if model:
        (project / "story-shorts.toml").write_text(f'title = "T"\n[models]\nvideo = "{model}"\n', encoding="utf-8")
    _refs(project)
    _shots(project, shots)
    return project


def _lines(project, capsys, shots, model=None, text="lens"):
    _film(project, shots, model)
    build_prompts(project)
    return [x for x in capsys.readouterr().out.splitlines() if text in x]


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("words", ["does not look at the camera", "never looks into the lens",
                                   "walks past without glancing at the camera", "keeps her eyes off the lens",
                                   "looks away, not into the camera"])
def test_negated_lens_wording_warns_for_every_model(project, capsys, model, words):
    found = _lines(project, capsys, [_shot("S01", action=f"She {words}.")], model, "names the lens in a negative")
    assert found and found[0].startswith("warn  S01: action names the lens in a negative")


@pytest.mark.parametrize("words", ["looks at the door, side profile to the lens", "Eyes on the camera.",
                                   "The camera does not move.", 'She says "don\'t look at the camera".'])
def test_positive_wording_about_the_lens_is_quiet(project, capsys, words):
    assert _lines(project, capsys, [_shot("S01", action=words)], None, "names the lens in a negative") == []


def test_a_shot_with_characters_and_no_eyeline_warns(project, capsys):
    write_character(project, "mira")
    (line,) = _lines(project, capsys, [_shot("S01", action="mira walks.")], text='no "eyeline"')
    assert line.startswith('warn  S01: no "eyeline", and the shot has mira')
    for quiet in ({"eyeline": "Mira watches the door."}, {"to_camera": True}):
        assert _lines(project, capsys, [_shot("S01", action="mira walks.", **quiet)], text='no "eyeline"') == []
    assert _lines(project, capsys, [_shot("S01", action="A leaf falls.")], text='no "eyeline"') == []


def test_a_repeated_warning_is_said_once_with_its_shots_and_what_blocks_comes_last(project, capsys, monkeypatch):
    write_character(project, "mira")
    write_character(project, "tom")
    _film(project, [_shot("S01", action="mira walks."), _shot("S02", action="She never smiles."),
                    _shot("S03", action="tom walks.")])
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 1
    out = capsys.readouterr().out.splitlines()
    (line,) = [x for x in out if 'no "eyeline"' in x]
    assert line.startswith('warn  S01 (mira), S03 (tom): no "eyeline"')
    assert out[-3].startswith("built  05_prompts/S03.md") and out[-2].startswith("block S02: action has a negative")
    assert out[-1].startswith("1 blocking finding(s) above")


def test_prompts_writes_the_files_and_exits_1_on_a_negative(project, capsys, monkeypatch):
    _film(project, [_shot("S01", action="She never smiles.")])
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 1
    out = capsys.readouterr().out
    assert "block S01: action has a negative" in out and "--allow-prompt-warnings" in out
    assert (project / "05_prompts" / "S01.md").is_file()
    assert main(["prompts", "--allow-prompt-warnings"]) == 0
    assert "block S01: " in capsys.readouterr().out


def test_prompts_only_ignores_a_blocking_shot_that_was_not_built(project, capsys, monkeypatch):
    _film(project, [_shot("S01"), _shot("S02", action="She never smiles.")])
    monkeypatch.chdir(project)
    assert main(["prompts", "--only", "S01"]) == 0


def test_advice_does_not_block(project, monkeypatch):
    _film(project, [_shot("S01", action="She does not look at the camera.", sound="")], "alibaba/happywan")
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 0


@pytest.mark.parametrize("fields", [{"action": "She never smiles."}, {"action": " ".join(["walk"] * 1100)}],
                         ids=["negative", "too long"])
def test_a_paid_shot_refuses_a_blocking_prompt_and_spends_nothing(film, capsys, fields):
    from story_shorts import spend

    _referenced(film, **fields)
    capsys.readouterr()
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="blocking finding.*\n.*block S01: (.*\n)*.*--allow-prompt-warnings"):
        run_shot(film, "S01", video=fake, check=False, allow_unapproved=True)
    assert fake.calls == [] and spend_lines(film) == [] and spend.total(film) == 0
    run_shot(film, "S01", video=fake, check=False, dry_run=True, allow_unapproved=True)
    assert "a real run would be refused: the prompt has blocking finding(s)" in capsys.readouterr().out
    assert fake.calls == []


@pytest.mark.ffmpeg
def test_the_override_sends_the_prompt_as_it_is(film, capsys):
    _referenced(film, action="She never smiles.")
    fake = FakeVideo()
    run_shot(film, "S01", video=fake, check=False, allow_unapproved=True, allow_prompt_warnings=True)
    assert len(fake.calls) == 1 and "never smiles" in fake.calls[0]["prompt"]
    assert "sent anyway (--allow-prompt-warnings)" in capsys.readouterr().out


def test_blocking_names_only_the_shots_asked_for(project):
    _film(project, [_shot("S01", action="She never smiles."), _shot("S02")])
    spec = prompts._load(project, project / prompts.SHOTS_FILE)
    assert prompt_checks.blocking(project, spec, ["S02"]) == []
    assert [x.split(":")[0] for x in prompt_checks.blocking(project, spec, ["S01", "S02"])] == ["block S01"]


@pytest.mark.parametrize("words", ["No camera shake while she turns toward the camera.",
                                   "The camera does not move as he looks into the lens.",
                                   "Not a sound when she faces the camera."])
def test_a_negative_about_something_else_is_not_a_lens_negative(project, capsys, words):
    assert _lines(project, capsys, [_shot("S01", action=words)], None, "names the lens in a negative") == []


def test_a_group_prompt_over_the_limit_or_a_negative_in_its_own_text_blocks(project):
    _film(project, [_shot("S01"), _shot("S02")], None)
    (project / "05_prompts" / "shots.json").write_text(
        (project / "05_prompts" / "shots.json").read_text(encoding="utf-8")[:-1]
        + ', "groups": {"G01": {"setup": "The door never opens."}}}', encoding="utf-8")
    spec = prompts._load(project, project / prompts.SHOTS_FILE)
    found = prompt_checks.blocking(project, spec, [], {"G01": "walk " * 1100})
    assert [x.split(";")[0] for x in found] == [
        'block G01: setup has a negative in the group\'s own text: "never opens"',
        "block G01: the group prompt is 1,100 words"]


@pytest.mark.parametrize("built, fixed", [("She never smiles.", "Her mouth stays still."),
                                          ("She waits. She never smiles.", "She waits.")],
                         ids=["reworded", "sentence taken out"])
def test_a_paid_shot_refuses_a_prompt_file_that_still_holds_a_negative(film, capsys, built, fixed):
    """shots.json was fixed and `prompts` not run again, and the file is what is sent."""
    _referenced(film, action=built)
    _shots(film, [_shot("S01", attach=["hero"], action=fixed)])
    capsys.readouterr()
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="blocking finding.*\n.*block S01: action has a negative"):
        run_shot(film, "S01", video=fake, check=False, allow_unapproved=True)
    out = capsys.readouterr().out
    assert "05_prompts/S01.md is behind 05_prompts/shots.json (action)" in out
    assert fake.calls == [] and spend_lines(film) == []
    run_shot(film, "S01", video=fake, check=False, dry_run=True, allow_unapproved=True)
    assert "a real run would be refused: the prompt has blocking finding(s)" in capsys.readouterr().out


def test_a_prompt_file_behind_in_harmless_words_only_warns(film, capsys):
    """A negative that shots.json has too (here the style's, which `prompts` leaves alone) is not the file's fault."""
    def build(action):
        _shots(film, [_shot("S01", attach=["hero"], style="{STYLE}", action=action)],
               variables={"STYLE": "Soft clay. No text."})

    _referenced(film)
    build("She waits.")
    build_prompts(film)
    build("She sits down.")
    capsys.readouterr()
    run_shot(film, "S01", video=FakeVideo(), check=False, dry_run=True, allow_unapproved=True)
    out = capsys.readouterr().out
    assert "is behind" in out and "blocking finding" not in out
