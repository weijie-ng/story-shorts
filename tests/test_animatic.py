"""`story-shorts animatic`: the whole sequence from free pictures, and the gate over it."""
import json

import numpy as np
import pytest
from conftest import spend_lines
from fakes import FakeVideo
from helpers import _refs, _shot, _shots, make_clip, make_color_clip
from PIL import Image

from story_shorts import animatic, clay, driver_files, gates, media
from story_shorts.cli import main
from story_shorts.cut import read_frames
from story_shorts.narrate import VO_DIR
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts
from story_shorts.shot import run_shot

pytestmark = pytest.mark.ffmpeg


def _png(path, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (90, 160), color).save(path)


def _film(root, shots=None):
    """S01 has a clay, S02 a start frame, S03 nothing."""
    _refs(root)
    _shots(root, shots or [
        _shot("S01", route="blender", dur="3s", state_out={"light": "day"}),
        _shot("S02", dur="3s", frames=["S02_start"], state_in={"light": "night"}, attach=["hero"]),
        _shot("S03", dur="1s", action="The lamp goes out."),
    ])
    make_color_clip(clay.clay_paths(root, "S01").mp4, ["red"], seconds=1.0)
    _png(root / "04_frames" / "S02_start.png", (0, 200, 0))
    _png(root / "02_references" / "hero.png", (1, 2, 3))
    return root


def _frames(path):
    return read_frames(path, media.clip_frames(path), size=media.clip_size(path))


def _centre(frame):
    """The mean BGR of the middle of a frame, away from the label."""
    h, w = frame.shape[:2]
    return frame[h // 2 - 40:h // 2 + 40, w // 2 - 40:w // 2 + 40].mean(axis=(0, 1))


def test_cut_from_the_best_free_picture_of_each_shot_at_its_length(film, capsys):
    _film(film)
    out = animatic.build(film)
    assert out == film / "07_edit" / "animatic" / "animatic_v01.mp4"
    plan = animatic.plan(film)
    assert [(e["id"], e["kind"]) for e in plan["shots"]] == [("S01", "clay"), ("S02", "start frame"), ("S03", "card")]
    frames = _frames(out)
    assert len(frames) == (3 + 3 + 1) * 24  # S01 has no clay.json here, so its "dur"
    assert _centre(frames[10])[2] > 150 and _centre(frames[10])[1] < 90       # the red clay, held after it ends
    assert _centre(frames[3 * 24 + 5])[1] > 150                               # the green start frame
    assert media.has_audio(out) and not list(film.rglob("spend.jsonl"))
    table = out.with_suffix(".md").read_text(encoding="utf-8")
    assert "| S01 | 0.00s | 3.00s | clay |" in table and "| S03 | 6.00s | 1.00s | card |" in table
    assert "- S01>S02: light day -> night (NOT EXPLAINED)" in table
    said = capsys.readouterr().out
    assert "no picture yet for S03" in said and "story-shorts approve animatic" in said
    assert "warn  S02: join S01>S02" in said


def test_a_clay_and_a_driver_run_their_own_length(film):
    _film(film, [_shot("S01", route="driver", dur="3s"), _shot("S02", route="blender", dur="3s")])
    clay.clay_paths(film, "S02").json.parent.mkdir(parents=True, exist_ok=True)
    clay.clay_paths(film, "S02").json.write_text(json.dumps({"real_s": 1.5}), encoding="utf-8")
    paths = driver_files.driver_paths(film, "S01")
    make_clip(paths.mp4, seconds=1.0)
    for sid in ("S01", "S02"):
        make_clip(clay.clay_paths(film, sid).mp4, seconds=1.0)
    first, second = animatic.plan(film)["shots"]
    assert (first["kind"], second["kind"], second["seconds"]) == ("driver", "clay", 1.5)


def test_stills_and_an_edit_only_range(film):
    _film(film, [_shot("S01", route="blender", dur="2s"),
                 {"id": "S02", "dur": "1s", "edit": {"from": {"shot": "S01", "start_s": 1.0, "end_s": 2.0},
                                                     "speed": 0.5}}])
    clay.clay_paths(film, "S01").mp4.unlink()
    stills = clay.stills_paths(film, "S01")
    _png(stills.first, (200, 0, 0))
    _png(stills.last, (0, 0, 200))
    frames = _frames(animatic.build(film))
    assert len(frames) == 4 * 24  # 2 s, then 1 s at half speed
    assert _centre(frames[5])[2] > 150 and _centre(frames[40])[0] > 150  # the first still, then the last

    make_color_clip(clay.clay_paths(film, "S01").mp4, ["red", "blue"], seconds=1.0)  # 0-1 s red, 1-2 s blue
    frames = _frames(animatic.build(film))
    assert _centre(frames[2 * 24 + 3])[0] > 150 and _centre(frames[-3])[0] > 150  # only the blue second is shown


def test_recorded_narration_is_laid_and_the_flag_writes_every_line(film):
    from story_shorts.cut import read_audio

    _film(film)
    (film / "01_story").mkdir(exist_ok=True)
    lines = [{"id": "N1", "shot": "S02", "text": "First line.", "offset_s": 0.0},
             {"id": "N2", "shot": "S03", "text": "A line that is not recorded yet.", "offset_s": 0.0}]
    (film / "01_story" / "narration.json").write_text(json.dumps({"lines": lines}), encoding="utf-8")
    tone = film / VO_DIR / "N1.wav"
    tone.parent.mkdir(parents=True, exist_ok=True)
    media._ffmpeg(["-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-ar", "24000", "-ac", "1", str(tone)])
    plain = animatic.build(film)
    sound = read_audio(plain)
    at = lambda s: np.abs(sound[int(s * media.SR):int((s + 0.5) * media.SR)]).mean()  # noqa: E731
    assert at(3.2) > 0.01 and at(0.5) < 0.001
    written = animatic.build(film, narration_text=True)
    assert written.name == "animatic_v02.mp4"
    a, b = _frames(plain), _frames(written)
    low = slice(a.shape[1] // 2, None)
    for n in (3 * 24 + 5, 6 * 24 + 5):  # the recorded line, and the unrecorded one
        assert np.abs(a[n][low].astype(int) - b[n][low].astype(int)).mean() > 1
    assert np.abs(a[10][low].astype(int) - b[10][low].astype(int)).mean() < 1
    plain.unlink()  # a number that is free again is not reused: the highest stays the newest
    plain.with_suffix(".md").unlink()
    assert animatic.build(film).name == "animatic_v03.mp4"


def test_running_again_with_the_same_pictures_keeps_the_approval(film, monkeypatch, capsys):
    _film(film)
    monkeypatch.chdir(film)
    assert main(["animatic"]) == 0
    assert gates.gate_state(film, "animatic") == "unapproved"
    assert main(["approve", "animatic"]) == 0
    capsys.readouterr()
    assert main(["animatic", "--narration"]) == 0
    assert gates.gate_state(film, "animatic") == "approved" and not animatic.outdated(film)
    assert "nothing it covers has changed" in capsys.readouterr().out

    _png(film / "04_frames" / "S02_start.png", (0, 0, 200))
    assert gates.gate_state(film, "animatic") == "stale"
    main(["animatic"])
    assert gates.gate_state(film, "animatic") == "stale"  # new pictures need a new yes


def test_a_paid_shot_warns_until_the_sequence_is_approved(film, capsys):
    _film(film)
    build_prompts(film)

    def said():
        capsys.readouterr()
        fake = FakeVideo()
        run_shot(film, "S02", video=fake, dry_run=True, allow_unapproved=True)
        assert fake.calls == [] and spend_lines(film) == []
        return [x for x in capsys.readouterr().out.splitlines() if x.startswith("warn  animatic gate")]

    assert "no animatic yet" in said()[0]
    animatic.build(film)
    assert "not approved yet" in said()[0]
    gates.approve_gate(film, "animatic")
    assert said() == []
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    spec["shots"][2]["dur"] = "4s"
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    assert "the film changed since the approval" in said()[0]


def test_a_shot_with_no_length_is_named(film):
    _film(film, [{"id": "S01", "action": "A leaf falls."}])
    with pytest.raises(ProjectError, match='S01 has no "dur"'):
        animatic.build(film)


def test_an_animatic_the_film_has_moved_past_cannot_be_approved(film, monkeypatch, capsys):
    """The user watched the mp4: a picture or a length changed since would be approved unseen."""
    _film(film)
    monkeypatch.chdir(film)
    assert main(["animatic"]) == 0
    _png(film / "04_frames" / "S02_start.png", (0, 0, 200))
    assert main(["approve", "animatic"]) != 0
    assert "run `story-shorts animatic` again" in capsys.readouterr().err
    assert main(["animatic"]) == 0
    spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
    spec["shots"][2]["dur"] = "4s"
    (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    assert main(["approve", "animatic"]) != 0 and gates.gate_state(film, "animatic") == "unapproved"
    assert main(["animatic"]) == 0
    assert main(["approve", "animatic"]) == 0


def test_a_narration_line_is_placed_as_the_cut_places_it(film):
    """A line anchored to a beat of its shot starts so that its word is said there (narration_place)."""
    _film(film, [_shot("S01", route="blender", dur="3s", beats={"door": 2.0})])
    (film / "01_story").mkdir(exist_ok=True)
    lines = [{"id": "N1", "shot": "S01", "text": "Then it opens.", "anchor": {"beat": "door", "word": "opens"}}]
    (film / "01_story" / "narration.json").write_text(json.dumps({"lines": lines}), encoding="utf-8")
    assert animatic.plan(film)["narration"][0]["offset_s"] == 1.0  # two words before it, at 2 words a second


def test_a_line_placed_before_the_film_starts_with_it_and_is_heard(film, capsys):
    from story_shorts.cut import read_audio

    _film(film)
    (film / "01_story").mkdir(exist_ok=True)
    lines = [{"id": "N1", "shot": "S01", "text": "Early line.", "offset_s": -0.5}]
    (film / "01_story" / "narration.json").write_text(json.dumps({"lines": lines}), encoding="utf-8")
    tone = film / VO_DIR / "N1.wav"
    tone.parent.mkdir(parents=True, exist_ok=True)
    media._ffmpeg(["-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-ar", "24000", "-ac", "1", str(tone)])
    sound = read_audio(animatic.build(film))
    assert np.abs(sound[int(0.1 * media.SR):int(0.6 * media.SR)]).mean() > 0.01
    assert "narration N1: would start 0.50s before the film" in capsys.readouterr().out


def test_a_card_reads_a_variable_as_its_name(film):
    _film(film, [_shot("S01", action="{MIRA} opens the {SEA_CHEST}.")])
    clay.clay_paths(film, "S01").mp4.unlink()
    assert animatic.plan(film)["shots"][0]["card"] == "Mira opens the Sea Chest."


def test_status_says_when_the_animatic_no_longer_matches_the_film(film, monkeypatch, capsys):
    _film(film)
    monkeypatch.chdir(film)

    def status():
        capsys.readouterr()
        assert main(["status"]) == 0
        return next(x for x in capsys.readouterr().out.splitlines() if x.startswith("Animatic gate"))

    assert main(["animatic"]) == 0 and main(["approve", "animatic"]) == 0
    assert status() == "Animatic gate: approved"
    path = film / "05_prompts" / "shots.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"1s"', '"2s"'), encoding="utf-8")  # no picture changed
    assert status().startswith("Animatic gate: stale (the shots, their lengths or the narration changed after")
    assert main(["animatic"]) == 0
    _png(film / "04_frames" / "S02_start.png", (9, 9, 9))  # not approved yet, and approve would refuse it
    assert status().startswith("Animatic gate: stale (04_frames/S02_start.png changed after the animatic was made")
    assert "run `story-shorts animatic` again" in status()


def _colours(frames):
    """For each frame, which of the middle's B, G and R are on: enough to tell flat colours and a blend of two apart."""
    return np.array([_centre(f) for f in frames]) / 255


@pytest.mark.parametrize("edit", [
    {"from": {"shot": "S01", "start_s": 0.0, "end_s": 2.0}, "drop": [[0.5, 1.0]], "pingpong_s": 0.5},
    {"from": {"shot": "S01", "start_s": 0.5, "end_s": 2.0}, "reverse": True, "speed": 2, "hold_s": 0.5},
    {"from": {"shot": "S01", "start_s": 0.0, "end_s": 1.5}, "dissolve_s": 0.25},
])
def test_an_edit_only_shot_shows_the_frames_the_cut_shows(film, edit):
    from story_shorts.cut import build_cut

    _film(film, [_shot("S01", route="blender", dur="2s"), {"id": "S02", "edit": edit}])
    colours = ["red", "lime", "blue", "white"]  # half a second each
    make_color_clip(clay.clay_paths(film, "S01").mp4, colours, seconds=2.0)
    make_color_clip(film / "06_generations" / "S01_T01_360p.mp4", colours, seconds=2.0)
    (film / "05_prompts" / "S01.md").write_text(
        "# S01 · 2s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ |  |\n",
        encoding="utf-8")
    cut = _colours(_frames(build_cut(film, film / "07_edit" / "t.mp4", smooth=False)))
    shown = _colours(_frames(animatic.build(film)))
    assert len(shown) == len(cut)
    assert np.abs(shown - cut).max(axis=1).max() < 0.2


@pytest.mark.parametrize("edit, seconds", [({"speed": 2}, 1.0), ({"hold_s": 1.0}, 3.0), ({"drop": [[0.0, 0.5]]}, 1.5)])
def test_a_shot_with_its_own_take_is_re_timed_as_the_cut_re_times_it(film, edit, seconds):
    _film(film, [_shot("S01", route="blender", dur="2s", beats={"door": 1.5}, edit=edit)])
    (film / "01_story").mkdir(exist_ok=True)
    lines = [{"id": "N1", "shot": "S01", "text": "Open.", "anchor": {"beat": "door"}}]
    (film / "01_story" / "narration.json").write_text(json.dumps({"lines": lines}), encoding="utf-8")
    plan = animatic.plan(film)
    assert plan["shots"][0]["seconds"] == seconds
    heard = {"speed": 0.75, "hold_s": 1.5, "drop": 1.0}[next(iter(edit))]
    assert plan["narration"][0]["offset_s"] == pytest.approx(heard, abs=0.05)
    assert len(_frames(animatic.build(film))) == seconds * 24


def test_an_encoder_that_fails_is_said_in_words(film, monkeypatch):
    _film(film)
    monkeypatch.setattr(media, "encode_args", lambda *a, **k: ["ffmpeg", "-v", "error", "-no-such-option"])
    with pytest.raises(ProjectError, match="ffmpeg failed writing the animatic"):
        animatic.build(film)
