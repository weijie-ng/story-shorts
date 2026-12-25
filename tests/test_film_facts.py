"""What the brief says (film_facts), and the route and reason a photoreal or real-people film needs."""
import pytest

from helpers import _clay_shot, _refs, _shot, _shots
from story_shorts import film_facts as ff
from story_shorts.characters import is_real_person
from story_shorts.cli import main
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts
from story_shorts.shot import run_shot


def brief(root, **lines):
    (root / "01_story").mkdir(exist_ok=True)
    text = "".join(f"- **{k.replace('_', ' ').capitalize()}:** {v}\n" for k, v in lines.items())
    (root / "01_story" / "brief.md").write_text("# Story Brief\n\n" + text, encoding="utf-8")


def character(root, folder, type_line):
    d = root / "02_references" / "characters" / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "character.md").write_text(f"# Character: {folder}\n\n{type_line}\n", encoding="utf-8")
    return d


def test_an_unfilled_template_needs_nothing(film):
    assert ff.film_kind(film) is None and ff.real_people(film) == set() and ff.narration_register(film) is None
    assert not ff.needs_route_reason(film)
    assert ff.route_problems(film, {"shots": [{"id": "S01"}]}) == [] and ff.route_refusal(film) is None


def test_the_templates_hold_the_lines(film):
    text = (film / "01_story" / "brief.md").read_text(encoding="utf-8")
    assert all(f"**{k}:**" in text for k in ("Film kind", "Real people", "Narration register"))
    template = film / "02_references" / "characters" / "_template"
    assert "- **Type:** animated character / real person / animal" in (template / "character.md").read_text("utf-8")
    assert not is_real_person(template)


@pytest.mark.parametrize("value, kind", [
    ("photoreal", "photoreal"), ("Photorealistic.", "photoreal"), ("photo-real", "photoreal"),
    ("mixed (some shots drawn)", "mixed"), ("animated", "animated"), ("animated / photoreal / mixed", None),
    ("(animated, photoreal or mixed)", None), ("something else", None)])
def test_film_kind(project, value, kind):
    brief(project, film_kind=value)
    assert ff.film_kind(project) == kind


@pytest.mark.parametrize("value, kind", [("`photoreal`", "photoreal"), ("**mixed**.", "mixed"), ("`animated`", "animated")])
def test_a_value_in_backticks_or_bold_is_read(project, value, kind):
    brief(project, film_kind=value)
    assert ff.film_kind(project) == kind


@pytest.mark.parametrize("value", ["`none`", "**None**", "`none`, all invented"])
def test_none_in_backticks_or_bold_is_nobody(project, value):
    brief(project, real_people=value)
    assert ff.real_people(project) == set()


@pytest.mark.parametrize("value", ["`real person`", "**Real person**"])
def test_a_real_person_type_in_backticks_or_bold(project, value):
    assert is_real_person(character(project, "a_one", f"- **Type:** {value}"))


def test_narration_register(project):
    brief(project, narration_register="plain and warm (mostly)")
    assert ff.narration_register(project) == "plain and warm"


def test_real_people_from_the_brief_and_the_character_files(project):
    brief(project, real_people="a_one, `b_two` and c_three")
    character(project, "d_four", "- **Type:** real person")
    character(project, "e_five", "- **Type:** animal")
    (character(project, "f_six", "") / "source").mkdir()
    (project / "02_references/characters/f_six/source/x.png").write_bytes(b"x")  # source/ alone is not enough
    assert ff.real_people(project) == {"a_one", "b_two", "c_three", "d_four"}
    assert ff.needs_route_reason(project)
    assert not is_real_person(project / "02_references" / "characters" / "nobody")


def test_none_means_no_real_people(project):
    brief(project, real_people="none", film_kind="animated")
    assert ff.real_people(project) == set() and not ff.needs_route_reason(project)


def test_route_problems_name_each_shot_and_key(project):
    brief(project, film_kind="photoreal")
    spec = {"defaults": {}, "shots": [{"id": "S01"}, {"id": "S02", "route": "driver"},
                                      {"id": "S03", "route": "frames", "route_reason": "why"},
                                      {"id": "S04", "edit": {"from": {"shot": "S01"}}}]}
    assert ff.route_problems(project, spec) == ['S01: no "route" and no "route_reason"', 'S02: no "route_reason"']
    spec["defaults"] = {"route": "frames", "route_reason": "why"}
    assert ff.route_problems(project, spec) == []


@pytest.mark.parametrize("lines, type_line, cause", [
    ({"film_kind": "mixed"}, "animal", "01_story/brief.md says the film is mixed"),
    ({"real_people": "a_one"}, "animal", "01_story/brief.md lists real people"),
    ({}, "real person", "02_references/characters/a_one/character.md says real person")])
def test_the_refusal_names_the_file_that_holds_the_cause(project, lines, type_line, cause):
    brief(project, **lines)
    character(project, "a_one", f"- **Type:** {type_line}")
    text = ff.route_refusal(project, {"shots": [{"id": "S01"}]})
    assert text.startswith(f"{cause}, so every shot")
    assert ("brief.md" in text) == ("brief.md" in cause)


def test_prompts_refuses_and_lists_the_shots(project):
    _refs(project)
    brief(project, film_kind="mixed")
    _shots(project, [_shot("S01", route_reason="why"), _shot("S02"), _clay_shot("S03")])
    with pytest.raises(ProjectError, match='S02: no "route_reason"; S03: no "route" and no "route_reason"'):
        build_prompts(project)
    assert not (project / "05_prompts" / "S01.md").exists()


def test_a_long_film_with_no_routes_is_refused_in_one_short_list(project):
    brief(project, film_kind="mixed", real_people="a_one")
    character(project, "a_one", "- **Type:** animal")
    ids = [f"S{n:02d}" for n in range(1, 15)]
    spec = {"shots": [{"id": s} if s == "S09" else {"id": s, "route": "frames"} for s in ids]}
    text = ff.route_refusal(project, spec)
    assert text.startswith("01_story/brief.md says the film is mixed and lists real people, so every shot")
    assert text.endswith('(why that route): S01-S08, S10-S14 (13 shots): no "route_reason"; '
                         'S09: no "route" and no "route_reason"')

def test_a_paid_shot_refuses_and_a_dry_run_warns(film, capsys):
    (film / "02_references" / "hero.png").write_bytes(b"x")
    _shots(film, [_shot("S01", attach=["hero"])], variables={"PLACE": "glade"})
    build_prompts(film)
    brief(film, film_kind="photoreal")
    with pytest.raises(ProjectError, match='S01: no "route_reason"'):
        run_shot(film, "S01", video=None)
    capsys.readouterr()
    assert run_shot(film, "S01", dry_run=True) == []
    out = capsys.readouterr().out
    assert 'warn  ' in out and 'S01: no "route_reason"' in out and "nothing sent" in out


def test_status_says_which_routes_are_missing(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert "Routes missing" not in capsys.readouterr().out
    brief(film, film_kind="photoreal")
    _shots(film, [_shot("S01")])
    assert main(["status"]) == 0
    assert "Routes missing:" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["none, all invented", "No.", "n/a", "nobody", "-", "None; every face is drawn"])
def test_other_ways_of_saying_none(project, value):
    brief(project, real_people=value)
    assert ff.real_people(project) == set()


def test_photo_real_written_apart(project):
    brief(project, film_kind="photo real")
    assert ff.film_kind(project) == "photoreal"


def test_the_music_mood_keeps_the_users_parentheses_and_drops_the_templates_hint(film):
    brief = film / "01_story" / "brief.md"
    template = brief.read_text(encoding="utf-8")
    assert ff.music_mood(film) == ""
    line = next(x for x in template.splitlines() if "Music / sound mood" in x)
    for written in (f"{line} slow piano (60 bpm), no drums.", "- **Music / sound mood:** slow piano (60 bpm), no drums."):
        brief.write_text(template.replace(line, written), encoding="utf-8")
        assert ff.music_mood(film) == "slow piano (60 bpm), no drums"
