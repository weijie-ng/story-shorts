import json
import re
import time
from pathlib import Path

import pytest
from PIL import Image

from conftest import spend_lines
from fakes import FakeImages
from story_shorts import spend
from story_shorts.backends import image_backend_for
from story_shorts.backends.openrouter import OpenRouterImages
from story_shorts.cli import main
from story_shorts.jobs import load_spec, run_jobs
from story_shorts.project import DEFAULT_PRICES, ProjectError


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)


def write_jobs(root, jobs, rel="02_references/refs.json", **extra):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"jobs": jobs, **extra}), encoding="utf-8")
    return path


def make_png(root, rel, size=(40, 80), color=(10, 20, 30)):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def img_job(jid, **extra):
    return {"id": jid, "out": f"out/{jid}.png", "prompt": f"draw job-{jid}", **extra}


def test_compose_builds_locally(project):
    make_png(project, "a.png")
    make_png(project, "b.png")
    jobs = write_jobs(project, [{"id": "sheet", "out": "sheet.png", "compose": ["a.png", "b.png"]}])
    r = run_jobs(project, jobs)
    assert [x.status for x in r] == ["built"]
    assert (project / "sheet.png").exists()
    assert spend_lines(project) == []


def test_image_job_saves_and_records_spend(project):
    jobs = write_jobs(project, [img_job("a")])
    r = run_jobs(project, jobs, backend=FakeImages())
    assert [x.status for x in r] == ["saved"]
    assert (project / "out/a.png").exists()
    assert spend.total(project) == pytest.approx(0.13)
    assert spend_lines(project)[0]["command"] == "refs"


def test_existing_output_skipped(project):
    jobs = write_jobs(project, [img_job("a")])
    run_jobs(project, jobs, backend=FakeImages())
    fake = FakeImages()
    assert [x.status for x in run_jobs(project, jobs, backend=fake)] == ["skip"]
    assert fake.calls == []
    assert [x.status for x in run_jobs(project, jobs, backend=fake, force=True)] == ["saved"]


def test_missing_ref_fails_and_continues(project):
    jobs = write_jobs(project, [img_job("a", refs=["nope/ref.png"]), img_job("b")])
    r = run_jobs(project, jobs, backend=FakeImages())
    assert [x.status for x in r] == ["fail", "saved"]
    assert "nope/ref.png" in r[0].note


def test_partial_failure_resumes(project, capsys):
    jobs = write_jobs(project, [img_job("a"), img_job("b"), img_job("c")])
    r = run_jobs(project, jobs, backend=FakeImages(fail_on={"job-b"}))
    assert [x.status for x in r] == ["saved", "fail", "saved"]
    assert len(spend_lines(project)) == 2
    assert "FAIL   b" in capsys.readouterr().out
    assert [x.status for x in run_jobs(project, jobs, backend=FakeImages())] == ["skip", "saved", "skip"]


def test_retries_three_times(project):
    jobs = write_jobs(project, [img_job("a")])
    fake = FakeImages(fail_on={"job-a"})
    run_jobs(project, jobs, backend=fake)
    assert len(fake.calls) == 3


def test_refs_cli_exit_code_on_failure(project, monkeypatch):
    write_jobs(project, [img_job("a", refs=["missing.png"]), img_job("b")])
    monkeypatch.chdir(project)
    monkeypatch.setattr("story_shorts.jobs.image_backend_for", lambda model, root: FakeImages())
    assert main(["refs"]) == 1
    assert (project / "out/b.png").exists()
    write_jobs(project, [img_job("b")])
    assert main(["refs"]) == 0


def test_frames_cli_runs_frames_json(project, monkeypatch):
    write_jobs(project, [img_job("f")], rel="04_frames/frames.json")
    monkeypatch.chdir(project)
    monkeypatch.setattr("story_shorts.jobs.image_backend_for", lambda model, root: FakeImages())
    assert main(["frames"]) == 0
    assert spend_lines(project)[0]["command"] == "frames"


def test_dry_run_spends_nothing(project, capsys, monkeypatch):
    (project / ".env").write_text("", encoding="utf-8")  # no key: a dry run must not need one
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    make_png(project, "a.png")
    jobs = write_jobs(project, [
        img_job("a"),
        img_job("b", refs=["out/a.png"]),  # produced by an earlier planned job
        {"id": "sheet", "out": "sheet.png", "compose": ["a.png"]},
    ])
    r = run_jobs(project, jobs, dry_run=True)
    assert [x.status for x in r] == ["planned"] * 3
    assert not (project / "out").exists() and not (project / "sheet.png").exists()
    assert spend_lines(project) == []
    out = capsys.readouterr().out
    assert "Estimate" in out and f"US${2 * DEFAULT_PRICES['image']:.2f}" in out


def test_variables_from(project):
    (project / "02_references/characters").mkdir(parents=True)
    (project / "02_references/characters/c.md").write_text(
        "## Locked description\n> a girl with a yellow raincoat\n", encoding="utf-8")
    write_jobs(project, [img_job("r")], variables={"HERO": "@02_references/characters/c.md#Locked description"},
               style_suffix="Flat colours.")
    panels = write_jobs(project, [{"id": "p", "out": "p.png", "prompt": "Panel: {HERO} waves."}],
                        rel="01_story/panels.json", variables_from="02_references/refs.json",
                        style_suffix="Own style.")
    fake = FakeImages()
    run_jobs(project, panels, backend=fake)
    assert fake.calls[0][2] == "Panel: a girl with a yellow raincoat waves. Own style."
    assert load_spec(project, panels)["variables"]["HERO"] == "a girl with a yellow raincoat"


def test_variables_from_inherits_style_and_file_variables_win(project):
    write_jobs(project, [], variables={"X": "base", "Y": "base"}, style_suffix="Base style.")
    panels = write_jobs(project, [{"id": "p", "out": "p.png", "prompt": "{X} {Y}"}],
                        rel="p.json", variables_from="02_references/refs.json", variables={"X": "own"})
    fake = FakeImages()
    run_jobs(project, panels, backend=fake)
    assert fake.calls[0][2] == "own base Base style."


def test_style_suffix_appended(project):
    jobs = write_jobs(project, [img_job("a"), img_job("b", use_style=False)], style_suffix="Soft light.")
    fake = FakeImages()
    run_jobs(project, jobs, backend=fake)
    assert fake.calls[0][2] == "draw job-a Soft light."
    assert fake.calls[1][2] == "draw job-b"


def test_model_precedence(project):
    jobs = write_jobs(project, [img_job("a"), img_job("b", model="job-model")], model="file-model")
    fake = FakeImages()
    run_jobs(project, jobs, backend=fake)
    assert [c[0] for c in fake.calls] == ["file-model", "job-model"]
    fake = FakeImages()
    run_jobs(project, jobs, backend=fake, force=True, model="cli-model")
    assert [c[0] for c in fake.calls] == ["cli-model", "job-model"]


def test_only_filters_by_id(project):
    jobs = write_jobs(project, [img_job("S01"), img_job("S02")])
    assert [x.out for x in run_jobs(project, jobs, backend=FakeImages(), only="S02")] == ["out/S02.png"]


def test_openrouter_for_vendor_model(project, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    assert isinstance(image_backend_for("openai/gpt-5.4-image-2", project), OpenRouterImages)


def test_backend_is_lazy(project, monkeypatch):
    (project / ".env").write_text("", encoding="utf-8")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    make_png(project, "a.png")
    jobs = write_jobs(project, [{"id": "sheet", "out": "sheet.png", "compose": ["a.png"]}])
    assert [x.status for x in run_jobs(project, jobs)] == ["built"]


def test_floorplan_job(project):
    plan = {"room": {"width": 300, "depth": 200},
            "items": [{"kind": "rect", "label": "Bed", "x": 10, "y": 10, "w": 90, "d": 50}]}
    (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    jobs = write_jobs(project, [{"id": "plan", "out": "set/plan.png", "floorplan": "plan.json"}])
    r = run_jobs(project, jobs)
    assert [x.status for x in r] == ["built"], r[0].note
    assert "<svg" in (project / "set/plan.svg").read_text(encoding="utf-8")
    assert (project / "set/plan.png").exists()


def test_crop_and_lineup(project):
    im = Image.new("RGB", (200, 300), (230, 230, 230))
    im.paste((200, 30, 30), (60, 80, 140, 260))
    im.save(project / "obj.png")
    jobs = write_jobs(project, [
        {"id": "crop", "out": "crop.png", "crop": {"image": "obj.png", "box": [0, 0, 100, 100]}},
        {"id": "line", "out": "line.png", "lineup": {"items": [{"image": "obj.png", "height_cm": 30}]}},
    ])
    r = run_jobs(project, jobs)
    assert [x.status for x in r] == ["built", "built"], [x.note for x in r]
    assert Image.open(project / "crop.png").size == (100, 100)


def test_local_jobs_turn_a_photo_as_its_exif_rotation_says(project):
    photo = Image.new("RGB", (80, 40), (0, 0, 255))
    photo.paste((255, 0, 0), (0, 0, 40, 40))  # red on the left as stored, on top once turned
    exif = Image.Exif()
    exif[0x0112] = 6  # show it turned a quarter clockwise
    photo.save(project / "phone.jpg", exif=exif)
    jobs = write_jobs(project, [
        {"id": "crop", "out": "crop.png", "crop": {"image": "phone.jpg", "box": [0, 0, 40, 40]}},
        {"id": "sheet", "out": "sheet.png", "compose": ["phone.jpg"], "height": 80}])
    r = run_jobs(project, jobs)
    assert [x.status for x in r] == ["built", "built"], [x.note for x in r]
    top = Image.open(project / "crop.png").getpixel((20, 20))
    assert top[0] > 200 and top[2] < 60
    assert Image.open(project / "sheet.png").size == (40, 80)


def test_missing_key_stops_before_any_work(project, monkeypatch):
    from story_shorts.project import DEFAULT_PRICES, ProjectError

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    make_png(project, "a.png")
    jobs = write_jobs(project, [
        {"id": "sheet", "out": "sheet.png", "compose": ["a.png"]},
        img_job("g"),
        img_job("o", model="openai/some-image"),
    ])
    with pytest.raises(ProjectError, match="OPENROUTER_API_KEY"):
        run_jobs(project, jobs)
    assert not (project / "sheet.png").exists() and not (project / "out").exists()
    assert spend_lines(project) == []


def test_dry_run_prints_estimate_with_no_image_jobs(project, capsys):
    make_png(project, "a.png")
    jobs = write_jobs(project, [{"id": "sheet", "out": "sheet.png", "compose": ["a.png"]}])
    run_jobs(project, jobs, dry_run=True)
    out = capsys.readouterr().out
    assert "Estimate (not a quote):" in out and "Total US$0.00" in out


def test_missing_prompt_fails_job(project):
    jobs = write_jobs(project, [{"id": "a", "out": "out/a.png"}, img_job("b")])
    r = run_jobs(project, jobs, backend=FakeImages())
    assert [x.status for x in r] == ["fail", "saved"]
    assert r[0].note == "no prompt"


def test_a_job_with_more_references_than_the_model_takes_is_refused_before_the_call(project):
    for i in range(15):
        make_png(project, f"r{i}.png")
    refs = [f"r{i}.png" for i in range(15)]
    jobs = write_jobs(project, [img_job("a", refs=refs), img_job("b", refs=refs[:14])])
    fake = FakeImages()
    r = run_jobs(project, jobs, backend=fake)
    assert [x.status for x in r] == ["fail", "saved"]
    assert "15 references" in r[0].note and "14" in r[0].note and len(fake.calls) == 1


@pytest.mark.parametrize("jobs, field", [
    ([{"id": "a", "prompt": "x"}], '"out"'),
    ([{"out": "a.png", "prompt": "x"}], '"id"'),
    ([{"id": 7, "out": "a.png"}], '"id"'),
    (["not a job"], "object"),
    ({"a": {"id": "a", "out": "a.png"}}, "list"),
])
def test_malformed_jobs_are_project_errors(project, monkeypatch, jobs, field):
    path = write_jobs(project, jobs)
    with pytest.raises(ProjectError, match=f"refs.json.*{field}"):
        load_spec(project, path)
    monkeypatch.chdir(project)
    assert main(["refs"]) == 2


def test_bad_variables_from_json_names_the_file(project):
    (project / "base.json").write_text("{not json", encoding="utf-8")
    path = write_jobs(project, [img_job("a")], variables_from="base.json")
    with pytest.raises(ProjectError, match="base.json is not valid JSON"):
        load_spec(project, path)
    (project / "base.json").write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ProjectError, match="base.json"):
        load_spec(project, path)


def test_jobs_file_that_is_not_an_object(project):
    (project / "list.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ProjectError, match="list.json"):
        load_spec(project, project / "list.json")


class _AspectRecorder:
    def __init__(self):
        self.aspects = []

    def generate(self, model, refs, prompt, aspect, size):
        import io

        self.aspects.append(aspect)
        buf = io.BytesIO()
        Image.new("RGB", (90, 160)).save(buf, "PNG")
        return buf.getvalue(), 0.13


@pytest.mark.parametrize("rel", ["02_references/refs.json", "04_frames/frames.json"])
def test_job_without_aspect_follows_the_films_aspect(project, rel):
    cfg = project / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8") + 'aspect = "16:9"\n', encoding="utf-8")
    jobs = write_jobs(project, [img_job("a"), img_job("b", aspect="1:1")], rel=rel)
    rec = _AspectRecorder()
    run_jobs(project, jobs, backend=rec)
    assert rec.aspects == ["16:9", "1:1"]


# M4: an image that was billed but could not be saved is still logged; no sleep after the last attempt

class _BadImage:
    def generate(self, model, refs, prompt, aspect, size):
        return b"not an image", 0.13


def test_billed_image_that_cannot_be_saved_is_logged(project, capsys):
    jobs = write_jobs(project, [img_job("a")])
    (r,) = run_jobs(project, jobs, backend=_BadImage())
    assert r.status == "fail" and not (project / "out/a.png").exists()
    (line,) = spend_lines(project)
    assert line["item"] == "a" and line["usd"] == pytest.approx(0.13) and "not saved" in line["detail"]


def test_no_sleep_after_the_last_attempt(project, monkeypatch):
    slept = []
    monkeypatch.setattr(time, "sleep", slept.append)
    jobs = write_jobs(project, [img_job("a")])
    run_jobs(project, jobs, backend=FakeImages(fail_on={"job-a"}))
    assert slept == [5, 10]


def make_character(root, folder="pip_robot", name="Pip"):
    d = root / "02_references" / "characters" / folder
    make_png(root, f"02_references/characters/{folder}/character-sheet.png")
    make_png(root, f"02_references/characters/{folder}/pose-sheet.png")
    (d / "character.md").write_text(f"# Character: {name}\n", encoding="utf-8")
    return d


def frame_job(jid, prompt, **extra):
    return {"id": jid, "out": f"04_frames/{jid}.png", "prompt": prompt, **extra}


def run_frames(project, jobs, **kw):
    path = write_jobs(project, jobs, rel="04_frames/frames.json")
    return run_jobs(project, path, backend=kw.pop("backend", FakeImages()), character_refs=True, **kw)


def test_frame_job_naming_a_character_without_its_refs_is_refused(project, capsys):
    make_character(project)
    fake = FakeImages()
    r = run_frames(project, [frame_job("a", "Pip stands on a hill.")], backend=fake)
    assert [x.status for x in r] == ["fail"] and fake.calls == []
    assert spend_lines(project) == [] and not (project / "04_frames/a.png").exists()
    out = capsys.readouterr().out
    assert "pip_robot" in out and "no_character_refs" in out


def test_frame_job_with_a_reference_of_the_character_runs(project):
    make_character(project)
    fake = FakeImages()
    r = run_frames(project, [frame_job("a", "Pip stands on a hill.",
                                       refs=["02_references/characters/pip_robot/pose-sheet.png"])], backend=fake)
    assert [x.status for x in r] == ["saved"] and len(fake.calls[0].refs) == 1


def test_frame_job_can_opt_out_explicitly(project):
    make_character(project)
    r = run_frames(project, [frame_job("a", "Pip is a tiny silhouette.", no_character_refs=True)])
    assert [x.status for x in r] == ["saved"]


def test_frame_job_not_naming_a_character_is_not_checked(project):
    make_character(project)
    assert [x.status for x in run_frames(project, [frame_job("a", "An empty hill at dawn.")])] == ["saved"]


def test_dry_run_reports_the_refused_job_and_the_others_continue(project):
    make_character(project)
    r = run_frames(project, [frame_job("a", "Pip waves."), frame_job("b", "An empty hill.")], dry_run=True)
    assert [x.status for x in r] == ["fail", "planned"]


def test_character_check_reaches_refs_but_the_command_only_checks_frames(project):
    make_character(project)
    path = write_jobs(project, [img_job("a", prompt="Pip waves job-a")])
    assert [x.status for x in run_jobs(project, path, backend=FakeImages())] == ["saved"]  # refs: not checked


def test_a_job_that_makes_the_characters_own_reference_is_not_checked(project):
    make_character(project)
    job = {"id": "p", "out": "02_references/characters/pip_robot/portrait.png", "prompt": "Portrait of Pip."}
    assert [x.status for x in run_frames(project, [job])] == ["saved"]


def test_frames_command_refuses_through_the_cli(project, monkeypatch):
    make_character(project)
    write_jobs(project, [frame_job("a", "Pip waves.")], rel="04_frames/frames.json")
    monkeypatch.chdir(project)
    monkeypatch.setattr("story_shorts.jobs.image_backend_for", lambda model, root: FakeImages())
    assert main(["frames"]) == 1



# --- edit jobs: an edit of an attached image (issue #8, items 1 to 3) ---

EDIT = "Edit of the first attached image: change only the light. Keep everything else the same."


def make_frame(project, rel="04_frames/base.png", color=(200, 120, 60)):
    make_png(project, rel, size=(90, 160), color=color)
    return rel


def test_edit_job_naming_a_character_is_not_refused(project):
    make_character(project)
    base = make_frame(project, color=(10, 10, 10))
    fake = FakeImages()
    r = run_frames(project, [frame_job("a", f"{EDIT} Pip stays where he is.", refs=[base])], backend=fake)
    assert [x.status for x in r] == ["saved"] and len(fake.calls) == 1


def test_edit_true_marks_a_job_whatever_its_prompt_says(project):
    make_character(project)
    base = make_frame(project, color=(10, 10, 10))
    job = frame_job("a", "Pip with the lamp lit.", refs=[base], edit=True)
    assert [x.status for x in run_frames(project, [job])] == ["saved"]


def test_edit_false_is_never_an_edit(project, capsys):
    make_character(project)
    base = make_frame(project)
    job = frame_job("a", f"{EDIT} Pip waves.", refs=[base], edit=False)
    assert [x.status for x in run_frames(project, [job])] == ["fail"]
    assert "pip_robot" in capsys.readouterr().out


def test_an_edit_prompt_without_refs_is_not_an_edit(project):
    make_character(project)
    r = run_frames(project, [frame_job("a", f"{EDIT} Pip waves.")])
    assert [x.status for x in r] == ["fail"]


def test_refusal_asks_for_the_reference_first(project, capsys):
    make_character(project)
    run_frames(project, [frame_job("a", "Pip waves.")])
    out = capsys.readouterr().out
    assert "pip_robot" in out and "no_character_refs" in out and '"edit": true' in out
    assert out.index("character sheet") < out.index("no_character_refs")


@pytest.mark.parametrize("prompt", [
    "An empty hill. Remove Pip from the scene.",
    "A hill, without Pip.",
    "Pip is hidden behind the tree.",
    "A hill and a post, Pip is gone.",
    "A hill with no Pip in frame.",
])
def test_a_character_only_removed_or_hidden_is_not_checked(project, prompt):
    make_character(project)
    assert [x.status for x in run_frames(project, [frame_job("a", prompt)])] == ["saved"]


@pytest.mark.parametrize("prompt", [
    "Pip waves. Remove the hat.",
    "Remove the hat from Pip.",
    "Pip stands without a hat.",
    "Remove Pip's hat.",
    "Pip is hidden behind the tree, then Pip steps out.",
    "Remove Pip's hat without Pip noticing.",
    "Pip walks with no Pip shadow.",
    "Pip walks, with no Pip shadow.",
])
def test_a_character_still_shown_is_still_checked(project, prompt):
    make_character(project)
    assert [x.status for x in run_frames(project, [frame_job("a", prompt)])] == ["fail"]


def test_a_character_named_in_two_clauses_is_skipped_only_when_both_remove_it(project):
    make_character(project)
    r = run_frames(project, [frame_job("a", "Remove Pip. Pip is gone.")])
    assert [x.status for x in r] == ["saved"]


def test_unchanged_edit_fails_unsaved_and_is_billed(project, capsys):
    base = make_frame(project)
    job = frame_job("a", EDIT, refs=[base])
    (r,) = run_frames(project, [job], backend=FakeImages(echo_first=True))
    assert r.status == "fail" and r.usd == pytest.approx(0.13)
    assert not (project / "04_frames/a.png").exists()
    (line,) = spend_lines(project)
    assert line["usd"] == pytest.approx(0.13) and "unchanged" in line["detail"] and "billed" in line["detail"]
    out = capsys.readouterr().out
    assert "unchanged" in out and "allow_unchanged" in out and "difference" in out


def test_unchanged_edit_can_be_allowed(project):
    base = make_frame(project)
    job = frame_job("a", EDIT, refs=[base], allow_unchanged=True)
    (r,) = run_frames(project, [job], backend=FakeImages(echo_first=True))
    assert r.status == "saved" and (project / "04_frames/a.png").exists()


def test_a_real_edit_is_saved(project):
    base = make_frame(project, color=(10, 10, 10))  # the fake paints (200, 120, 60), far from near-black
    (r,) = run_frames(project, [frame_job("a", EDIT, refs=[base])])
    assert r.status == "saved"


class _SmallEdit:
    """Returns the first input with one small block repainted."""

    def generate(self, model, refs, prompt, aspect, size):
        import io

        img = Image.open(refs[0]).convert("RGB")
        img.paste((255, 255, 255), (0, 0, 14, 14))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue(), 0.13


def test_a_small_area_edit_is_not_mistaken_for_no_change(project):
    base = make_frame(project)
    (r,) = run_frames(project, [frame_job("a", EDIT, refs=[base])], backend=_SmallEdit())
    assert r.status == "saved"


def test_a_job_that_is_not_an_edit_is_not_compared(project):
    base = make_frame(project)
    job = frame_job("a", "A new picture in the same colours.", refs=[base], edit=False)
    (r,) = run_frames(project, [job], backend=FakeImages(echo_first=True))
    assert r.status == "saved"


def _styled(project, job):
    fake = FakeImages()
    path = write_jobs(project, [job], rel="04_frames/frames.json", style_suffix="STYLE-WORDS")
    run_jobs(project, path, backend=fake, character_refs=True)
    return fake.calls[0].prompt


def test_edit_job_gets_no_style_paragraph_by_default(project):
    base = make_frame(project, color=(10, 10, 10))
    assert "STYLE-WORDS" not in _styled(project, frame_job("a", EDIT, refs=[base]))


def test_use_style_true_wins_on_an_edit_job(project):
    base = make_frame(project, color=(10, 10, 10))
    assert _styled(project, frame_job("a", EDIT, refs=[base], use_style=True)).endswith("STYLE-WORDS")


def test_job_that_is_not_an_edit_keeps_the_style_paragraph(project):
    assert _styled(project, frame_job("a", "A hill at dawn.")).endswith("STYLE-WORDS")


# --- --only: exact ids, a comma list, an error for a typo (issue #8, item 4) ---

def _only_jobs(project, ids=("S01_end", "S01_end_low", "S02_end", "portrait")):
    return write_jobs(project, [img_job(i) for i in ids])


def test_only_exact_id_does_not_run_the_longer_ids(project):
    r = run_jobs(project, _only_jobs(project), backend=FakeImages(), only="S01_end")
    assert [x.id for x in r] == ["S01_end"]


def test_only_comma_list_runs_each_entry(project):
    r = run_jobs(project, _only_jobs(project), backend=FakeImages(), only="S02_end, S01_end")
    assert [x.id for x in r] == ["S01_end", "S02_end"]  # file order


def test_only_falls_back_to_contains_when_no_id_is_exact(project):
    jobs = _only_jobs(project)
    assert [x.id for x in run_jobs(project, jobs, backend=FakeImages(), only="S01", dry_run=True)] == \
        ["S01_end", "S01_end_low"]
    assert [x.id for x in run_jobs(project, jobs, backend=FakeImages(), only="portr", dry_run=True)] == ["portrait"]


def test_only_resolves_each_entry_on_its_own(project):
    r = run_jobs(project, _only_jobs(project), backend=FakeImages(), only="S01_end,S02", dry_run=True)
    assert [x.id for x in r] == ["S01_end", "S02_end"]


def test_only_entry_that_matches_nothing_is_an_error_before_any_estimate(project, capsys):
    fake = FakeImages()
    with pytest.raises(ProjectError) as e:
        run_jobs(project, _only_jobs(project), backend=fake, only="S01_end,S09", dry_run=True)
    assert "S09" in str(e.value) and "S01_end_low" in str(e.value)  # names the entry and lists the known ids
    assert "Total" not in capsys.readouterr().out and fake.calls == []


def test_only_with_no_id_in_it_is_an_error(project):
    with pytest.raises(ProjectError, match="--only"):
        run_jobs(project, _only_jobs(project), backend=FakeImages(), only=" , ")


def test_only_typo_exits_2_through_the_cli(project, monkeypatch, capsys):
    write_jobs(project, [img_job("a")])
    monkeypatch.chdir(project)
    assert main(["refs", "--only", "zzz", "--dry-run"]) == 2
    assert "zzz" in capsys.readouterr().err


def test_only_help_text_says_exact_and_comma(capsys):
    main(["refs", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "comma" in out and "exact" in out


# --- a dry run does not promise what the real run will not deliver (issue #8, item 5) ---

LATE = "needs out/a.png, which job a makes later in this file: move b after a"


def test_dry_run_fails_a_job_whose_producer_is_listed_after_it(project, capsys):
    jobs = write_jobs(project, [img_job("b", refs=["out/a.png"]), img_job("a")])
    r = run_jobs(project, jobs, dry_run=True)
    assert [x.status for x in r] == ["fail", "planned"]
    assert r[0].note == LATE
    out = capsys.readouterr().out
    assert f"FAIL   b: {LATE}" in out and "plan   out/b.png" not in out
    assert "  a: US$" in out and "  b: US$" not in out  # only a is estimated


def test_real_run_fails_that_job_with_the_same_message(project):
    jobs = write_jobs(project, [img_job("b", refs=["out/a.png"]), img_job("a")])
    r = run_jobs(project, jobs, backend=FakeImages())
    assert [x.status for x in r] == ["fail", "saved"]
    assert r[0].note == LATE


def test_a_producer_listed_earlier_still_counts_as_planned(project):
    jobs = write_jobs(project, [img_job("a"), img_job("b", refs=["out/a.png"])])
    assert [x.status for x in run_jobs(project, jobs, dry_run=True)] == ["planned", "planned"]


def test_dry_run_dependant_of_a_refused_producer_waits(project, capsys):
    make_character(project)
    r = run_frames(project, [frame_job("a", "Pip waves."),
                             frame_job("b", "An empty hill.", refs=["04_frames/a.png"])], dry_run=True)
    assert [x.status for x in r] == ["fail", "wait"]
    out = capsys.readouterr().out
    assert "fails" in out and "plan   04_frames/b.png" not in out


def test_dry_run_dependant_of_a_producer_with_no_prompt_waits(project):
    jobs = write_jobs(project, [{"id": "a", "out": "out/a.png"}, img_job("b", refs=["out/a.png"])])
    assert [x.status for x in run_jobs(project, jobs, dry_run=True)] == ["fail", "wait"]


def test_dry_run_waiting_follows_a_chain_of_producers(project):
    make_character(project)
    r = run_frames(project, [frame_job("a", "Pip waves."),
                             frame_job("b", "A hill.", refs=["04_frames/a.png"]),
                             frame_job("c", "A hill.", refs=["04_frames/b.png"])], dry_run=True)
    assert [x.status for x in r] == ["fail", "wait", "wait"]


def test_dry_run_a_dependant_of_a_late_job_waits(project):
    jobs = write_jobs(project, [img_job("c", refs=["out/b.png"]), img_job("b", refs=["out/a.png"]), img_job("a")])
    assert [x.status for x in run_jobs(project, jobs, dry_run=True)] == ["fail", "fail", "planned"]


def test_dry_run_missing_input_nobody_makes_is_still_missing(project):
    jobs = write_jobs(project, [img_job("b", refs=["nowhere.png"])])
    r = run_jobs(project, jobs, dry_run=True)
    assert [x.status for x in r] == ["fail"] and "missing nowhere.png" in r[0].note


def test_dry_run_producer_with_missing_input_makes_its_dependant_wait(project):
    jobs = write_jobs(project, [img_job("a", refs=["nowhere.png"]), img_job("b", refs=["out/a.png"])])
    assert [x.status for x in run_jobs(project, jobs, dry_run=True)] == ["fail", "wait"]


# --- --force moves the image it replaces to _old/ (#4) ---

def _old_files(project, folder="out"):
    old = project / folder / "_old"
    return sorted(p.name for p in old.iterdir()) if old.is_dir() else []


def test_force_moves_the_old_image_to_old_before_saving(project):
    jobs = write_jobs(project, [img_job("a")])
    run_jobs(project, jobs, backend=FakeImages())
    make_png(project, "out/a.png", color=(1, 2, 3))  # the live file is now one the user has
    kept = (project / "out/a.png").read_bytes()
    (r,) = run_jobs(project, jobs, backend=FakeImages(), force=True)
    assert r.status == "saved"
    (name,) = _old_files(project)
    assert re.fullmatch(r"a-\d{8}-\d{6}\.png", name)
    assert (project / "out/_old" / name).read_bytes() == kept
    assert (project / "out/a.png").read_bytes() != kept


def test_a_first_run_and_a_skip_archive_nothing(project):
    jobs = write_jobs(project, [img_job("a")])
    run_jobs(project, jobs, backend=FakeImages())
    run_jobs(project, jobs, backend=FakeImages())  # skipped: exists
    assert _old_files(project) == []


def test_repeated_forces_in_one_second_never_collide(project, monkeypatch):
    monkeypatch.setattr(time, "strftime", lambda fmt, *a: "20260101-120000")
    jobs = write_jobs(project, [img_job("a")])
    run_jobs(project, jobs, backend=FakeImages())
    for _ in range(3):
        run_jobs(project, jobs, backend=FakeImages(), force=True)
    assert _old_files(project) == ["a-20260101-120000-2.png", "a-20260101-120000-3.png", "a-20260101-120000.png"]


def test_a_failed_call_replaces_and_archives_nothing(project):
    jobs = write_jobs(project, [img_job("a")])
    run_jobs(project, jobs, backend=FakeImages())
    before = (project / "out/a.png").read_bytes()
    (r,) = run_jobs(project, jobs, backend=FakeImages(fail_on=["job-a"]), force=True)
    assert r.status == "fail"
    assert (project / "out/a.png").read_bytes() == before and _old_files(project) == []


def test_a_job_that_reads_its_own_output_still_has_it_when_it_is_sent(project):
    jobs = write_jobs(project, [img_job("a", refs=["out/a.png"])])
    make_png(project, "out/a.png")
    fake = FakeImages()
    run_jobs(project, jobs, backend=fake, force=True)
    assert [Path(p).name for p in fake.calls[0].refs] == ["a.png"]
    assert len(_old_files(project)) == 1


def test_a_failed_save_puts_the_old_image_back(project, monkeypatch):
    jobs = write_jobs(project, [img_job("a")])
    run_jobs(project, jobs, backend=FakeImages())
    before = (project / "out/a.png").read_bytes()

    def broken(img, out):
        raise OSError("disk full")

    monkeypatch.setattr("story_shorts.lineup.save_atomic", broken)
    (r,) = run_jobs(project, jobs, backend=FakeImages(), force=True)
    assert r.status == "fail"
    assert (project / "out/a.png").read_bytes() == before and _old_files(project) == []


def test_a_save_that_returns_an_error_puts_the_old_image_back(project, monkeypatch):
    jobs = write_jobs(project, [img_job("a")])
    run_jobs(project, jobs, backend=FakeImages())
    before = (project / "out/a.png").read_bytes()
    monkeypatch.setattr("story_shorts.lineup.save_atomic", lambda img, out: "could not write a.png")
    (r,) = run_jobs(project, jobs, backend=FakeImages(), force=True)
    assert r.status == "fail" and "could not write" in r.note
    assert (project / "out/a.png").read_bytes() == before and _old_files(project) == []


def test_an_unchanged_edit_archives_nothing(project):
    base = make_frame(project)
    job = frame_job("a", EDIT, refs=[base])
    make_png(project, "04_frames/a.png")
    (r,) = run_frames(project, [job], backend=FakeImages(echo_first=True), force=True)
    assert r.status == "fail"
    assert (project / "04_frames/a.png").exists()
    assert _old_files(project, "04_frames") == ["a.unchanged.png"]  # the paid result, not the old output


def test_a_second_unchanged_result_keeps_the_first(project):
    base = make_frame(project)
    job = frame_job("a", EDIT, refs=[base])
    make_png(project, "04_frames/a.png")
    for _ in range(2):
        (r,) = run_frames(project, [job], backend=FakeImages(echo_first=True), force=True)
        assert r.status == "fail"
    files = _old_files(project, "04_frames")
    assert "a.unchanged.png" in files and len(files) == 2 and any(f.startswith("a.unchanged-") for f in files)


def test_local_jobs_are_rebuilt_in_place_and_never_archived(project):
    make_png(project, "a.png")
    jobs = write_jobs(project, [{"id": "sheet", "out": "sheet.png", "compose": ["a.png"]}])
    run_jobs(project, jobs)
    run_jobs(project, jobs, force=True)
    run_jobs(project, jobs)
    assert not (project / "_old").exists()


def test_old_is_not_a_characters_image_or_a_character(project):
    from story_shorts.characters import character_dirs, images_in

    folder = project / "02_references/characters/pip"
    make_png(project, "02_references/characters/pip/portrait.png")
    make_png(project, "02_references/characters/pip/_old/portrait-20260101-120000.png")
    make_png(project, "02_references/characters/_old/x.png")
    assert [p.name for p in images_in(folder)] == ["portrait.png"]
    assert [p.name for p in character_dirs(project)] == ["pip"]


# --- round 2: the switch is never silent, and an unchanged result is kept aside ---

NOTE = "note: a: the character reference check is switched off for this job (no_character_refs)"


def test_no_character_refs_prints_a_note_in_a_real_run(project, capsys):
    make_character(project)
    run_frames(project, [frame_job("a", "Pip is a tiny silhouette.", no_character_refs=True)])
    assert NOTE in capsys.readouterr().out


def test_no_character_refs_prints_a_note_in_a_dry_run(project, capsys):
    make_character(project)
    run_frames(project, [frame_job("a", "Pip is a tiny silhouette.", no_character_refs=True)], dry_run=True)
    assert NOTE in capsys.readouterr().out


def test_no_note_without_the_switch_or_on_a_command_that_does_not_check(project, capsys):
    make_character(project)
    run_frames(project, [frame_job("a", "Pip is a tiny silhouette.", refs=["02_references/characters/pip_robot/pose-sheet.png"])])
    jobs = write_jobs(project, [img_job("b", no_character_refs=True)])
    run_jobs(project, jobs, backend=FakeImages())  # refs command: no check, so nothing was switched off
    assert "no_character_refs" not in capsys.readouterr().out


def test_unchanged_edit_is_kept_aside_and_named(project, capsys):
    base = make_frame(project)
    (r,) = run_frames(project, [frame_job("a", EDIT, refs=[base])], backend=FakeImages(echo_first=True))
    aside = project / "04_frames/_old/a.unchanged.png"
    assert r.status == "fail" and aside.is_file()
    assert "04_frames/_old/a.unchanged.png" in r.note and r.note.index("allow_unchanged") < r.note.index("_old")
    assert not (project / "04_frames/a.png").exists()
    assert [s["item"] for s in spend_lines(project)] == ["a"]
    assert "04_frames/_old/a.unchanged.png" in capsys.readouterr().out


def test_unchanged_edit_aside_does_not_touch_the_existing_output(project):
    base = make_frame(project)
    make_png(project, "04_frames/a.png", color=(1, 2, 3))
    before = (project / "04_frames/a.png").read_bytes()
    run_frames(project, [frame_job("a", EDIT, refs=[base])], backend=FakeImages(echo_first=True), force=True)
    assert (project / "04_frames/a.png").read_bytes() == before


def test_resolve_spec_records_variable_refs(project):
    (project / "02_references/characters").mkdir(parents=True)
    (project / "02_references/characters/c.md").write_text(
        "## Locked description\n> a girl with a yellow raincoat\n", encoding="utf-8")
    ref = "@02_references/characters/c.md#Locked description"
    write_jobs(project, [], variables={"INLINE": "plain words", "NUM": 3})
    panels = write_jobs(project, [], rel="p.json", variables_from="02_references/refs.json",
                        variables={"HERO": ref})
    spec = load_spec(project, panels)
    assert spec["variable_refs"] == {"HERO": ref}  # only "@" strings are recorded
    assert spec["variable_files"] == {"INLINE": "02_references/refs.json", "NUM": "02_references/refs.json",
                                      "HERO": None}  # None: the file's own "variables"
    assert spec["variables"]["HERO"] == "a girl with a yellow raincoat"  # the value is still resolved
    assert spec["variables"]["INLINE"] == "plain words"


def test_a_jpeg_reply_is_saved_as_a_png(project):
    import io

    class JpegImages(FakeImages):
        def generate(self, model, refs, prompt, aspect, size):
            buf = io.BytesIO()
            Image.new("RGB", (8, 8), "red").save(buf, "JPEG")
            return buf.getvalue(), 0.07

    r = run_jobs(project, write_jobs(project, [img_job("a")]), backend=JpegImages())
    assert [x.status for x in r] == ["saved"]
    assert (project / "out/a.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_image_spend_line_records_the_shape_asked_and_got(project):
    jobs = write_jobs(project, [img_job("a"), {**img_job("b"), "aspect": "16:9"}])
    run_jobs(project, jobs, backend=FakeImages())
    a, b = spend_lines(project)
    assert a["task"] == "image" and a["asked"]["aspect"] == "9:16" and a["got"]["size"] == "90x160"
    assert a["off"] == [] and a["model"] and a["res"]
    assert b["off"] == ["shape"] and b["asked"]["aspect"] == "16:9"  # recorded; the image is still saved
    assert (project / "out/b.png").exists()


def test_an_image_of_an_unlisted_size_is_saved_and_its_spend_line_says_off_size(project, monkeypatch, capsys):
    from dataclasses import replace

    from story_shorts import model_table
    rec = model_table.image_model("gemini-nano-banana-3")
    monkeypatch.setitem(model_table.IMAGE_MODELS, "gemini-nano-banana-3",
                        replace(rec, sizes_px={"2K": {"9:16": ((1536, 2752),)}}, px_source="measured on 3 images"))
    run_jobs(project, write_jobs(project, [img_job("a")]), backend=FakeImages())
    (line,) = spend_lines(project)
    assert line["off"] == ["size"] and line["asked"]["expected_px"] == ["1536x2752"] and line["got"]["size"] == "90x160"
    assert (project / "out/a.png").exists()  # recorded, never refused
    assert "(expected 1536x2752)" in capsys.readouterr().out


def test_a_job_for_a_model_whose_record_says_openrouter_builds_that_backend(project, monkeypatch):
    from story_shorts import model_table
    rec = model_table.image_model("gemini-nano-banana-3")
    monkeypatch.setattr(model_table, "IMAGE_MODELS", {**model_table.IMAGE_MODELS, "plain-img": __import__("dataclasses").replace(
        rec, backend="openrouter-images", key_env="OPENROUTER_API_KEY")})
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    assert isinstance(image_backend_for("plain-img", project), OpenRouterImages)
    built = []
    monkeypatch.setattr("story_shorts.jobs.image_backend_for", lambda model, root: built.append(model) or FakeImages())
    jobs = write_jobs(project, [img_job("a", model="plain-img"), img_job("b", model="gemini-nano-banana-3")])
    run_jobs(project, jobs)
    assert sorted(built) == ["gemini-nano-banana-3", "plain-img"]  # one backend per backend id


def test_a_size_or_aspect_the_record_does_not_list_is_refused_before_a_call(project):
    fake = FakeImages()
    jobs = write_jobs(project, [img_job("a", model="gemini-nano-banana-3", size="4k"),
                                img_job("b", model="gemini-nano-banana-3", aspect="7:5"),
                                img_job("c", model="gemini-nano-banana-3", aspect="1:1", size="4K")])
    r = run_jobs(project, jobs, backend=fake)
    assert [x.status for x in r] == ["fail", "fail", "saved"]
    assert "'4k'" in r[0].note and "1K, 2K, 4K, 8K" in r[0].note
    assert "'7:5'" in r[1].note and "9:16" in r[1].note
    assert len(fake.calls) == 1


def test_a_film_size_the_record_does_not_list_refuses_every_job(project):
    jobs = write_jobs(project, [img_job("a")], image_size="2k")
    assert [x.status for x in run_jobs(project, jobs, backend=FakeImages())] == ["fail"]


def test_the_dry_run_and_the_reservation_use_the_size_price(project, monkeypatch, capsys):
    jobs = write_jobs(project, [img_job("a", size="4K")])
    run_jobs(project, jobs, dry_run=True)
    assert "US$0.13" in capsys.readouterr().out
    held = []
    real = spend.reserve
    monkeypatch.setattr(spend, "reserve", lambda root, cfg, usd, label="": held.append(usd) or real(root, cfg, usd, label))
    run_jobs(project, jobs, backend=FakeImages())
    assert held == [pytest.approx(0.1326)]
