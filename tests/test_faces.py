"""`story-shorts check-faces`: the models, the calibration from source/ photos, the verdicts and the reports. The
engine is a stand-in (facekit.py) except in the last test, which runs the real one when its models are in the cache."""
import hashlib
import io
import json
import shutil
import subprocess
import urllib.request

import numpy as np
import pytest
from PIL import Image, ImageDraw

import facekit
from facekit import A1, A2, B1, B2, CHECK, FAIL, PASS, person, picture
from story_shorts import faces, flaw_fixes
from story_shorts.cli import main
from story_shorts.project import ProjectError


@pytest.fixture
def cast(film, monkeypatch):
    """A film with two real people, two photos each; returns (root, engine)."""
    engine = facekit.use(monkeypatch)
    person(film, "ann", A1, A2)
    person(film, "ben", B1, B2)
    monkeypatch.chdir(film)
    return film, engine


def _report(root, item):
    return json.loads((root / "qc" / "faces" / f"{item}.json").read_text(encoding="utf-8"))


def _models(monkeypatch, tmp_path, content=b"model bytes"):
    """Two small stand-in models in an empty cache; urlopen serves `content`."""
    monkeypatch.setenv(faces.CACHE_ENV, str(tmp_path / "cache"))
    models = tuple(faces.Model(f"m{i}.onnx", f"https://example.invalid/m{i}",
                               hashlib.sha256(b"model bytes").hexdigest(), "licence") for i in (1, 2))
    monkeypatch.setattr(faces, "MODELS", models)
    monkeypatch.setattr(faces, "IRIS", faces.Model("iris.task", "https://example.invalid/iris",
                                                   hashlib.sha256(b"model bytes").hexdigest(), "licence"))
    asked = []

    def serve(url, timeout):
        asked.append(url)
        return io.BytesIO(content)

    monkeypatch.setattr(urllib.request, "urlopen", serve)
    return asked


def test_setup_downloads_the_pinned_models_once(tmp_path, monkeypatch, capsys):
    asked = _models(monkeypatch, tmp_path)
    assert len(faces.model_problems()) == 2
    assert main(["check-faces", "--setup"]) == 0
    assert len(asked) == 3 and faces.model_problems() == []
    assert "gaze:" in capsys.readouterr().out
    faces.setup()
    assert len(asked) == 3  # already there


def test_setup_saves_nothing_that_is_not_the_pinned_file(tmp_path, monkeypatch):
    _models(monkeypatch, tmp_path, content=b"something else")
    with pytest.raises(ProjectError, match="not the pinned"):
        faces.setup()
    assert list((tmp_path / "cache").iterdir()) == []


def test_without_the_models_the_engine_says_what_to_run(tmp_path, monkeypatch):
    monkeypatch.setenv(faces.CACHE_ENV, str(tmp_path / "cache"))
    with pytest.raises(ProjectError, match="check-faces --setup"):
        faces.load_engine()


def test_leave_one_out_calibrates_a_line_per_person(cast):
    root, engine = cast
    judge = faces.Judge(root)
    line = judge.lines["ann"]
    best = faces.cosine(*[p.emb for p in judge.galleries["ann"]])
    stranger = max(faces.cosine(p.emb, q.emb) for p in judge.galleries["ann"] for q in judge.galleries["ben"])
    assert line.pass_ == pytest.approx(best) and line.check == pytest.approx((best + stranger) / 2)
    assert line.basis == "leave-one-out over 2 photos" and line.notes == []


def test_a_score_at_the_line_reaches_it():
    line = faces.Line(0.6, 0.4, "", [])
    assert faces.verdict(0.599, 120, line) == "pass" and faces.verdict(0.397, 120, line) == "check"
    assert faces.verdict(0.59, 120, line) == "check" and faces.verdict(0.99, 59, line) == "untrusted"


def test_one_photo_gives_a_fixed_line_and_says_so(film, monkeypatch):
    facekit.use(monkeypatch)
    person(film, "ann", A1)
    line = faces.Judge(film).lines["ann"]
    assert (line.pass_, line.check) == (faces.FIXED_PASS, faces.SAME_PERSON)
    assert "not calibrated" in line.basis and "add at least 2" in line.notes[0]


def test_two_crops_of_one_picture_do_not_calibrate(film, monkeypatch):
    facekit.use(monkeypatch)
    person(film, "ann", A1, (200, 81, 0))
    assert "not calibrated" in faces.Judge(film).lines["ann"].basis


def test_a_photo_that_is_not_like_the_others_is_named_and_the_line_holds(film, monkeypatch):
    facekit.use(monkeypatch)
    person(film, "ann", (200, 0, 0), (0, 200, 0))
    line = faces.Judge(film).lines["ann"]
    assert line.pass_ == faces.SAME_PERSON and "does not match the other photos" in line.notes[0]


def test_a_photo_with_too_small_a_face_cannot_calibrate(film, monkeypatch):
    facekit.use(monkeypatch)
    person(film, "ann", A1, A2, px=40)
    judge = faces.Judge(film)
    assert judge.lines == {} and "no photo" in judge.missing("ann")


def test_embeddings_are_cached_until_the_photo_changes(cast):
    root, engine = cast
    faces.Judge(root)
    assert engine.embedded == 4
    faces.Judge(root)
    assert engine.embedded == 4
    picture(root / "02_references" / "characters" / "ann" / "source" / "photo1.png", ((320, 180), 120, PASS))
    faces.Judge(root)
    assert engine.embedded == 5
    cache = json.loads((root / faces.CACHE).read_text(encoding="utf-8"))
    assert cache["engine"] == "fake"


def test_check_faces_gives_a_verdict_per_person(cast, capsys):
    root, _ = cast
    picture(root / "04_frames" / "F1.png", ((150, 180), 120, CHECK), ((450, 180), 120, B1))
    assert main(["check-faces", "04_frames/F1.png", "--expect", "ann,ben"]) == 0
    data = _report(root, "04_frames_F1")
    people = data["result"]["people"]
    assert people["ann"]["verdict"] == "check" and people["ben"]["verdict"] == "pass"
    assert [f["category"] for f in data["flags"]] == ["likeness"] and data["flags"][0]["severity"] == "low"
    out = capsys.readouterr().out
    assert "cannot judge hair" in out and "lead for the reviewer" in out
    assert "cannot judge hair" in (root / "qc" / "faces" / "04_frames_F1.md").read_text(encoding="utf-8")


def test_a_face_far_from_the_photos_fails(cast):
    root, _ = cast
    picture(root / "F1.png", ((320, 180), 120, FAIL))
    faces.check_faces(root, "F1.png", ["ann"])
    data = _report(root, "F1")
    assert data["result"]["people"]["ann"]["verdict"] == "fail"
    assert data["flags"][0]["severity"] == "medium"  # a lead, never more


def test_a_small_face_is_untrusted_and_never_a_pass(cast):
    root, _ = cast
    picture(root / "F1.png", ((320, 180), 40, PASS))
    faces.check_faces(root, "F1.png", ["ann"])
    data = _report(root, "F1")
    assert data["result"]["people"]["ann"]["verdict"] == "untrusted"
    assert "under 60 px" in data["flags"][0]["text"]


def test_a_turned_head_is_not_scored_and_a_missing_person_is_said(cast):
    root, _ = cast
    picture(root / "F1.png", ((320, 180), 120, PASS, 70))
    faces.check_faces(root, "F1.png", ["ann", "ben"])
    people = _report(root, "F1")["result"]["people"]
    assert people["ann"]["verdict"] == "turned away" and people["ben"]["verdict"] == "not found"


def test_one_face_is_not_given_to_two_people(cast):
    root, _ = cast
    picture(root / "F1.png", ((320, 180), 120, PASS))
    faces.check_faces(root, "F1.png", ["ann", "ben"])
    people = _report(root, "F1")["result"]["people"]
    assert people["ann"]["verdict"] == "pass" and people["ben"]["verdict"] == "not found"


def test_without_photos_it_says_what_is_missing(film, monkeypatch):
    facekit.use(monkeypatch)
    person(film, "ann")
    picture(film / "F1.png", ((320, 180), 120, PASS))
    faces.check_faces(film, "F1.png", ["ann"])
    data = _report(film, "F1")
    assert data["result"]["people"]["ann"]["verdict"] == "no photos" and data["flags"] == []
    assert any("no photos in 02_references/characters/ann/source/" in n for n in data["notes"])


def test_check_faces_names_an_unknown_character_and_needs_a_picture(cast):
    root, _ = cast
    picture(root / "F1.png", ((320, 180), 120, PASS))
    with pytest.raises(ProjectError, match="ann, ben"):
        faces.check_faces(root, "F1.png", ["anne"])
    assert main(["check-faces"]) != 0


def _clip(path, frames):
    """An mp4 of (seconds, squares) parts."""
    path.parent.mkdir(parents=True, exist_ok=True)
    parts = path.parent / "parts"
    lines = []
    for i, (seconds, squares) in enumerate(frames):
        png = picture(parts / f"p{i}.png", *squares)
        lines += [f"file '{png.as_posix()}'", f"duration {seconds}"]
    lines.append(lines[-2])
    listing = parts / "list.txt"
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-t",
                    str(sum(s for s, _ in frames)), "-vf", "fps=24", "-pix_fmt", "yuv444p", "-c:v", "libx264",
                    "-crf", "10", str(path)], check=True, capture_output=True)
    shutil.rmtree(parts)
    return path


@pytest.mark.ffmpeg
def test_a_clip_reports_each_person_with_times_and_the_looks_into_the_lens(cast):
    root, _ = cast
    shutil.rmtree(root / "02_references" / "characters" / "ben")  # so the face unlike ann is nobody else's
    face = lambda colour, yaw=30: [((320, 180), 120, colour, yaw)]
    _clip(root / "c.mp4", [(1.0, face(PASS)), (1.5, face(FAIL)), (1.0, face(PASS, 0))])
    faces.check_faces(root, "c.mp4", ["ann"])
    data = _report(root, "c")
    ann = data["result"]["people"]["ann"]
    assert [s["t"] for s in ann["samples"]][:3] == [0.0, 0.25, 0.5]
    assert ann["verdict"] == "pass" and ann["worst"]["t"] >= 1.0 and ann["below_s"] >= 1.0
    texts = [f["text"] for f in data["flags"]]
    assert any(t.startswith("ann scores") and "under the check line" in t for t in texts)  # the run, not the median
    look = next(f for f in data["flags"] if f["category"] == "lens_look")
    assert (look["at"], look["until"]) == pytest.approx((2.5, 3.25), abs=0.3) and "head direction only" in look["text"]
    line = next(n for n in data["notes"] if n.startswith("ann: median"))
    assert "fail 1." in line and "pass 0.00-" in line


@pytest.mark.skipif(bool(faces.model_problems()), reason="the face models are not downloaded (check-faces --setup)")
def test_the_real_engine_finds_and_embeds_a_drawn_face():
    import cv2

    img = np.full((640, 640, 3), 200, np.uint8)
    cv2.ellipse(img, (320, 330), (150, 200), 0, 0, 360, (150, 180, 225), -1)
    cv2.ellipse(img, (320, 190), (165, 100), 0, 180, 360, (30, 40, 60), -1)
    for x in (260, 380):
        cv2.ellipse(img, (x, 290), (34, 17), 0, 0, 360, (245, 245, 245), -1)
        cv2.circle(img, (x, 290), 13, (50, 30, 20), -1)
        cv2.ellipse(img, (x, 258), (40, 10), 0, 180, 360, (40, 50, 70), 6)
    cv2.line(img, (320, 300), (305, 380), (110, 140, 190), 6)
    cv2.line(img, (305, 380), (335, 383), (110, 140, 190), 6)
    cv2.ellipse(img, (320, 440), (62, 22), 0, 0, 180, (80, 80, 180), -1)
    img = cv2.GaussianBlur(img, (0, 0), 3)
    engine = faces.load_engine()
    found = engine.detect(img)
    assert len(found) == 1 and 250 < found[0].px < 380
    vector = engine.embed(img, found[0])
    assert vector.shape == (128,) and np.linalg.norm(vector) == pytest.approx(1.0)
    assert engine.detect(np.zeros((360, 640, 3), np.uint8)) == []


@pytest.mark.ffmpeg
def test_a_person_who_leaves_is_not_scored_on_the_one_who_stays(cast):
    root, _ = cast
    face = lambda colour, x: ((x, 180), 120, colour, 30)
    _clip(root / "c.mp4", [(1.0, [face(PASS, 200), face(B1, 450)]), (2.0, [face(B1, 450)])])
    faces.check_faces(root, "c.mp4", ["ann"])
    data = _report(root, "c")
    ann = data["result"]["people"]["ann"]
    assert ann["verdict"] == "pass" and ann["judged"] == 4 and ann["not_found"] == 8
    assert data["flags"] == []


def test_a_face_unlike_everyone_is_still_scored(cast):
    root, _ = cast
    picture(root / "F1.png", ((320, 180), 120, FAIL))
    faces.check_faces(root, "F1.png", ["ann"])
    assert _report(root, "F1")["result"]["people"]["ann"]["verdict"] == "fail"


def test_pictures_with_names_that_are_not_ascii_keep_their_own_reports(cast):
    root, _ = cast
    for name in ("é.png", "ü.png"):
        picture(root / name, ((320, 180), 120, PASS))
        faces.check_faces(root, name)
    assert _report(root, "é")["source"] == "é.png" and _report(root, "ü")["source"] == "ü.png"


def test_the_cached_embeddings_stay_out_of_git_and_go_with_their_photo(cast):
    root, _ = cast
    faces.Judge(root)
    cache = root / faces.CACHE
    assert (cache.parent / ".gitignore").read_text(encoding="utf-8") == "*\n"
    assert len(json.loads(cache.read_text(encoding="utf-8"))["found"]["ann"]) == 2
    (root / "02_references" / "characters" / "ann" / "source" / "photo2.png").unlink()
    faces.Judge(root)
    assert len(json.loads(cache.read_text(encoding="utf-8"))["found"]["ann"]) == 1


@pytest.mark.parametrize("start,end,fix", [(0.0, 1.0, "trim"), (4.75, 5.75, "trim"), (0.0, 5.75, "retake"),
                                           (1.0, 1.5, "retake"), (2.5, 3.0, "retake"),
                                           (0.5, 3.0, "trim"),  # over the middle of the take, and half of it
                                           (0.0, 3.25, "retake")])  # more than half: too little would be left
def test_a_trim_is_suggested_only_for_a_look_at_the_head_or_tail(start, end, fix):
    looks = [{"t": start + i * faces.STEP_S, "name": "ann", "severity": "medium", "basis": "head", "off_deg": 5}
             for i in range(int((end - start) / faces.STEP_S) + 1)]
    flag, = faces.lens_flags(looks)
    assert (flag.at, flag.until, flag.who) == (start, end, "ann")
    assert flaw_fixes.suggest_fix(flag, 6.0, "frames") == fix
    assert flaw_fixes.suggest_fix(flag, 6.0, "driver") == ("trim" if fix == "trim" else "blocking")
    assert faces.lens_flags(looks, to_camera={"Ann"}) == []  # read as the clay and driver checks read "to_camera"


def test_a_face_under_the_check_line_is_given_no_ones_name(film, monkeypatch):
    """A drawing or a toy scores a little against someone's photos. Calling it theirs flags a person who may not be
    in the picture; the person expected there is still reported as failing."""
    facekit.use(monkeypatch)
    person(film, "ann", A1, A2)
    picture(film / "F1.png", ((150, 180), 120, FAIL, 0), ((450, 180), 120, PASS, 0))  # FAIL scores 0.37, check 0.56
    faces.check_faces(film, "F1.png")
    data = _report(film, "F1")
    assert [(f["name"], f["score"] > faces.UNKNOWN) for f in data["result"]["faces"]] == [(None, True), ("ann", True)]
    other, ann = sorted(data["flags"], key=lambda f: f["severity"] != "low")
    assert other["severity"] == "low" and "may be a drawing or a stranger" in other["text"]
    assert ann["severity"] == "medium" and ann["who"] == "ann" and "drawing" not in ann["text"]

    picture(film / "F2.png", ((150, 180), 120, FAIL, 0))
    faces.check_faces(film, "F2.png", ["ann"])
    data = _report(film, "F2")
    assert data["result"]["people"]["ann"]["verdict"] == "fail" and data["result"]["faces"][0]["name"] is None
    assert [(f["category"], f["severity"]) for f in data["flags"]] == [("likeness", "medium"), ("lens_look", "low")]


def test_with_no_one_to_match_a_look_is_ranked_as_before(film, monkeypatch):
    facekit.use(monkeypatch)
    picture(film / "F1.png", ((320, 180), 120, PASS, 0))
    faces.check_faces(film, "F1.png")
    flag, = _report(film, "F1")["flags"]
    assert flag["severity"] == "medium" and "drawing" not in flag["text"]


def test_a_larger_false_detection_does_not_stand_in_for_the_person(cast):
    root, _ = cast
    ann = root / "02_references" / "characters" / "ann" / "source"
    picture(ann / "photo3.png", ((150, 180), 200, B1), ((450, 180), 120, PASS))  # not her, but the larger
    judge = faces.Judge(root)
    assert [p.px for p in judge.galleries["ann"]] == [120, 120, 120]
    assert judge.lines["ann"].strays == ()
    note, = judge.lines["ann"].notes
    assert "source/photo3.png a smaller face is taken" in note and "crop it" in note
    assert judge.notes(["ann"]).count(note) == 1
    picture(ann / "photo3.png", ((150, 180), 200, B1), ((450, 180), 120, (0, 60, 200)))  # no face of hers: still said
    assert faces.Judge(root).lines["ann"].strays


def _tilted(path, colour, size=120, at=(320, 180), angle=45):
    """One face square turned `angle` degrees in the plane of the picture."""
    img = Image.new("RGB", (size, size), colour)
    ImageDraw.Draw(img).rectangle([size // 2 - 3, size // 2 - 3, size // 2 + 3, size // 2 + 3], fill=(255, 255, 255))
    out = Image.new("RGB", (640, 360))
    turned = img.rotate(angle, expand=True, fillcolor=(0, 0, 0))
    out.paste(turned, (at[0] - turned.width // 2, at[1] - turned.height // 2))
    out.save(path)
    return path


@pytest.mark.parametrize("angle", [45, -45])
def test_a_tilted_face_is_read_again_level_before_it_fails(cast, angle):
    root, _ = cast
    _tilted(root / "F1.png", PASS, angle=angle)
    faces.check_faces(root, "F1.png", ["ann"])
    data = _report(root, "F1")
    assert data["result"]["people"]["ann"]["verdict"] == "pass" and data["result"]["faces"][0]["name"] == "ann"
    assert [f for f in data["flags"] if f["category"] == "likeness"] == []
    judge = faces.Judge(root, ["ann"])
    from story_shorts.review import imread

    assert judge.reference(imread(root / "F1.png"), "ann")["verdict"] == "pass"


def test_turning_the_crop_does_not_help_a_face_that_is_not_theirs(cast):
    root, _ = cast
    _tilted(root / "F1.png", (0, 60, 200))
    faces.check_faces(root, "F1.png", ["ann"])
    assert _report(root, "F1")["result"]["people"]["ann"]["verdict"] == "fail"


@pytest.mark.parametrize("colour,yaw,verdict", [(PASS, 55, "pass"), (FAIL, 55, "turned away"),
                                                (PASS, 70, "turned away")])
def test_a_head_side_on_counts_only_when_it_reaches_the_pass_line(cast, colour, yaw, verdict):
    root, _ = cast
    picture(root / "F1.png", ((320, 180), 120, colour, yaw))
    faces.check_faces(root, "F1.png", ["ann"])
    assert _report(root, "F1")["result"]["people"]["ann"]["verdict"] == verdict
    from story_shorts.review import imread

    assert faces.Judge(root).reference(imread(root / "F1.png"), "ann")["verdict"] == verdict


def test_a_side_view_does_not_raise_the_score_of_a_sheet(cast):
    root, _ = cast
    picture(root / "F1.png", ((150, 180), 120, CHECK), ((450, 180), 120, PASS, 55))
    from story_shorts.review import imread

    got = faces.Judge(root).reference(imread(root / "F1.png"), "ann")
    assert got["verdict"] == "check" and got["faces"] == 1
