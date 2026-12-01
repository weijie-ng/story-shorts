import json

import pytest

from conftest import PLUGIN
from story_shorts.init import init_project
from story_shorts.jobs import load_spec

SKILLS = PLUGIN / "skills"
JSON_FILES = ["02_references/refs.json", "03_frames/frames.json", "04_prompts/shots.json"]
STYLE_MD = ("## Locked style\n> A flat paper-cut look.\n\n## Motion feel\n> Gentle.\n\n"
            "## Restyle sentence\n> Turn this grey clay into a paper-cut film.\n")


def test_template_json_files_load(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    style = root / "02_references" / "style" / "style.md"
    style.write_text(STYLE_MD, encoding="utf-8")  # the art designer writes this first
    for rel in JSON_FILES:
        assert (root / rel).exists(), rel
    for rel in JSON_FILES[:2]:
        spec = load_spec(root, rel)
        assert spec["jobs"] == []
        assert spec["style_suffix"] == "A flat paper-cut look."
    assert not (root / "01_story/panels.json").exists()
    shots = load_spec(root, "04_prompts/shots.json")
    assert shots["shots"] == []
    assert shots["variables"]["RESTYLE"] == "Turn this grey clay into a paper-cut film."
    for name in ("brief", "script", "shot-list"):
        assert (root / "01_story" / f"{name}.md").read_text(encoding="utf-8").startswith("# ")
    assert "## States" in (root / "02_references/props/_template/prop.md").read_text(encoding="utf-8")
    # the art designer's sections that shots.json and refs.json read (RESTYLE, <LOC>_CLAY)
    assert "## Restyle sentence" in (root / "02_references/style/_template/style.md").read_text(encoding="utf-8")
    assert "## Clay materials" in (root / "02_references/settings/_template/location.md").read_text(encoding="utf-8")
    for kind in ("characters", "props", "settings", "style", "voice"):
        assert (root / "02_references" / kind / "_template").is_dir()


def test_brief_has_no_publish_date(tmp_path):
    """Nothing reads a publish date, so the brief must not ask the user for one (#3)."""
    root = tmp_path / "film"
    init_project(root, title="Blank")
    brief = (root / "01_story" / "brief.md").read_text(encoding="utf-8")
    assert "publish date" not in brief.lower()


def test_with_example(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Demo", with_example=True)
    assert (root / "02_references/characters/example_mira/portrait.png").is_file()
    assert not (root / "01_story/example_beatboard.png").exists() and not (root / "01_story/panels.json").exists()
    refs = json.loads((root / "02_references/refs.json").read_text(encoding="utf-8"))
    assert any(j["id"] == "char_mira_hero" for j in refs["jobs"])
    frames = json.loads((root / "03_frames/frames.json").read_text(encoding="utf-8"))
    assert [j["id"] for j in frames["jobs"]] == ["frame_S01_start", "frame_S01_end"]
    load_spec(root, "03_frames/frames.json")


def test_example_ships_no_shot_list():
    """The example ships S01's start and end frames but no 04_prompts/shots.json: a row there would default to the
    Blender route, which needs clay the example does not ship. Adding one means giving each row "route": "frames"."""
    example = PLUGIN / "src" / "story_shorts" / "templates" / "example"
    assert (example / "03_frames" / "frames.json").is_file()
    assert not (example / "04_prompts" / "shots.json").exists()


def test_omni_guide_720p():
    text = (SKILLS / "camera" / "references" / "google-flow-omni.md").read_text(encoding="utf-8")
    assert "1080p" not in text
    assert "720p" in text
    assert "360p tests" in text


def test_standards_has_framing_sets():
    text = (SKILLS / "art-designer" / "references" / "STANDARDS.md").read_text(encoding="utf-8")
    assert "## Reference sets per framing" in text
    assert "## Prop state images" in text
    assert "character sheet" in text.lower() and "scale line-up" in text.lower()


@pytest.mark.parametrize("name", ["story-structure", "narration-styles", "visual-styles", "award-winning-shorts"])
def test_story_guides_present(name):
    assert (SKILLS / "director" / "references" / f"{name}.md").read_text(encoding="utf-8").startswith("#")


def test_blank_project_asks_for_the_style_first(tmp_path, monkeypatch, capsys):
    from story_shorts.cli import main

    root = tmp_path / "film"
    init_project(root, title="Blank")
    monkeypatch.chdir(root)
    assert main(["prompts"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:") and "copy 02_references/style/_template/style.md to 02_references/style/style.md" in err
    assert "Locked style section" in err and "Traceback" not in err


class _Recorder:
    """An ImageBackend that records the model and size of each call."""

    def __init__(self):
        self.calls = []

    def generate(self, model, refs, prompt, aspect, size):
        import io

        from PIL import Image

        self.calls.append((model, size))
        buf = io.BytesIO()
        Image.new("RGB", (90, 160)).save(buf, "PNG")
        return buf.getvalue(), 0.13


@pytest.mark.parametrize("example", [False, True])
@pytest.mark.parametrize("rel", JSON_FILES[:2])
def test_story_shorts_toml_picks_the_image_model_and_size(tmp_path, example, rel):
    from story_shorts.jobs import run_jobs

    root = tmp_path / "film"
    init_project(root, title="Demo", with_example=example)
    (root / "02_references" / "style" / "style.md").write_text(STYLE_MD, encoding="utf-8")
    cfg = root / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('image = "gemini-nano-banana-2.1"', 'image = "my-model"')
                   .replace('image_size = "2K"', 'image_size = "1K"'), encoding="utf-8")
    data = json.loads((root / rel).read_text(encoding="utf-8"))
    data["jobs"] = [{"id": "x", "out": "out/x.png", "aspect": "9:16", "prompt": "a test image"}]
    (root / rel).write_text(json.dumps(data), encoding="utf-8")
    rec = _Recorder()
    run_jobs(root, rel, backend=rec)
    assert rec.calls == [("my-model", "1K")]


def test_character_template_has_cannot_and_head_turn(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    text = (root / "02_references/characters/_template/character.md").read_text(encoding="utf-8")
    assert "## Cannot" in text
    assert "head turns" in text.split("## Moving")[1].split("## ")[0]


def test_brief_and_character_templates_hold_sizes_and_user_notes(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    brief = (root / "01_story/brief.md").read_text(encoding="utf-8")
    assert "| Name | Role | Size (cm, or against something real) |" in brief
    text = (root / "02_references/characters/_template/character.md").read_text(encoding="utf-8")
    assert "## User notes" in text
    assert "one block per state sheet" in text.lower()
    # a state block must not be a heading of its own: standin.proportions stops at the next heading
    assert "## Proportions" in text and text.count("## Proportions") == 1
