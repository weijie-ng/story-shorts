"""The "driver" route: its prompt file, its model, and every command that branches on a shot's route."""
import dataclasses
import json

import pytest

from helpers import _clay_shot, _refs, _shot, _shots
from story_shorts import check_clip, check_frame, doctor, model_table, spend, video_models as vm
from story_shorts.project import ProjectError, load_config
from story_shorts.prompts import DRIVER_EDIT, DRIVER_REFS, build_prompts
from story_shorts.shot import retake_estimate, run_shot
from story_shorts.shotfile import parse_shot
from story_shorts.timing import run_timing


def driver_shot(sid="S01", **kw):
    return _clay_shot(sid, route="driver", **kw)


def build(film, *shots):
    _shots(film, list(shots), variables={"PLACE": "glade", "WHO": "the cup"})
    build_prompts(film)


def test_the_prompt_file_of_a_driver_shot(film, capsys):
    build(film, driver_shot(eyeline="Hero looks at {WHO}.", attach=["hero"], to_camera=True))
    text = (film / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert text.startswith("# S01 · 5s · Driver→Video\n\n**Driver:** `03_blender/shots/S01/driver/S01_driver.mp4`\n"
                           "**Attach:** `02_references/hero.png`\n")
    assert "**Clay:**" not in text and "**Frames:**" not in text
    assert f"```\n{DRIVER_EDIT}{DRIVER_REFS}\nSHOT & CAMERA: Slow push in.\n" in text  # no portrait sentence
    assert "ON-SCREEN TEXT: none\nEYELINES: Hero looks at the cup.\n```" in text
    assert "missing 03_blender/shots/S01/driver/S01_driver.mp4" in capsys.readouterr().out
    shot = parse_shot(film, "S01")
    assert (shot.route, shot.mode, shot.frames, shot.attach) == ("driver", "r2v", [], ["02_references/hero.png"])


def test_eyelines_go_on_every_route_and_a_shot_without_one_has_no_line(project):
    _refs(project)
    _shots(project, [_shot("S01", eyeline="Hero looks left."), _shot("S02")])
    build_prompts(project)
    assert "EYELINES: Hero looks left." in (project / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert "EYELINES" not in (project / "05_prompts" / "S02.md").read_text(encoding="utf-8")


def test_a_driver_shot_without_references_does_not_speak_of_them(film):
    build(film, driver_shot())
    assert DRIVER_EDIT + "\nSHOT" in (film / "05_prompts" / "S01.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("extra", [{"frames": ["a"]}, {"chain": True}, {"group": "G01"}])
def test_a_driver_shot_takes_no_frames_chain_or_group(project, extra):
    _refs(project)
    _shots(project, [_shot("S01"), driver_shot("S02", **extra)])
    with pytest.raises(ProjectError, match="S02 is a driver shot"):
        build_prompts(project)


def test_the_driver_model(film):
    cfg = load_config(film)
    assert vm.driver_model(cfg) == "alibaba/happywan" and vm.driver_record(cfg) is vm.video_model("alibaba/happywan")
    assert vm.video_model_for(cfg, "driver") is vm.driver_record(cfg)
    assert vm.driver_model(dataclasses.replace(cfg, models={"video": cfg.models["video"]})) == "alibaba/happywan"
    prime = dataclasses.replace(cfg, models={**cfg.models, "driver": "alibaba/happywan-prime"})
    assert vm.driver_record(prime) is vm.video_model("alibaba/happywan-prime")
    with pytest.raises(ProjectError, match=r"cannot edit a driver video; use one of 'alibaba/happywan'"):
        vm.driver_model(dataclasses.replace(cfg, models={**cfg.models, "driver": "gemini-omni-1.2-flash"}))
    # the role is the one gate, so every record that has it can be sent a driver take: the video goes by URL
    assert all(r.edit_needs_url for r in model_table.VIDEO_MODELS.values() if "driver" in r.roles)
    with pytest.raises(ProjectError, match=r"\[models\] driver = 'acme/x'"):
        vm.driver_model(dataclasses.replace(cfg, models={**cfg.models, "driver": "acme/x"}))
    with pytest.raises(ProjectError, match=r'\[models\] driver is "alibaba/happywan"') as refused:
        vm.video_model_for(dataclasses.replace(cfg, backend="gflow"), "driver")
    assert "Omni model" not in str(refused.value)  # no Omni model can drive: only the backend can change


def test_a_model_without_the_role_cannot_drive(film, monkeypatch):
    rec = dataclasses.replace(model_table.OMNI, roles=frozenset({"frames"}))
    monkeypatch.setattr(model_table, "VIDEO_MODELS", {**model_table.VIDEO_MODELS, "acme/x": rec})
    cfg = load_config(film)
    with pytest.raises(ProjectError, match="cannot edit a driver video; use one of .*'alibaba/happywan'"):
        vm.driver_model(dataclasses.replace(cfg, models={**cfg.models, "driver": "acme/x"}))


def test_the_driver_role_and_prices_leave_clay_restyles_on_omni(film):
    cfg = load_config(film)
    hw = dataclasses.replace(cfg, models={**cfg.models, "video": "alibaba/happywan"})
    assert not vm.restyles("alibaba/happywan") and vm.restyle_record(hw) is model_table.OMNI
    record = vm.driver_record(cfg)
    assert spend.estimate_edit(cfg, 10, "480p", record) == pytest.approx(1.0)
    assert spend.estimate_edit(cfg, 10, "720p", record) == pytest.approx(2.0)


def test_an_unknown_driver_name_is_noted(film):
    models = {**load_config(film).models, "driver": "acme/x"}
    assert any("[models] driver = 'acme/x'" in n for n in model_table.unrecorded_notes(models))


def test_the_paid_step_without_an_approved_driver_sends_nothing(film, capsys):
    build(film, driver_shot())
    refusal = "no driver render yet: render it with `story-shorts driver S01`"
    with pytest.raises(ProjectError, match=refusal):
        run_shot(film, "S01")
    capsys.readouterr()
    assert run_shot(film, "S01", dry_run=True) == []  # a dry run says what a real run refuses, and the price
    out = capsys.readouterr().out
    assert refusal in out and "price: 5 source s" in out
    assert not (film / ".story-shorts" / "spend.jsonl").exists()


def test_an_edit_only_shot_has_nothing_to_generate(film):
    build(film, _shot("S01"), {"id": "S02", "edit": {"from": {"shot": "S01", "start_s": 0, "end_s": 2}}})
    with pytest.raises(ProjectError, match="S02 is an edit-only shot"):
        run_shot(film, "S02")


def test_a_retake_is_priced_on_the_driver_model(film):
    build(film, driver_shot())
    cfg, shot = load_config(film), parse_shot(film, "S01")
    got = retake_estimate(film, cfg, shot, "480p", check=False)
    assert got.lines == [("S01 480p driver take 5s x1", pytest.approx(0.5))]
    d = film / "03_blender" / "shots" / "S01" / "driver"
    d.mkdir(parents=True)
    (d / "driver.json").write_text(json.dumps({"duration_s": 6.5}), encoding="utf-8")
    got = retake_estimate(film, cfg, shot, "720p", count=2, check=False)
    assert got.seconds == 6.5 and got.total == pytest.approx(2.6)
    assert check_clip.planned_length(film, shot, None) == (6.5, False)


def test_a_driver_take_plans_no_frame_holds(film):
    build(film, driver_shot())
    assert check_clip.planned_holds(parse_shot(film, "S01")) == (False, False)
    assert check_clip.planned_length(film, parse_shot(film, "S01"), None) == (5, False)


def test_frame_checks_match_no_stills_to_a_driver_shot(film):
    _shots(film, [driver_shot(frames=["a", "b"])])
    assert check_frame.frame_slot(film, "a") is None


def test_timing_limits_follow_the_route(film, capsys):
    narration = {"lines": [{"id": "N01", "shot": "S01", "offset_s": 0, "text": "x"},
                           {"id": "N02", "shot": "S02", "offset_s": 0, "text": "x"}]}
    from story_shorts.narrate import line_hash

    (film / "01_story" / "narration.json").write_text(json.dumps(narration), encoding="utf-8")
    (film / "07_edit" / "vo").mkdir(parents=True, exist_ok=True)
    (film / "07_edit" / "vo" / "takes.json").write_text(
        json.dumps({x["id"]: {"text_sha1": line_hash(x), "dur_s": 60} for x in narration["lines"]}), encoding="utf-8")
    _shots(film, [driver_shot(), {"id": "S02", "edit": {"from": {"shot": "S01"}}}])
    run_timing(film)
    out = capsys.readouterr().out
    assert "S01: needs 61 s, more than 45 s" in out and "S02: needs" not in out


def test_doctor_asks_for_the_driver_key_only_with_a_driver_shot(film):
    names = lambda: [c.name for c in doctor.run_checks(film)]
    assert "OPENROUTER_API_KEY" not in names()
    _shots(film, [driver_shot()])
    assert "OPENROUTER_API_KEY" in names()
    assert doctor.film_routes(film) == [r for r, p in doctor.PROBES.items() if p.always]


def test_doctor_probes_no_route_for_an_edit_only_shot(film):
    _shots(film, [_shot("S01"), {"id": "S02", "edit": {"from": {"shot": "S01"}}}])
    assert "restyle" not in doctor.film_routes(film)


def test_a_group_says_it_cannot_hold_a_driver_shot():
    from story_shorts import grouping

    spec = {"defaults": {}, "shots": [{"id": "S01", "route": "driver", "group": "G01", "dur": "5s"},
                                      {"id": "S02", "route": "frames", "group": "G01", "dur": "5s"}]}
    with pytest.raises(ProjectError, match="S01 is a driver shot"):
        grouping.check_structure(spec, vm.video_model("alibaba/happywan"))


def test_eyelines_are_part_of_a_group_prompt_and_of_the_prompt_checks(project, capsys):
    from story_shorts import grouping

    _refs(project)
    look = "Hero does not look at the camera."
    spec = {"defaults": {"style": "STY", "voice": "No dialogue.", "text": "none"}, "variables": {"PLACE": "glade"},
            "shots": [_shot("S01", group="G01", eyeline="Hero looks left."), _shot("S02", group="G01")]}
    prompt = grouping.build_prompt(project, spec, "G01")
    assert "EYELINES: Hero looks left." in prompt and prompt.count("EYELINES") == 1
    _shots(project, [_shot("S01", eyeline=look), _shot("S02", eyeline=" ".join(["left"] * 1100))])
    build_prompts(project)
    out = capsys.readouterr().out
    assert "S01: eyeline has a negative" in out and "S02: the prompt is 1,1" in out


def test_a_driver_shot_is_held_to_the_driver_models_lengths(film, capsys):
    build(film, driver_shot(dur="20s"))  # longer than Omni makes, within what HappyWan edits
    assert "outside" not in capsys.readouterr().out
    build(film, driver_shot(dur="50s"))
    assert "dur 50s is outside HappyWan's 2-45 s" in capsys.readouterr().out


def test_a_mistyped_driver_model_is_refused_not_read_as_omni(film):
    cfg = load_config(film)
    with pytest.raises(ProjectError, match=r"\[models\] driver = 'happywan' cannot edit"):
        vm.driver_model(dataclasses.replace(cfg, models={**cfg.models, "driver": "happywan"}))
