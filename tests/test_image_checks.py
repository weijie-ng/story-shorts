"""The wording checks for image prompts (story_shorts.image_checks), their runner and where `refs`, `frames` and
`prompts` print them."""
import json
from pathlib import Path

import pytest
from PIL import Image

from fakes import FakeImages
from helpers import _refs, _shot, _shots
from story_shorts import jobs as jobs_mod
from story_shorts import prompt_checks
from story_shorts.cli import main
from story_shorts.jobs import final_prompt, load_spec, run_jobs

IMAGE_CHECKS = sorted(c.id for c in prompt_checks.DECLARED.values() if c.kind == "image")


def _job(**fields):
    return {"id": "J", "out": "04_frames/J.png", "prompt": "A quiet room.", **fields}


def _write(root, jobs, rel="04_frames/frames.json", **extra):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"jobs": jobs, **extra}), encoding="utf-8")
    return path


def _lines(root, jobs, model="gemini-3-pro-image-preview", force=False, **extra):
    spec = load_spec(root, _write(root, jobs, **extra))
    return prompt_checks.image_warnings(root, spec, spec["jobs"], model, force)


def _ids(lines):
    return [line.split(":", 1)[0].split()[-1] for line in lines]


def test_there_are_image_checks():
    assert {"I1", "I2", "I3", "I4", "I5"} <= set(IMAGE_CHECKS)


@pytest.mark.parametrize("model", ["gemini-3-pro-image-preview", "google/gemini-3-pro-image"])
@pytest.mark.parametrize("check_id", IMAGE_CHECKS)
def test_every_image_check_fires_on_its_sample_for_each_family(project, model, check_id):
    check = prompt_checks.DECLARED[check_id]
    found = []
    orig = prompt_checks._declared
    prompt_checks._declared = lambda ms: (found.extend(m.check for m in ms), orig(ms))[1]
    try:
        if check.fixture:  # a check on a keyed shot needs its colour script, location and shot
            from helpers_look import image_film
            spec = image_film(project, [_shot("S01", mood="warm-attic", lighting="{DUSK} From 3.0 s, {NIGHT}",
                                              scene="attic", frames=["S01_start", "S01_end"])], [check.trip])
            out = prompt_checks.image_warnings(project, spec, spec["jobs"], model, command="frames")
        else:
            out = _lines(project, [check.trip], model)
    finally:
        prompt_checks._declared = orig
    assert check_id in found and out


def test_image_family_is_the_backend_of_the_models_record():
    from story_shorts import model_table

    assert prompt_checks.image_family("gemini-nano-banana-3") == model_table.IMAGE_MODELS["gemini-nano-banana-3"].backend
    assert prompt_checks.image_family("vendor/name") == "openrouter-images"  # a name with no record: the legacy fallback
    assert prompt_checks.image_family("gemini-3-pro-image-preview") == "gemini-images"
    assert set(prompt_checks.IMAGE_RULE_SETS) >= {r.backend for r in model_table.IMAGE_MODELS.values()}


def test_a_record_with_another_backend_is_read_by_that_backends_rules(monkeypatch):
    import dataclasses

    from story_shorts import model_table

    rec = dataclasses.replace(model_table.IMAGE_MODELS["gemini-nano-banana-3"], backend="openrouter-images")
    monkeypatch.setitem(model_table.IMAGE_MODELS, "acme-image", rec)  # no "/" in the name: only the record says where it runs
    assert prompt_checks.image_family("acme-image") == "openrouter-images"


def test_capitals_are_named_but_a_variable_or_quoted_text_is_not(project):
    assert _ids(_lines(project, [_job(prompt="A sheet with FRONT VIEW and SIDE VIEW labels.")])) == ["J"]
    assert _lines(project, [_job(prompt='A sign that reads "OPEN NOW" over a door, {PLAIN_SHEET}.')],
                  variables={"PLAIN_SHEET": "flat light"}) == []
    assert _lines(project, [_job(prompt="A prop, one HAT on a table.")]) == []


def test_a_job_that_reads_as_an_edit_but_is_not_run_as_one(project):
    prompt = "Keep its exact framing; change only the lamp. Keep everything else the same."
    out = _lines(project, [_job(refs=["a.png"], prompt=prompt)])
    assert len(out) == 1 and "does not run it as one" in out[0]
    assert _lines(project, [_job(refs=["a.png"], prompt="Edit of the first attached image: " + prompt)]) == []
    assert _lines(project, [_job(refs=["a.png"], prompt=prompt, edit=True)]) == []
    assert _lines(project, [_job(refs=["a.png"], prompt=prompt, edit=False)]) == []  # said on purpose


def test_an_edit_that_never_says_what_stays(project):
    out = _lines(project, [_job(refs=["a.png"], prompt="Edit of the first attached image: make it brighter.")])
    assert len(out) == 1 and "never says what stays" in out[0]
    assert _lines(project, [_job(refs=["a.png"], prompt="Edit of the first attached image: change only the lamp.")]) == []


@pytest.mark.parametrize("ask", ["a transparent background", "layered SVG output", "mask editing of the sky",
                                 "Use Google Search for the look", "upscale to 8K"])
def test_a_feature_the_plugin_does_not_send_is_named(project, ask):
    out = _lines(project, [_job(prompt=f"A lamp with {ask}.")])
    assert len(out) == 1 and "does not send" in out[0]


def test_the_size_hint_is_only_for_an_upscaling_ask(project):
    up = _lines(project, [_job(prompt="A lamp, upscale to 8K.")], model="gemini-nano-banana-3")
    assert "size field" in up[0]
    for ask in ("a transparent background", "Use Google Search for the look"):
        out = _lines(project, [_job(prompt=f"A lamp with {ask}.")], model="gemini-nano-banana-3")
        assert len(out) == 1 and "does not send" in out[0] and "size" not in out[0]


def test_a_character_or_prop_image_needs_a_light_grey_background(project):
    sheet = _job(out="02_references/props/hat/hero.png", prompt="A hat on a table.")
    assert len(_lines(project, [sheet])) == 1
    assert _lines(project, [{**sheet, "prompt": "A hat on a plain light-grey background."}]) == []
    assert _lines(project, [{**sheet, "prompt": "Edit of the first attached image: change only the brim.",
                             "refs": ["a.png"]}]) == _lines(project, [_job(refs=["a.png"], prompt="Edit of the first attached image: change only the brim.")])
    assert _lines(project, [_job(out="02_references/locations/attic/view.png")]) == []


def test_local_jobs_jobs_without_a_prompt_and_existing_images_are_not_read(project):
    bad = "FRONT VIEW and SIDE VIEW, a transparent background"
    Image.new("RGB", (4, 4)).save(project / "have.png")
    jobs = [{"id": "L", "out": "l.png", "compose": ["x.png"], "prompt": bad}, {"id": "N", "out": "n.png"},
            _job(id="E", out="have.png", prompt=bad), _job(id="R", prompt=bad)]
    assert set(_ids(_lines(project, jobs))) == {"R"}
    assert set(_ids(_lines(project, jobs, force=True))) == {"E", "R"}


def test_the_prompt_read_is_the_one_sent_with_its_style(project):
    jobs = [_job(prompt="A room.")]
    _write(project, jobs, style_suffix="Felt and wool, FRONT VIEW.")
    sent = []

    class Spy(FakeImages):
        def generate(self, model, refs, prompt, aspect, size):
            sent.append(prompt)
            return super().generate(model, refs, prompt, aspect, size)

    path = project / "04_frames/frames.json"
    run_jobs(project, path, backend=Spy(), command="frames")
    spec = load_spec(project, path)
    assert sent == [final_prompt(spec["jobs"][0], spec["variables"], spec["style_suffix"])[0]]
    assert len(prompt_checks.image_warnings(project, spec, spec["jobs"], "m", True)) == 1  # the style's capitals are read


def test_a_dry_run_prints_the_lines_and_exits_zero(project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    _write(project, [_job(prompt="A sheet with FRONT VIEW labels.")])
    assert main(["frames", "--dry-run"]) == 0
    assert "warn  J: the prompt writes \"FRONT VIEW\"" in capsys.readouterr().out


def test_refs_reads_its_own_jobs_and_only_limits_the_reading(project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    _write(project, [_job(id="A", prompt="FRONT VIEW labels"), _job(id="B", out="04_frames/B.png", prompt="SIDE VIEW labels")],
           rel="02_references/refs.json")
    assert main(["refs", "--dry-run", "--only", "B"]) == 0
    out = capsys.readouterr().out
    assert "warn  B:" in out and "warn  A:" not in out


def test_a_real_run_prints_the_lines_before_the_call(project, capsys):
    order = []

    class Spy(FakeImages):
        def generate(self, *a, **k):
            order.append(capsys.readouterr().out)
            return super().generate(*a, **k)

    _write(project, [_job(prompt="A sheet with FRONT VIEW labels.")])
    run_jobs(project, project / "04_frames/frames.json", backend=Spy(), command="frames")
    assert "warn  J:" in order[0]


def test_prompts_prints_frame_job_advice_and_nothing_without_a_readable_file(project, capsys):
    _refs(project)
    _shots(project, [_shot("S01")])
    from story_shorts.prompts import build_prompts

    build_prompts(project)
    assert "warn  J:" not in capsys.readouterr().out  # no frames.json
    (project / "04_frames").mkdir()
    (project / "04_frames" / "frames.json").write_text("{ not json", encoding="utf-8")
    build_prompts(project)
    assert "warn  J:" not in capsys.readouterr().out
    (project / "04_frames" / "frames.json").write_bytes(b'{"jobs": [], "note": "caf\xe9"}')
    build_prompts(project)  # not UTF-8: advice never stops the command
    assert "warn  J:" not in capsys.readouterr().out
    _write(project, [_job(prompt="A sheet with FRONT VIEW labels.")])
    build_prompts(project)
    assert "warn  J: the prompt writes" in capsys.readouterr().out


def test_a_keyed_shots_frame_jobs_are_read_by_frames_and_prompts_and_never_by_refs(project, capsys, monkeypatch):
    from helpers_look import image_film

    monkeypatch.chdir(project)
    shot = _shot("S01", mood="warm-attic", lighting="{DUSK} From 3.0 s, {NIGHT}", scene="attic",
                 frames=["S01_start", "S01_end"])
    image_film(project, [shot], [_job(id="S01_start", out="04_frames/S01_start.png")])
    assert main(["frames", "--dry-run"]) == 0  # advice only: the exit code stays 0
    assert "warn  S01_start: S01 has mood" in capsys.readouterr().out
    from story_shorts.prompts import build_prompts

    build_prompts(project)
    assert "warn  S01_start: S01 has mood" in capsys.readouterr().out
    (project / "02_references/refs.json").write_text((project / "04_frames/frames.json").read_text(), encoding="utf-8")
    assert main(["refs", "--dry-run"]) == 0
    assert "S01 has mood" not in capsys.readouterr().out


@pytest.mark.parametrize("ground", ["on the plain grey background with no ground shadow", "On a pale grey background",
                                    "against a neutral gray backdrop", "a background of plain grey",
                                    "on a plain light gray background"])
def test_any_plain_grey_ground_the_prompt_words_counts(project, ground):
    sheet = _job(out="02_references/characters/mira/fullbody.png", prompt=f"One figure, front on, {ground}.")
    assert _lines(project, [sheet]) == []


def test_a_grey_subject_is_not_a_grey_ground(project):
    sheet = _job(out="02_references/props/cat/hero.png", prompt="A grey cat on a table.")
    assert len(_lines(project, [sheet])) == 1
