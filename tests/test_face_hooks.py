"""The face checks inside other commands: check-frame, check-clip, approve, the warnings before a paid shot, the refs
dry run and doctor. The engine is a stand-in (facekit.py)."""
import json
import subprocess
from types import SimpleNamespace

import pytest

import facekit
from facekit import A1, A2, B1, B2, CHECK, FAIL, PASS, person, picture
from fakes import FakeImages, FakeReviewer, FakeVideo
from helpers_group import build_group_film
from test_shot import _blender_film, _fake_clay
from story_shorts import approvals, face_hooks, face_refs, faces, group_take, outcomes
from story_shorts.check_clip import check_clip
from story_shorts.check_frame import check_frame
from story_shorts.cli import main
from story_shorts.doctor import run_checks
from story_shorts.jobs import run_jobs
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts
from story_shorts.shot import run_shot

PHOTO = "02_references/characters/ann/source/photo1.png"
SHEET = "02_references/characters/ann/sheet.png"
CENTRE = (320, 180)


@pytest.fixture
def film_ann(film, monkeypatch):
    """A film with one real person, ann (two source photos), and the fake engine."""
    facekit.use(monkeypatch)
    person(film, "ann", A1, A2)
    monkeypatch.chdir(film)
    return film


def _shots(root, **shot):
    """One frames-route shot, S01, with a start frame and ann in it."""
    row = {"id": "S01", "dur": "6s", "route": "frames", "route_reason": "test", "mode": "F2V",
           "frames": ["S01_start"], "characters": ["ann"], "camera": "Slow push in.", "lighting": "Soft.",
           "location": "A room.", "action": "ann walks.", "sound": "Wind.", **shot}
    spec = {"defaults": {"style": "STY", "voice": "No dialogue.", "text": "none"}, "shots": [row]}
    (root / "05_prompts").mkdir(parents=True, exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")


def _frame(root, *squares, job="S01_start"):
    picture(root / "04_frames" / f"{job}.png", *squares, size=(360, 640))
    (root / "04_frames" / "frames.json").write_text(json.dumps(
        {"jobs": [{"id": job, "out": f"04_frames/{job}.png", "prompt": "ann in a room"}]}), encoding="utf-8")


def _face(colour, yaw=30, px=120):
    return ((180, 320), px, colour, yaw)


def _frame_report(root, name="S01_start"):
    return json.loads(check_frame(root, name).with_suffix(".json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- check-frame

def test_check_frame_judges_the_real_people_and_looks_into_the_lens(film_ann):
    _shots(film_ann)
    _frame(film_ann, _face(FAIL, 0))
    data = _frame_report(film_ann)
    assert {f["category"] for f in data["flags"]} >= {"likeness", "lens_look"}
    assert data["faces"]["people"]["ann"]["verdict"] == "fail"
    assert any(n.startswith("faces: ann: pass at") for n in data["notes"])


def test_check_frame_honours_to_camera(film_ann):
    _shots(film_ann, to_camera=["ann"])
    _frame(film_ann, _face(PASS, 0))
    assert [f for f in _frame_report(film_ann)["flags"] if f["category"] in ("lens_look", "likeness")] == []


def test_check_frame_says_what_is_missing_without_the_models(film_ann, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv(faces.CACHE_ENV, str(film_ann / "no-cache"))
    _shots(film_ann)
    _frame(film_ann, _face(PASS))
    data = _frame_report(film_ann)
    assert any("faces: not checked" in n and "check-faces --setup" in n for n in data["notes"])
    assert "faces" not in data
    assert "no-cache" not in json.dumps(data)  # the report is the film's to keep; the cache is this machine's folder


def test_check_frame_does_not_flag_an_unnamed_face_of_a_shot_with_a_deliberate_look(film, monkeypatch):
    facekit.use(monkeypatch)
    (film / "01_story").mkdir(exist_ok=True)
    (film / "01_story" / "brief.md").write_text("- **Film kind:** photoreal\n", encoding="utf-8")
    person(film, "hero", real=False)  # an invented character: no photos, so the check cannot name them
    _frame(film, _face(PASS, 0))
    for to_camera, flagged in ((None, True), (["hero"], False)):
        _shots(film, characters=["hero"], to_camera=to_camera)
        assert any(f["category"] == "lens_look" for f in _frame_report(film)["flags"]) is flagged


def test_a_real_persons_name_in_the_brief_need_not_be_spelled_as_the_folder(film, monkeypatch):
    facekit.use(monkeypatch)
    person(film, "ann-lee", A1, A2, real=False)  # only the brief says they are real
    (film / "01_story").mkdir(exist_ok=True)
    brief = film / "01_story" / "brief.md"
    brief.write_text("- **Real people:** Ann Lee\n", encoding="utf-8")
    portrait = "02_references/characters/ann-lee/portrait.png"
    assert face_refs.person_of(film, portrait) == "ann-lee"
    assert face_refs.hero_refusal(film, {"id": "ann-lee_hero", "out": portrait})
    assert face_hooks.expected(film, None, "ann-lee walks in") == ["ann-lee"]
    brief.write_text("- **Real people:** Anne\n", encoding="utf-8")  # no such folder: doctor says so, once
    lines = [name for name, *_ in face_hooks.doctor_checks(film) if name.startswith("Anne")]
    assert len(lines) == 1 and "no 02_references/characters/Anne/" in lines[0] and "ann-lee" in lines[0]


def test_a_film_with_no_one_real_is_checked_as_before(film, monkeypatch):
    facekit.use(monkeypatch)
    person(film, "ann", A1, real=False)
    _shots(film)
    _frame(film, _face(FAIL, 0))
    data = _frame_report(film)
    assert "faces" not in data and not any("faces:" in n for n in data["notes"])
    assert face_hooks.doctor_checks(film) == []


def test_a_photo_of_someone_else_neither_lowers_the_line_nor_scores(film_ann, capsys):
    picture(film_ann / SHEET, (CENTRE, 120, CHECK))
    with pytest.raises(ProjectError, match="below the line 0.86"):
        approvals.approve(film_ann, SHEET)
    group = "02_references/characters/ann/source/photo3.png"
    picture(film_ann / group, (CENTRE, 200, B1))  # a group photo in which someone else's face is the largest
    with pytest.raises(ProjectError, match="below the line 0.86"):
        approvals.approve(film_ann, SHEET)
    assert f"{group} does not match the other photos" in capsys.readouterr().out
    picture(film_ann / SHEET, (CENTRE, 120, B2))  # the other person in that photo
    with pytest.raises(ProjectError, match="far below the line"):
        approvals.approve(film_ann, SHEET)
    picture(film_ann / SHEET, (CENTRE, 120, PASS))  # a pass too is the user's to accept while the photo is there
    with pytest.raises(ProjectError, match="passes a line in doubt.*photo3.png"):
        approvals.approve(film_ann, SHEET)
    assert "likeness: pass" in approvals.approve(film_ann, SHEET, override="they are all ann")
    (film_ann / group).unlink()
    assert "likeness: pass" in approvals.approve(film_ann, SHEET)


@pytest.mark.parametrize("broken", ["<<<<<<< HEAD\n{}\n=======\n{}\n>>>>>>> other\n", "[]"])
def test_an_approval_never_writes_over_a_records_file_it_cannot_read(film_ann, broken):
    picture(film_ann / SHEET, (CENTRE, 120, PASS))
    records_file = film_ann / face_refs.APPROVED
    records_file.write_text(broken, encoding="utf-8")
    with pytest.raises(ProjectError, match="approved.json"):
        approvals.approve(film_ann, SHEET)
    assert records_file.read_text(encoding="utf-8") == broken


# ---------------------------------------------------------------- check-clip

@pytest.mark.ffmpeg
def test_check_clip_lists_likeness_per_person_with_frame_times(film_ann):
    _shots(film_ann)
    build_prompts(film_ann)
    png = picture(film_ann / "p.png", _face(FAIL, 0), size=(360, 640))
    clip = film_ann / "06_generations" / "S01_T01_360p.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(png), "-t", "1.5", "-r", "24", "-pix_fmt",
                    "yuv444p", "-c:v", "libx264", "-crf", "10", str(clip)], check=True, capture_output=True)
    png.unlink()
    check_clip(film_ann, "S01", take="T01", local_only=True)
    data = json.loads((film_ann / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))
    samples = data["faces"]["people"]["ann"]["samples"]
    assert [s["t"] for s in samples][:3] == [0.0, 0.25, 0.5] and samples[0]["verdict"] == "fail"
    assert any(n.startswith("faces: ann: median") and "fail 0.00-" in n for n in data["notes"])
    cats = {f["category"] for f in data["flags"]}
    assert {"likeness", "lens_look"} <= cats


@pytest.mark.ffmpeg
def test_a_look_the_face_check_and_the_review_both_see_is_one_flag(film_ann):
    _shots(film_ann)
    build_prompts(film_ann)
    png = picture(film_ann / "p.png", _face(PASS, 0), size=(360, 640))
    clip = film_ann / "06_generations" / "S01_T01_360p.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(png), "-t", "1.5", "-r", "24", "-pix_fmt",
                    "yuv444p", "-c:v", "libx264", "-crf", "10", str(clip)], check=True, capture_output=True)
    png.unlink()
    looks = [{"category": "lens_look", "who": "ann", "t": 0.0, "t_end": 1.5, "severity": "high", "what": "eyes on us"},
             {"category": "lens_look", "who": "the dog", "t": 0.0, "t_end": 0.5, "severity": "medium", "what": "a glance"}]
    check_clip(film_ann, "S01", take="T01", reviewer=FakeReviewer({"verdict": "fix", "score": 5, "summary": "s",
                                                                   "issues": looks}))
    data = json.loads((film_ann / "qc" / "clips" / "S01_T01.json").read_text(encoding="utf-8"))
    mine, dog = [f for f in data["flags"] if f["category"] == "lens_look"]  # not three: the local one is in ann's
    assert mine["who"] == "ann" and dog["who"] == "the dog" and mine["severity"] == "high"
    assert "eyes on us" in mine["text"] and "The local face check reads it too: ann's head faces" in mine["text"]
    assert (mine["at"], mine["until"]) == (0.0, 1.5)
    # asked about once, also after a free re-measure has put the local flag beside the stored review
    assert len(outcomes.high_flags(film_ann, "S01", "T01")) == 1
    check_clip(film_ann, "S01", take="T01", local_only=True)
    assert len([f for f in outcomes.high_flags(film_ann, "S01", "T01") if f["category"] == "lens_look"]) == 1


@pytest.mark.parametrize("kind", ["animated", "photoreal"])
def test_check_clip_spends_no_time_on_faces_when_no_one_is_real(film, monkeypatch, kind):
    facekit.use(monkeypatch)
    person(film, "ann", A1, real=False)
    (film / "01_story").mkdir(exist_ok=True)
    (film / "01_story" / "brief.md").write_text(f"- **Film kind:** {kind}\n", encoding="utf-8")
    _shots(film)
    monkeypatch.setattr(faces, "Judge", lambda *a, **k: pytest.fail("the faces were read"))
    assert face_hooks.clip_hook(film, "S01", film / "no.mp4") == ([], [], None)


def test_a_driver_take_warns_of_a_face_before_it_is_paid_for_and_of_a_missing_one_once(film_ann, capsys):
    portrait = "02_references/characters/ann/portrait.png"
    missing = "shows ann, a real person, and no face image of them is attached"
    for attach, expected in (([portrait], f"warn  S01: {portrait} scores"), ([], missing)):
        picture(film_ann / portrait, (CENTRE, 120, FAIL))
        names = [a.removeprefix("02_references/").removesuffix(".png") for a in attach]
        _shots(film_ann, route="driver", mode=None, frames=None, dur="5s", attach=names)
        spec = json.loads((film_ann / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
        spec["shots"][0] = {k: v for k, v in spec["shots"][0].items() if v is not None}
        (film_ann / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
        build_prompts(film_ann)
        capsys.readouterr()
        assert run_shot(film_ann, "S01", dry_run=True) == []
        out = capsys.readouterr().out
        assert out.count(expected) == 1 and "dry run: nothing sent" in out
        assert "nothing sent shows ann's face" not in out


def test_a_persons_own_photo_counts_as_their_face_for_every_check(film_ann, capsys):
    _cup(film_ann)
    name = PHOTO.removeprefix("02_references/").removesuffix(".png")
    for route in ("frames", "driver"):
        extra = {"route": "driver", "mode": None, "frames": None, "dur": "5s"} if route == "driver" else {
            "mode": "ING", "frames": None}
        _shots(film_ann, attach=[name], **extra)
        spec = json.loads((film_ann / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
        spec["shots"][0] = {k: v for k, v in spec["shots"][0].items() if v is not None}
        (film_ann / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
        build_prompts(film_ann)
        capsys.readouterr()
        assert run_shot(film_ann, "S01", dry_run=True) == []
        out = capsys.readouterr().out
        assert "nothing sent shows ann's face" not in out and "no face image of them" not in out
        assert "character ann is named but none" not in out


def test_a_frames_job_is_refused_in_one_order_and_their_photo_contradicts_nothing(film_ann, capsys):
    _cup(film_ann)
    picture(film_ann / SHEET, (CENTRE, 120, PASS))
    hero = {"id": "ann_hero", "out": "02_references/characters/ann/portrait.png", "prompt": "ann holds the cup"}
    photo = {"id": "S01_start", "out": "04_frames/S01_start.png", "prompt": "ann in a room", "refs": [PHOTO]}
    holding = {"id": "S01_end", "out": "04_frames/S01_end.png", "prompt": "ann holds the cup", "refs": [PHOTO]}
    spec = {"jobs": [hero, photo, holding]}
    results = {r.id: r for r in run_jobs(film_ann, _jobs_file(film_ann, spec), dry_run=True, backend=FakeImages(),
                                         command="frames", character_refs=True)}
    out = capsys.readouterr().out
    assert results["ann_hero"].status == "fail" and "is a real person" in results["ann_hero"].note
    assert "refs  ann_hero" not in out and "ann_hero: prop" not in out  # nothing to attach to a job never made
    assert results["S01_start"].status == "planned" and "warn  S01_start" not in out  # their photo is a reference
    assert results["S01_end"].status == "fail" and "cup, which has a locked description" in results["S01_end"].note
    assert "ann" not in results["S01_end"].note.split("which has")[0].replace("S01_end", "")


def _cup(root):
    """A prop with a locked description and a hero image."""
    folder = root / "02_references" / "props" / "cup"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prop.md").write_text("# Prop: Cup\n\n## Locked description\n\n> A blue cup.\n", encoding="utf-8")
    picture(folder / "hero.png", (CENTRE, 40, PASS))


def _jobs_file(root, spec):
    path = root / "04_frames" / "frames.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec), encoding="utf-8")
    return "04_frames/frames.json"


# ---------------------------------------------------------------- approving a reference

def _sheet(root, colour=PASS, px=120):
    picture(root / SHEET, (CENTRE, px, colour))


def _approved(root):
    return json.loads((root / face_refs.APPROVED).read_text(encoding="utf-8"))


def test_a_reference_under_the_line_needs_an_override(film_ann):
    _sheet(film_ann, FAIL)
    with pytest.raises(ProjectError, match="below the line.*--override"):
        approvals.approve(film_ann, SHEET)
    assert not (film_ann / face_refs.APPROVED).exists()
    said = approvals.approve(film_ann, SHEET, override="the user says it is right")
    record = _approved(film_ann)[SHEET]
    assert record["override"]["reason"] == "the user says it is right"
    assert record["likeness"]["verdict"] == "fail" and "likeness: fail" in said


@pytest.mark.parametrize("typed", [lambda root: "./" + SHEET, lambda root: str(root / SHEET),
                                   lambda root: SHEET.replace("/", "\\")])
def test_a_reference_path_is_approved_however_it_is_typed(film_ann, typed):
    _sheet(film_ann)
    assert approvals.approve(film_ann, typed(film_ann)).startswith(f"approved {SHEET} (ann)")
    assert list(_approved(film_ann)) == [SHEET]


@pytest.mark.parametrize("colour,px,match", [(PASS, 40, "too small to score"), (None, 0, "shows no face")])
def test_a_reference_that_cannot_be_scored_needs_an_override(film_ann, colour, px, match):
    picture(film_ann / SHEET, *([(CENTRE, px, colour)] if colour else []))
    with pytest.raises(ProjectError, match=match):
        approvals.approve(film_ann, SHEET)


def test_a_reference_is_not_approved_unmeasured(film_ann, monkeypatch):
    _sheet(film_ann)
    monkeypatch.undo()
    monkeypatch.setenv(faces.CACHE_ENV, str(film_ann / "no-cache"))
    with pytest.raises(ProjectError, match="cannot be measured.*check-faces --setup") as refused:
        approvals.approve(film_ann, SHEET)
    assert "crop" not in str(refused.value) and "--override" not in str(refused.value)  # only the download is missing
    assert "not measured" not in approvals.approve(film_ann, SHEET, override="no models here")


def test_a_passing_reference_is_approved_with_where_it_came_from(film_ann, capsys):
    _sheet(film_ann)
    assert main(["approve", SHEET]) == 0
    record = _approved(film_ann)[SHEET]
    assert record["likeness"]["verdict"] == "pass" and "override" not in record
    assert not record["provenance"]["pixels"] and "no copy of a source photo" in record["provenance"]["how"]
    assert "not a photo's pixels" in capsys.readouterr().out
    assert approvals.file_state(film_ann, SHEET).state == "ok"
    _sheet(film_ann, FAIL)
    assert approvals.file_state(film_ann, SHEET).state == "changed"


def test_a_crop_of_a_photo_is_recorded_as_one(film_ann):
    out = "02_references/characters/ann/portrait.png"
    (film_ann / "02_references" / "refs.json").write_text(json.dumps({"jobs": [
        {"id": "ann_face", "out": out, "crop": {"image": PHOTO, "box": [200, 60, 440, 300]}}]}), encoding="utf-8")
    run_jobs(film_ann, "02_references/refs.json", backend=FakeImages())
    said = approvals.approve(film_ann, out)
    record = _approved(film_ann)[out]
    assert record["provenance"] == {"how": f"a crop of {PHOTO} (job ann_face)", "job": "ann_face", "photos": [PHOTO],
                                    "pixels": True}
    assert said.startswith(f"approved {out} (ann): a crop of")
    # it is scored against the other photo, not against the one it was cut from
    assert record["likeness"]["score"] == pytest.approx(0.862, abs=0.01)


def test_a_generated_image_is_said_to_be_the_models(film_ann):
    _sheet(film_ann)
    (film_ann / "02_references" / "refs.json").write_text(json.dumps({"jobs": [
        {"id": "sheet", "out": SHEET, "prompt": "a turnaround", "refs": [PHOTO]}]}), encoding="utf-8")
    how = face_refs.provenance(film_ann, SHEET, "ann")
    assert how["how"].startswith(("generated by a model from", "a model's edit of")) and not how["pixels"]
    assert how["photos"] == [PHOTO]


def test_a_person_with_no_photos_is_approved_as_not_measured(film_ann):
    for p in (film_ann / "02_references" / "characters" / "ann" / "source").iterdir():
        p.unlink()
    _sheet(film_ann, FAIL)
    assert "not measured" in approvals.approve(film_ann, SHEET)


@pytest.mark.parametrize("path", [PHOTO, "02_references/characters/ben/sheet.png"])
def test_only_a_real_persons_reference_is_approved_by_path(film_ann, path):
    person(film_ann, "ben", A1, real=False)
    with pytest.raises(ProjectError, match="only a reference image of a real person"):
        approvals.approve(film_ann, path)


# ---------------------------------------------------------------- refs

def test_refs_plans_no_hero_portrait_for_a_real_person(film_ann, capsys):
    person(film_ann, "ben", A1, real=False)
    jobs = [{"id": "ann_hero", "out": "02_references/characters/ann/portrait.png", "prompt": "a portrait"},
            {"id": "ben_hero", "out": "02_references/characters/ben/portrait.png", "prompt": "a portrait"},
            {"id": "ann_face", "out": "02_references/characters/ann/face.png",
             "crop": {"image": PHOTO, "box": [200, 60, 440, 300]}}]
    (film_ann / "02_references" / "refs.json").write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
    images = FakeImages()
    main(["refs", "--dry-run"])
    out = capsys.readouterr().out
    assert "ann is a real person, so no hero portrait is generated" in out and "source/" in out
    assert "ben is a real person" not in out
    run_jobs(film_ann, "02_references/refs.json", backend=images)
    assert not (film_ann / "02_references" / "characters" / "ann" / "portrait.png").exists()
    assert (film_ann / "02_references" / "characters" / "ann" / "face.png").is_file()
    assert (film_ann / "02_references" / "characters" / "ben" / "portrait.png").is_file()


# ---------------------------------------------------------------- warnings before a paid shot

def _dry_shot(root, capsys, **shot):
    _shots(root, **shot)
    build_prompts(root)
    capsys.readouterr()
    fake = FakeVideo()
    run_shot(root, "S01", dry_run=True, video=fake)
    assert fake.calls == []
    return capsys.readouterr().out


def test_a_shot_warns_of_likeness_and_a_look_before_it_is_paid_for(film_ann, capsys):
    _frame(film_ann, _face(FAIL, 0))
    approvals.approve(film_ann, "S01_start")
    out = _dry_shot(film_ann, capsys)
    assert "warn  S01: S01_start.png: ann scores" in out
    assert "warn  S01: S01_start.png: a face's head faces the lens" in out and "a drawing or a stranger" in out  # not hers by score
    assert "dry run: nothing sent" in out


def test_a_deliberate_look_gets_no_warning(film_ann, capsys):
    _frame(film_ann, _face(PASS, 0))
    approvals.approve(film_ann, "S01_start")
    assert "warn  S01: S01_start.png" not in _dry_shot(film_ann, capsys, to_camera=True)


def test_a_shot_that_shows_no_face_says_to_attach_one(film_ann, capsys):
    _frame(film_ann, _face(PASS, px=40))
    approvals.approve(film_ann, "S01_start")
    out = _dry_shot(film_ann, capsys)
    assert "nothing sent shows ann's face at 60 px or more" in out


def test_a_shot_without_the_models_says_so_and_goes_on(film_ann, capsys, monkeypatch):
    _frame(film_ann, _face(PASS))
    approvals.approve(film_ann, "S01_start")
    monkeypatch.undo()
    monkeypatch.setenv(faces.CACHE_ENV, str(film_ann / "no-cache"))
    monkeypatch.chdir(film_ann)
    out = _dry_shot(film_ann, capsys)
    assert "faces not checked before this shot" in out and "dry run: nothing sent" in out


@pytest.mark.ffmpeg
def test_a_chained_start_frame_is_judged_before_the_take_is_paid_for(film_ann, capsys):
    _shots(film_ann)
    png = picture(film_ann / "p.png", _face(FAIL, 0), size=(360, 640))
    clip = film_ann / "06_generations" / "S00_T01_360p.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(png), "-t", "0.5", "-r", "24", "-pix_fmt",
                    "yuv444p", "-c:v", "libx264", "-crf", "8", str(clip)], check=True, capture_output=True)
    face_hooks.shot_warnings(film_ann, ["S01"], chain=("S00", clip, SimpleNamespace(trim=None)))
    out = capsys.readouterr().out
    assert "warn  S01: the last frame of S00_T01_360p.mp4: ann scores" in out


def test_approving_a_frame_warns_and_still_approves(film_ann, capsys):
    _shots(film_ann)
    _frame(film_ann, _face(FAIL, 0))
    approvals.approve(film_ann, "S01_start")
    out = capsys.readouterr().out
    assert "warn  S01_start: ann scores" in out and "lens" in out
    assert approvals.file_state(film_ann, "04_frames/S01_start.png").state == "ok"


# ---------------------------------------------------------------- doctor

def test_doctor_reports_the_models_their_licences_and_the_gaze_package(film_ann, monkeypatch, tmp_path):
    monkeypatch.setenv(faces.CACHE_ENV, str(tmp_path / "empty"))
    checks = run_checks(film_ann)
    models = next(c for c in checks if c.name.startswith("face models"))
    assert models.ok and "NOT ready" in models.name and "check-faces --setup" in models.name
    assert "MIT" in models.name and "Apache-2.0" in models.name and "non-commercial" in models.name
    assert any(c.name.startswith("gaze:") for c in checks)
    assert not any("no photos" in c.name for c in checks)
    person(film_ann, "cat")
    assert any(c.ok and c.name.startswith("cat: a real person with no photos") for c in run_checks(film_ann))


def test_doctor_marks_what_the_film_needs_and_does_not_have_and_still_passes(film_ann, monkeypatch, tmp_path,
                                                                            capsys):
    monkeypatch.setenv(faces.CACHE_ENV, str(tmp_path / "empty"))
    person(film_ann, "cat")
    checks = run_checks(film_ann)
    marked = [c.name.split(" ")[0] for c in checks if c.warn]
    assert marked == ["face", "cat:"] and all(c.ok for c in checks if c.warn)
    monkeypatch.chdir(film_ann)
    main(["doctor"])
    out = capsys.readouterr().out
    assert "! face models" in out and "! cat: a real person with no photos" in out
    assert "✓ face models" not in out


def test_a_face_under_their_check_line_does_not_count_as_shown(film_ann, capsys):
    _frame(film_ann, _face((0, 0, 200)))  # 0.37 against ann, under her check line
    approvals.approve(film_ann, "S01_start")
    assert "nothing sent shows ann's face at 60 px or more" in _dry_shot(film_ann, capsys)
