"""The one table of images made for review only, and the filter at every point that hands images to a video model."""
import json

import pytest
from fakes import FakeVideo
from helpers_group import build_group_film
from test_shot import _blender_film, _fake_clay, _png, _shot, build_film, happywan_film

from story_shorts import video_inputs
from story_shorts.project import ProjectError
from story_shorts.prompts import build_prompts
from story_shorts.shot import run_shot

ROWS = [pytest.param(row, id=row.sample) for row in video_inputs.REVIEW_ONLY]


@pytest.mark.parametrize("name", ["style/colour-script/cold-night", "02_references/style/colour-script/cold-night.png",
                                  "02_references\\style\\colour-script\\cold-night.png",
                                  "./02_references/style/colour-script/cold-night"])
def test_classify_reads_every_form_a_name_comes_in(name):
    assert video_inputs.classify(name)[0] == "review"


@pytest.mark.parametrize("name", ["characters/hero/character-sheet", "02_references/props/hat/hero.png", "style/style-frame",
                                  "style/scale-lineup", "hero", "04_frames/S01_start.png"])
def test_classify_lets_characters_props_and_frames_through(name):
    assert video_inputs.classify(name) is None


def test_a_set_reference_is_a_set_and_its_colour_keys_are_review_only():
    assert video_inputs.classify("locations/attic/view")[0] == "set"
    assert video_inputs.classify("02_references/locations/attic/view.png")[0] == "set"
    assert video_inputs.classify("locations/attic/color-keys")[0] == "review"


@pytest.mark.parametrize("row", ROWS)
def test_every_row_matches_its_own_sample_in_every_form(row):
    for form in (row.sample, f"02_references/{row.sample}.png", f"02_references/{row.sample}"):
        found = video_inputs.classify(form)
        assert found and found[0] == "review" and found[1] == row.reason, form


def test_split_keeps_order_and_separates_sets_from_review():
    names = ["props/a", "locations/x/view", "style/colour-script/k", "characters/c/sheet"]
    assert video_inputs.split(names) == (["props/a", "characters/c/sheet"], ["locations/x/view"],
                                         [("style/colour-script/k", video_inputs.REVIEW_ONLY[0].reason)])
    assert video_inputs.split(names, keep_sets=True)[0] == ["props/a", "locations/x/view", "characters/c/sheet"]


def test_guard_refuses_a_review_only_image_and_ignores_a_clip(film):
    video_inputs.guard(film, [film / "02_references" / "hero.png", film / "03_blender" / "shots" / "S01_clay.mp4"])
    with pytest.raises(ProjectError, match="not sent to a video model"):
        video_inputs.guard(film, [film / "qc" / "clips" / "S01_T01.png"])


# ---------------------------------------------------------------- every route, every row

def _sent(call) -> list:
    return [str(p).replace("\\", "/") for p in call.get("images", call.get("refs", []))]


def _hero_and(root, sample):
    _png(root / "02_references" / f"{sample}.png")


@pytest.mark.ffmpeg
@pytest.mark.parametrize("row", ROWS)
def test_a_clay_restyle_never_sends_a_review_only_image(film, row, capsys):
    _blender_film(film, attach=["characters/hero/character-sheet", row.sample])
    _fake_clay(film)
    fake = FakeVideo(seconds=5.0)
    assert run_shot(film, "S04", video=fake) == ["T01"]
    (call,) = fake.calls
    assert [p.name for p in call["refs"]] == ["character-sheet.png"]
    assert f"note: S04 never sends an image made for review, so these are left out: {row.sample}" in capsys.readouterr().out.replace("02_references/", "")


@pytest.mark.ffmpeg
@pytest.mark.parametrize("row", ROWS)
@pytest.mark.parametrize("model", ["omni", "alibaba/happywan"])
def test_a_reference_shot_never_sends_a_review_only_image(film, row, model):
    if model != "omni":
        happywan_film(film, model)
    build_film(film, shots=[_shot("S01", attach=["hero", row.sample])], extra_frames=())
    _hero_and(film, row.sample)
    build_prompts(film)
    fake = FakeVideo()
    assert run_shot(film, "S01", video=fake) == ["T01"]
    assert _sent(fake.calls[0]) == [str(film / "02_references" / "hero.png").replace("\\", "/")]


@pytest.mark.ffmpeg
@pytest.mark.parametrize("row", ROWS)
@pytest.mark.parametrize("model", ["omni", "alibaba/happywan"])
def test_a_frames_shot_never_sends_a_review_only_image(film, row, model):
    if model != "omni":
        happywan_film(film, model)
    build_film(film, shots=[_shot("S01", mode="F2V", frames=["S01_start", "S01_end"], attach=["hero", row.sample])],
               extra_frames=("S01_start", "S01_end"))
    _hero_and(film, row.sample)
    build_prompts(film)
    fake = FakeVideo()
    assert run_shot(film, "S01", video=fake) == ["T01"]
    assert not [p for p in _sent(fake.calls[0]) if "02_references" in p and not p.endswith("/hero.png")]
    assert not [p for p in _sent(fake.calls[0]) if "/qc/" in p or "/03_blender/" in p]


def _group_with(root, sample, **kw):
    build_group_film(root, **kw)
    path = root / "05_prompts" / "shots.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    spec["shots"][0]["attach"].append(sample)
    path.write_text(json.dumps(spec), encoding="utf-8")
    _hero_and(root, sample)
    build_prompts(root)


@pytest.mark.ffmpeg
@pytest.mark.parametrize("row", ROWS)
def test_a_group_and_a_lone_retake_in_it_never_send_a_review_only_image(film, row):
    from helpers_group import CutVideo

    from story_shorts import group_take

    _group_with(film, row.sample)
    fake = CutVideo([(7, "white"), (5, "gray"), (5, "black")])
    group_take.run_group(film, "G01", video=fake, check=False)
    assert _sent(fake.calls[0]) == [str(film / "02_references" / "hero.png").replace("\\", "/")]
    one = FakeVideo()
    assert run_shot(film, "S02", alone=True, with_refs=True, video=one, check=False) == ["T02"]
    assert _sent(one.calls[0]) == [str(film / "02_references" / "hero.png").replace("\\", "/")]


@pytest.mark.parametrize("row", ROWS)
def test_a_reference_shot_with_only_a_review_only_image_has_nothing_to_send(film, row):
    build_film(film, shots=[_shot("S01", attach=[row.sample])], extra_frames=())
    _hero_and(film, row.sample)
    build_prompts(film)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="no reference images to send"):
        run_shot(film, "S01", video=fake, dry_run=True)
    assert fake.calls == []


def test_the_cap_is_judged_after_review_only_images_are_left_out(film):
    names = [f"characters/c{i}/sheet" for i in range(6)]
    build_film(film, shots=[_shot("S01", attach=names + ["style/colour-script/k"])], extra_frames=())
    for n in names + ["style/colour-script/k"]:
        _png(film / "02_references" / f"{n}.png")
    build_prompts(film)
    assert run_shot(film, "S01", video=FakeVideo(), dry_run=True) == []


def test_every_video_call_site_runs_the_guard_just_before_the_call():
    """A new route that calls a video backend must guard the images it sends, or declare why it sends none."""
    import re
    from pathlib import Path

    import story_shorts

    NO_IMAGES = {("doctor.py", "restyle probe")}  # the probe's only input is a synthetic clip
    call = re.compile(r"\bvideo\.(generate|edit)\(")
    src = Path(story_shorts.__file__).parent
    seen = 0
    for path in sorted(src.glob("*.py")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if call.search(line) and "def " not in line:
                seen += 1
                before = "\n".join(lines[max(0, i - 3):i])
                if "synthetic" in line or "Restyle as a flat paper cut-out" in line:
                    assert (path.name, "restyle probe") in NO_IMAGES
                    continue
                assert "video_inputs.guard(" in before, f"{path.name}:{i + 1} sends images to a video model with no guard"
    assert seen >= 6


def test_the_colour_key_locations_the_look_code_writes_are_review_only(tmp_path):
    from story_shorts import look_light

    assert video_inputs.classify_path(tmp_path, tmp_path / look_light.COLOUR_KEY_DIR / "warm-attic.png")
    assert video_inputs.classify_path(tmp_path, tmp_path / "02_references/locations/attic" / look_light.COLOUR_KEYS_IMAGE)
