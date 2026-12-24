"""What a shot or an image job names against what it is sent (attachments), and the refusal before any spend."""
import json
import re

import pytest
from cast import write_character
from conftest import spend_lines
from fakes import FakeImages, FakeVideo
from helpers import _refs, _shot, _shots
from PIL import Image

from story_shorts import attachments, take_gate
from story_shorts.jobs import run_jobs
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts
from story_shorts.shot import run_shot

COMPASS = "characters/mira/portrait"
HERO = "props/compass/hero"


def _png(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (90, 160), (80, 90, 100)).save(path)


def _prop(root, name="compass", locked="A brass compass with a cracked glass lid.", hero=True):
    folder = root / "02_references" / "props" / name
    folder.mkdir(parents=True, exist_ok=True)
    text = f"## Locked description\n> {locked}\n" if locked else ""
    (folder / "prop.md").write_text(f"# Prop: {name}\n\n{text}", encoding="utf-8")
    if hero:
        _png(folder / "hero.png")


def _film(root, shots, frames=()):
    write_character(root, "mira")
    _prop(root)
    _refs(root)
    _shots(root, shots)
    if frames:
        jobs = [{"id": out, "out": f"04_frames/{out}.png", "prompt": "A glade.", "refs": refs} for out, refs in frames]
        (root / "04_frames").mkdir(exist_ok=True)
        (root / "04_frames" / "frames.json").write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
        for out, _ in frames:
            _png(root / "04_frames" / f"{out}.png")
    build_prompts(root)


def _run(root, fake, **kw):
    return run_shot(root, "S01", video=fake, check=False, allow_unapproved=True, **kw)


def _act(**kw):
    return _shot("S01", **{"action": "mira lifts the compass.", **kw})


def test_prompts_prints_the_table_and_a_warning_per_missing_name(film, capsys):
    _film(film, [_act(attach=[COMPASS])])
    out = capsys.readouterr().out
    assert "refs  S01" in out
    assert any("character" in x and "mira" in x and COMPASS in x for x in out.splitlines())
    assert any("prop" in x and "compass" in x and "MISSING" in x for x in out.splitlines())
    assert "warn  S01: prop compass is named but none of its images is sent" in out
    assert "warn  S01: character mira" not in out


def test_a_paid_shot_that_leaves_out_a_locked_prop_is_refused_before_any_spend(film, capsys):
    _film(film, [_act(attach=[COMPASS])])
    capsys.readouterr()
    fake = FakeVideo()
    with pytest.raises(ProjectError, match=r'names compass.*Attach "props/compass/hero".*--allow-missing-refs'):
        _run(film, fake)
    assert fake.calls == [] and spend_lines(film) == []
    _run(film, fake, dry_run=True)
    out = capsys.readouterr().out
    assert "refs  S01" in out and "a real run would be refused: S01 names compass" in out
    assert fake.calls == []


@pytest.mark.ffmpeg
def test_the_override_and_an_attached_hero_both_pass(film, capsys):
    _film(film, [_act(attach=[COMPASS])])
    fake = FakeVideo()
    _run(film, fake, allow_missing_refs=True)
    assert "sent anyway (--allow-missing-refs)" in capsys.readouterr().out
    _film(film, [_act(attach=[COMPASS, HERO])])
    _run(film, fake)
    assert len(fake.calls) == 2 and "compass is named" not in capsys.readouterr().out


def test_no_refs_is_the_users_own_choice_and_only_warns(film, capsys):
    _film(film, [_act(attach=[HERO])])
    capsys.readouterr()
    take_gate.before_take(film, "S01", ["S01"], [], refs=False)  # what a --no-refs call sends: nothing
    out = capsys.readouterr().out
    assert "names compass" in out and "sent anyway (--no-refs)" in out


@pytest.mark.parametrize("kw", [{"locked": ""}, {"hero": False}], ids=["no locked description", "no hero yet"])
def test_a_prop_with_no_locked_description_or_no_hero_only_warns(film, capsys, kw):
    _film(film, [_act(attach=[COMPASS])])
    import shutil

    shutil.rmtree(film / "02_references" / "props")
    _prop(film, **kw)
    capsys.readouterr()
    _run(film, FakeVideo(), dry_run=True)
    out = capsys.readouterr().out
    assert "warn  S01: prop compass is named" in out and "would be refused" not in out


def test_a_prop_the_action_only_takes_away_is_not_asked_for(film, capsys):
    _film(film, [_act(action="The compass is gone.", attach=[])])
    assert "compass is named" not in capsys.readouterr().out


def test_a_start_frame_made_with_the_hero_carries_it(film, capsys):
    shot = _act(mode="F2V", frames=["S01_start"], attach=[COMPASS])
    _film(film, [shot], frames=[("S01_sketch", ["02_references/props/compass/hero.png"]),
                                ("S01_start", ["04_frames/S01_sketch.png"])])
    capsys.readouterr()
    _run(film, FakeVideo(), dry_run=True)
    out = capsys.readouterr().out
    assert "in the picture it is made from" in out and "would be refused" not in out


def test_a_call_that_can_send_only_frames_warns_and_is_not_refused(film, capsys):
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "alibaba/happywan"\n', encoding="utf-8")
    _film(film, [_act(mode="F2V", frames=["S01_start"], attach=[HERO])], frames=[("S01_start", [])])
    capsys.readouterr()
    _run(film, FakeVideo(), dry_run=True)
    out = capsys.readouterr().out
    assert "this call sends frames only" in out and "would be refused: S01 names" not in out


def _frames(root, job, **kw):
    write_character(root, "mira")
    _prop(root)
    (root / "04_frames").mkdir(exist_ok=True)
    spec = {"jobs": [{"id": "S01_start", "out": "04_frames/S01_start.png", **job}]}
    (root / "04_frames" / "frames.json").write_text(json.dumps(spec), encoding="utf-8")
    fake = FakeImages()
    results = run_jobs(root, root / "04_frames" / "frames.json", backend=fake, command="frames", character_refs=True,
                       **kw)
    return fake, results


def test_frames_reports_a_named_prop_without_its_hero_before_any_spend(film, capsys):
    job = {"prompt": "mira holds the compass.", "refs": ["02_references/characters/mira/portrait.png"]}
    fake, (result,) = _frames(film, job)
    assert result.status == "fail" and "names compass" in result.note and "--allow-missing-refs" in result.note
    assert fake.calls == [] and spend_lines(film) == []
    capsys.readouterr()
    _frames(film, job, dry_run=True)
    out = capsys.readouterr().out
    assert "refs  S01_start" in out and "MISSING" in out
    fake, (result,) = _frames(film, job, allow_missing_refs=True)
    assert result.status == "saved" and len(fake.calls) == 1
    assert "warn  S01_start: prop compass is named" in capsys.readouterr().out


def test_the_refusal_of_a_frame_job_names_the_path_its_refs_take(film):
    job = {"prompt": "mira holds the compass.", "refs": ["02_references/characters/mira/portrait.png"]}
    _, (result,) = _frames(film, job)
    assert "shots.json" not in result.note and "image cap" not in result.note
    named = re.search(r"Add \"([^\"]+)\" to the job's", result.note).group(1)
    _, (result,) = _frames(film, {**job, "refs": [*job["refs"], named]})
    assert result.status == "saved"


def test_frames_with_the_hero_attached_passes_and_an_edit_job_is_not_asked(film):
    both = ["02_references/characters/mira/portrait.png", "02_references/props/compass/hero.png"]
    _, (result,) = _frames(film, {"prompt": "mira holds the compass.", "refs": both})
    assert result.status == "saved"
    (film / "04_frames" / "S01_start.png").unlink()
    _png(film / "04_frames" / "base.png")
    job = {"prompt": "Change only the sky behind the compass.", "refs": ["04_frames/base.png"], "edit": True}
    assert attachments.refusal("x", attachments.table(film, {"id": "x", "out": "04_frames/x.png", **job})) is None


def test_the_frames_command_takes_the_override(film, monkeypatch):
    from story_shorts.cli import main

    write_character(film, "mira")
    _prop(film)
    (film / "04_frames").mkdir(exist_ok=True)
    spec = {"jobs": [{"id": "a", "out": "04_frames/a.png", "prompt": "The compass on a table."}]}
    (film / "04_frames" / "frames.json").write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["frames", "--dry-run", "--allow-missing-refs"]) == 0


@pytest.mark.parametrize("words, warned", [("An attic with two people at the window.", True),
                                           ("mira stands in the attic.", True),
                                           ("An empty attic, no people.", False),
                                           ("An attic with a dormer window.", False)])
def test_a_location_reference_made_with_people_in_it_is_warned_about(film, capsys, words, warned):
    ref = "locations/attic/wide"
    _png(film / "02_references" / f"{ref}.png")
    write_character(film, "mira")
    _refs(film)
    spec = {"variables": {"PLACE": "attic"}, "jobs": [
        {"id": "w", "out": f"02_references/{ref}.png", "prompt": words}]}
    (film / "02_references" / "refs.json").write_text(json.dumps(spec), encoding="utf-8")
    _shots(film, [_shot("S01", attach=[ref], scene="attic")])
    build_prompts(film)  # an Omni take refuses a set reference outright, so `prompts` is where this shot hears of it
    assert (f"the location reference {ref} was made with people in it" in capsys.readouterr().out) is warned


def test_a_dry_run_says_a_frame_built_on_a_refused_one_waits(film, capsys):
    write_character(film, "mira")
    _prop(film)
    (film / "04_frames").mkdir(exist_ok=True)
    jobs = [{"id": "a", "out": "04_frames/a.png", "prompt": "The compass on a table."},
            {"id": "b", "out": "04_frames/b.png", "prompt": "The same table, closer.", "refs": ["04_frames/a.png"]}]
    (film / "04_frames" / "frames.json").write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
    first, second = run_jobs(film, film / "04_frames" / "frames.json", command="frames", character_refs=True,
                             dry_run=True)
    assert (first.status, second.status) == ("fail", "wait")


LOCKED = "A small round brass pocket dial with a cracked glass lid."


@pytest.mark.parametrize("words, refused", [("mira lifts the {THING}", True), ("mira lifts the compass's lid.", True),
                                            ("mira lifts the two Pocket Compasses.", False),
                                            ("mira lifts the compasses.", False)],
                         ids=["variable", "possessive", "heading plural", "folder plural"])
def test_a_prop_named_by_variable_or_in_the_plural_is_asked_for(film, capsys, words, refused):
    """A prompt writes a prop as {VARIABLE} (the pasted description, no name) as often as by name."""
    write_character(film, "mira")
    _prop(film, locked=LOCKED)
    (film / "02_references" / "props" / "compass" / "prop.md").write_text(
        f"# Prop: Pocket compass (brass)\n\n## Locked description\n> {LOCKED}\n", encoding="utf-8")
    spec = {"variables": {"PLACE": "glade", "THING": "@02_references/props/compass/prop.md#Locked description"}}
    (film / "02_references" / "refs.json").write_text(json.dumps(spec), encoding="utf-8")
    _shots(film, [_shot("S01", action=words, attach=[COMPASS])])
    build_prompts(film)
    capsys.readouterr()
    if refused:
        with pytest.raises(ProjectError, match="names compass"):
            _run(film, FakeVideo())
    else:
        _run(film, FakeVideo(), dry_run=True)
        out = capsys.readouterr().out
        assert "warn  S01: prop compass is named" in out and "would be refused: S01 names" not in out
    assert spend_lines(film) == []


@pytest.mark.parametrize("name, words", [("watch", "mira watches the door."), ("cross", "mira crosses the room."),
                                         ("ring", "The telephone rings and mira turns.")])
def test_a_verb_that_reads_as_a_props_plural_does_not_refuse(film, capsys, name, words):
    write_character(film, "mira")
    _prop(film, name=name)
    _refs(film)
    _shots(film, [_act(action=words, attach=[COMPASS])])
    build_prompts(film)
    capsys.readouterr()
    _run(film, FakeVideo(), dry_run=True)
    out = capsys.readouterr().out
    assert f"warn  S01: prop {name} is named" in out and "would be refused: S01 names" not in out
    job = {"id": "x", "out": "04_frames/x.png", "prompt": words}
    assert attachments.job_refusal(film, job, words, [job]) is None


def test_a_group_is_refused_when_a_later_member_names_the_prop_as_written(film, capsys):
    """The first member only has the plural, which warns; the second names the prop."""
    write_character(film, "mira")
    _prop(film)
    _refs(film)
    _shots(film, [_shot("S01", action="mira counts compasses."), _shot("S02", action="mira lifts the compass.")])
    build_prompts(film)
    with pytest.raises(ProjectError, match="G01 names compass"):
        take_gate.before_take(film, "G01", ["S01", "S02"], [])


def test_a_word_that_holds_a_props_name_is_not_the_prop(film, capsys):
    _film(film, [_act(action="mira draws a compassionate face and encompasses the room.", attach=[COMPASS])])
    assert "prop compass" not in capsys.readouterr().out


def test_a_prop_taken_out_by_its_heading_name_is_not_asked_for(film, capsys):
    _film(film, [_act(attach=[COMPASS])])
    (film / "02_references" / "props" / "compass" / "prop.md").write_text(
        "# Prop: Brass dial\n\n## Locked description\n> A brass dial.\n", encoding="utf-8")
    capsys.readouterr()
    job = {"id": "x", "out": "04_frames/x.png", "prompt": "The table, the brass dial is gone."}
    assert attachments.table(film, job) == []


def test_a_location_is_found_in_a_job_by_its_heading_name_or_pasted_description(film):
    folder = film / "02_references" / "locations" / "room_1"
    folder.mkdir(parents=True)
    (folder / "location.md").write_text("# Location: Boat shed\n\n## Locked description\n> A tarred shed of "
                                        "weathered planks on stilts.\n", encoding="utf-8")
    for words in ("Inside the boat shed.", "A tarred shed of weathered planks on stilts."):
        job = {"id": "x", "out": "04_frames/x.png", "prompt": words}
        assert [(r.kind, r.name, r.state) for r in attachments.table(film, job)] == [("location", "room_1", "missing")]


@pytest.mark.parametrize("words, warned", [
    ("A quiet attic, no people. The window is at mira's chest height.", False),
    ("A shelf as high as mira's waist, by the window.", False),
    ("mira's chair, and a man beside it.", True)])
def test_a_size_given_against_someone_is_not_a_person_in_the_location(film, words, warned):
    ref = "locations/attic/wide"
    _png(film / "02_references" / f"{ref}.png")
    write_character(film, "mira")
    spec = {"jobs": [{"id": "w", "out": f"02_references/{ref}.png", "prompt": words}]}
    (film / "02_references" / "refs.json").write_text(json.dumps(spec), encoding="utf-8")
    assert bool(attachments.people_warnings(film, "S01", [ref])) is warned


def test_a_prompt_file_that_is_behind_shots_json_is_named_before_it_is_sent(film, capsys):
    """The checks read shots.json and the call sends the built file, so a fix without `prompts` is said."""
    _film(film, [_act(attach=[COMPASS, HERO])])
    capsys.readouterr()
    _run(film, FakeVideo(), dry_run=True)
    assert "is behind" not in capsys.readouterr().out
    _shots(film, [_act(attach=[COMPASS, HERO], action="mira sets the compass down.")])
    _run(film, FakeVideo(), dry_run=True)
    out = capsys.readouterr().out
    assert "warn  S01: 05_prompts/S01.md is behind 05_prompts/shots.json (action)" in out


@pytest.mark.parametrize("change, named", [({"dur": "8s"}, "dur"), ({"attach": [COMPASS, HERO]}, "attach")])
def test_a_prompt_file_older_than_its_shots_entry_says_to_run_prompts(film, capsys, change, named):
    _film(film, [_act(attach=[COMPASS])])
    capsys.readouterr()
    shot = _act(attach=[COMPASS])
    _shots(film, [{**shot, **change}])
    take_gate.before_take(film, "S01", ["S01"], [], refs=False, dry_run=True)
    assert f"S01: 05_prompts/S01.md is behind 05_prompts/shots.json ({named})" in capsys.readouterr().out


def test_the_refused_names_are_said_once_in_the_refusal(film, capsys):
    _film(film, [_act(attach=[COMPASS])])
    capsys.readouterr()
    _run(film, FakeVideo(), dry_run=True)
    out = capsys.readouterr().out
    assert "a real run would be refused: S01 names compass" in out and "warn  S01: prop compass is named" not in out

def test_a_broken_shots_json_still_checks_the_words_that_are_sent(film):
    _film(film, [_act(attach=[COMPASS])])
    (film / "05_prompts" / "shots.json").write_text("{", encoding="utf-8")
    with pytest.raises(ProjectError, match="names compass"):
        take_gate.before_take(film, "S01", ["S01"], [])


def test_a_prop_still_in_the_prompt_file_is_asked_for(film, capsys):
    """The prop was taken out of shots.json and `prompts` not run again, and the file is what is sent."""
    _film(film, [_act(attach=[COMPASS])])
    _shots(film, [_act(action="mira waits.", attach=[COMPASS])])
    capsys.readouterr()
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="S01 names compass"):
        _run(film, fake)
    assert fake.calls == [] and spend_lines(film) == []


@pytest.mark.parametrize("key, value", [("refs", None), ("refs", "04_frames/a.png"), ("compose", [{"image": "a.png"}]),
                                        ("crop", None), ("lineup", {})])
@pytest.mark.parametrize("dry_run", [True, False])
def test_a_frame_job_whose_images_are_not_paths_is_named(film, key, value, dry_run):
    path = film / "04_frames" / "frames.json"
    path.parent.mkdir(exist_ok=True)
    job = {"id": "S01_start", "out": "04_frames/S01_start.png", "prompt": "A glade.", key: value}
    path.write_text(json.dumps({"jobs": [job]}), encoding="utf-8")
    with pytest.raises(ProjectError, match=f'job S01_start: "{key}" must be like'):
        run_jobs(film, path, dry_run=dry_run, command="frames", backend=FakeImages())


def test_a_shot_that_starts_from_a_malformed_frame_job_is_told_which_job(film):
    _film(film, [_act(attach=[COMPASS], mode="F2V", frames=["S01_start"])], frames=[("S01_start", [])])
    path = film / "04_frames" / "frames.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["jobs"][0]["compose"] = [{"image": "a.png"}]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ProjectError, match='job S01_start: "compose" must be like'):
        _run(film, FakeVideo(), dry_run=True)
