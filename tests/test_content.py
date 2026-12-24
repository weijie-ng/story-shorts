import json

import pytest

from conftest import PLUGIN
from story_shorts import model_docs
from story_shorts.init import init_project
from story_shorts.jobs import load_spec

SKILLS = PLUGIN / "skills"
JSON_FILES = ["02_references/refs.json", "04_frames/frames.json", "05_prompts/shots.json"]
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
    shots = load_spec(root, "05_prompts/shots.json")
    assert shots["shots"] == []
    assert shots["variables"]["RESTYLE"] == "Turn this grey clay into a paper-cut film."
    for name in ("brief", "script", "shot-list"):
        assert (root / "01_story" / f"{name}.md").read_text(encoding="utf-8").startswith("# ")
    assert "## States" in (root / "02_references/props/_template/prop.md").read_text(encoding="utf-8")
    # the art designer's sections that shots.json and refs.json read (RESTYLE, <LOC>_CLAY)
    assert "## Restyle sentence" in (root / "02_references/style/_template/style.md").read_text(encoding="utf-8")
    assert "## Clay materials" in (root / "02_references/locations/_template/location.md").read_text(encoding="utf-8")
    for kind in ("characters", "props", "locations", "style", "voice"):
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
    frames = json.loads((root / "04_frames/frames.json").read_text(encoding="utf-8"))
    assert [j["id"] for j in frames["jobs"]] == ["frame_S01_start", "frame_S01_end"]
    load_spec(root, "04_frames/frames.json")


def test_example_ships_no_shot_list():
    """The example ships S01's start and end frames but no 05_prompts/shots.json: a row there would default to the
    Blender route, which needs clay the example does not ship. Adding one means giving each row "route": "frames"."""
    example = PLUGIN / "src" / "story_shorts" / "templates" / "example"
    assert (example / "04_frames" / "frames.json").is_file()
    assert not (example / "05_prompts" / "shots.json").exists()


def test_omni_guide_720p():
    text = (SKILLS / "camera" / "references" / "google-flow-omni.md").read_text(encoding="utf-8")
    assert "the two `story-shorts` sends" in text and "1080p and 4K, both upscaled" in text  # Google's, not ours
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
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('image = "gemini-nano-banana-3"', 'image = "my-model"')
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


# --- the folder map (#4) ---

def _map_text(path_text):
    return path_text.replace("\r\n", "\n")


def test_film_claude_md_names_every_top_level_folder_init_creates(tmp_path):
    """The map cannot fall behind the template: a folder `init` makes must be in the film's CLAUDE.md."""
    root = tmp_path / "film"
    init_project(root, title="Blank", with_example=True)
    text = (root / "CLAUDE.md").read_text(encoding="utf-8")
    folders = sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    assert "02_references" in folders and "qc" in folders
    for name in folders:
        assert f"`{name}/`" in text, f"CLAUDE.md does not name the folder {name}/"


def test_film_claude_md_says_what_looks_unused_and_which_files_are_generated(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    text = (root / "CLAUDE.md").read_text(encoding="utf-8")
    for must in ("prompt-template.md", "brief.md", ".story-shorts/", "08_exports/", "qc/cuts/", "_template", "_old/",
                 "_raw/", "handoff.md", "tools/", "locations/", "--force", "shots.json",
                 "Never edit them by hand"):
        assert must in text, must
    assert "{{" not in text and "Blank: folder map" in text
    assert text.rstrip().endswith("Your own notes for Claude about this film go here.")  # the notes stay last


def test_folder_map_rows_name_an_owner_and_a_reader(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    rows = [l for l in (root / "CLAUDE.md").read_text(encoding="utf-8").splitlines() if l.startswith("| `")]
    assert len(rows) >= 14
    for row in rows:
        cells = [c.strip() for c in row.strip("|").split("|")]
        assert len(cells) == 5 and all(cells), row


def test_readme_has_the_same_folder_map():
    readme = _map_text((PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8"))
    template = _map_text((PLUGIN / "src/story_shorts/templates/project/CLAUDE.md").read_text(encoding="utf-8"))
    rows = [l.strip() for l in template.splitlines() if l.startswith("| `")]
    assert rows
    readme_rows = {l.strip() for l in readme.splitlines()}
    for row in rows:  # the whole row, so wording in any column cannot drift
        assert row in readme_rows, f"README folder map differs from CLAUDE.md in the row {row[:60]}"
    assert "init .`" in readme


def test_gitignore_keeps_env_and_the_spend_lock_but_not_the_spend_log(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    lines = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in lines and ".story-shorts/spend.lock" in lines
    assert not any("spend.jsonl" in l or l.strip() in (".story-shorts", ".story-shorts/") for l in lines)


def _read(rel):
    return model_docs.visible((PLUGIN / rel).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["layout", "art-designer", "camera", "editor"])
def test_every_crew_skill_and_agent_sends_tests_to_qc_and_scripts_to_tools(name):
    skill, agent = _read(f"skills/{name}/SKILL.md"), _read(f"agents/{name}.md")
    assert "never beside the work" in skill and "`tools/` at the film's root" in skill
    assert "`qc/<kind>/`" in agent and "- `qc/**`" in agent and "- `tools/**`" in agent


def test_the_qc_folder_names_are_fixed_words():
    text = "\n".join(_read(f"skills/{n}/SKILL.md") for n in ("layout", "art-designer", "camera", "editor"))
    for kind in ("standins", "clay", "locations", "references", "frames", "clips", "cuts"):
        assert f"`qc/{kind}/`" in text, kind
    assert "round number" in text
    assert "07_edit/still_" not in _read("skills/editor/references/ffmpeg.md")
    assert "06_generations/_frames" not in _read("skills/camera/SKILL.md")


def test_redo_an_image_with_force_in_camera_and_art_designer_skills():
    for name in ("camera", "art-designer"):
        text = _read(f"skills/{name}/SKILL.md")
        assert "`_old/`" in text and "--force" in text and "Never copy a file to a new name" in text
    for name in ("camera", "art-designer"):
        assert "story-shorts restore" in _read(f"skills/{name}/SKILL.md")
    assert "Every paid result that a re-run replaces is kept" in _read("skills/camera/SKILL.md")


def test_director_says_init_dot_shots_json_source_and_the_crew_may_write_qc():
    text = _read("skills/director/SKILL.md")
    assert "`story-shorts init .`" in text and "never from a parent folder" in text
    assert "Once `shots.json` exists it is the source" in text
    assert text.count("for its tests and `tools/**` for its scripts") == 4


def test_camera_skill_says_character_rules_reach_a_prompt_only_through_a_variable():
    assert "Character rules reach a prompt only through a variable" in _read("skills/camera/SKILL.md")


def test_one_file_name_for_a_state_sheet():
    standards = _read("skills/art-designer/references/STANDARDS.md")
    template = _read("src/story_shorts/templates/project/02_references/characters/_template/character.md")
    camera = _read("skills/camera/SKILL.md")
    designer = _read("skills/art-designer/SKILL.md")
    for text in (standards, template, camera, designer):
        assert "pose-sheet-coat-off.png" in text
    assert "pose-sheet-<state>.png" in standards and "pose-sheet-<state>.png" in designer
    assert "hat-off-sheet" not in template and "pose-sheet-bare" not in camera


def test_gitignore_keeps_the_cap_reservations_out_of_git_and_the_folder_maps_name_them(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    lines = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".story-shorts/reservations.json" in lines and ".story-shorts/reservations.json.tmp" in lines
    claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
    readme = (PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8")
    for text in (claude, readme):
        assert "reservations" in text and "by hand" in text


def test_the_folder_maps_say_which_file_is_the_source_of_the_words_and_who_reads_the_camera_plan():
    readme = (PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8")
    claude = _read("src/story_shorts/templates/project/CLAUDE.md")
    for text in (readme, claude):
        assert "narration.json` is the source of the spoken words" in text.replace("\r\n", "\n").replace("\n", " ")
    assert "no command reads it" in claude and "| `qc/` | 2 to 4, 6 to 13 |" in claude
    assert "cap's reservation files" in claude
    assert "source of the spoken words and `script.md` is your draft" in _read("skills/director/SKILL.md")
    assert "README's \"The film folder\"" not in _read("skills/director/SKILL.md")
    assert "changes that section's hash" not in _read("skills/director/SKILL.md")


def test_no_render_the_layout_skill_hands_over_lands_in_03_blender():
    """Tests and review renders go to qc/; only .blend files and the clay command's own output stay in 03_blender/."""
    text = _read("skills/layout/references/scripts.md") + _read("skills/layout/SKILL.md")
    assert "locations/review" not in text
    for line in text.splitlines():
        if ".png" in line and "03_blender" in line:
            assert "clay/frames" in line or "`story-shorts clay`" in line, line
    assert 'os.path.join(ROOT, "qc", "locations")' in text
    assert 'os.path.join(ROOT, "qc", "standins", f"{NAME}_front.png")' in text
    assert '"qc", "clay", shot' in text


def test_character_template_cannot_example_is_the_art_designers():
    template = _read("src/story_shorts/templates/project/02_references/characters/_template/character.md")
    cannot = template.split("## Cannot")[1].split("\n## ")[0]
    skill = _read("skills/art-designer/SKILL.md")
    example = "has no hands: holds nothing in them (for example, cannot hold a cup); it hugs things to its chest instead"
    assert f"- <e.g. {example}>" in cannot
    assert f'("{example}")' in skill
    assert "has no mouth" not in template and "carries with its hands" not in template


def _after_heading(text, heading):
    return text.split(heading + "\n", 1)[1].split("\n## ")[0]


def test_example_style_uses_the_art_designers_colour_sentence():
    skill = _read("skills/art-designer/SKILL.md")
    sentence = next(line.split("> ", 1)[1] for line in skill.splitlines()
                    if "> This colour-coded clay video" in line)
    expected = sentence.replace("<the locked style>", "a stylized 3D animated feature film")
    example = _read("src/story_shorts/templates/example/02_references/style/example_style.md")
    quoted = [ln[2:] for ln in _after_heading(example, "## Restyle sentence").splitlines() if ln.startswith("> ")]
    assert quoted == [expected]


def test_clay_materials_template_names_colours_and_places():
    template = _read("src/story_shorts/templates/project/02_references/locations/_template/location.md")
    assert "## Clay materials" in template
    assert "named by its shade or colour and place" in _after_heading(template, "## Clay materials")
    attic = _read("src/story_shorts/templates/example/02_references/locations/example_attic/location.md")
    paragraph = next(ln for ln in _after_heading(attic, "## Clay materials").splitlines() if ln.startswith("> "))
    assert "the blue box under the round window" in paragraph
    assert "darker grey" not in paragraph and "the pale grey slopes overhead" in paragraph
    assert paragraph.count(";") == 2  # still three elements


def test_no_file_claims_that_prompts_reads_the_template(tmp_path):
    import inspect
    import re

    import story_shorts.prompts

    root = tmp_path / "film"
    init_project(root, title="Blank")
    claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
    readme = (PLUGIN.parent.parent / "README.md").read_text(encoding="utf-8")
    for name, text in (("CLAUDE.md", claude), ("README.md", readme)):
        assert not re.search(r"story-shorts prompts`\s+reads it", text), name
        assert "(read by `story-shorts prompts`)" not in text, name
        assert "a guide for the camera; no command reads it" in text, name
    line = next(ln for ln in claude.splitlines() if "S01.md" in ln and "generated" in ln)
    assert "prompt-template.md" not in line and "generated from `shots.json`" in line
    assert "the fields of 05_prompts/prompt-template.md" not in inspect.getdoc(story_shorts.prompts)


def test_the_prompt_template_is_not_listed_as_looking_unused(tmp_path):
    root = tmp_path / "film"
    init_project(root, title="Blank")
    claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
    readme = (PLUGIN.parent.parent / "README.md").read_text(encoding="utf-8")
    assert "prompt-template.md" not in claude.split("## Looks unused, is needed", 1)[1]
    assert "prompt-template.md" not in readme.split("Some files look unused and are needed:", 1)[1].split("\n\n", 1)[0]
    for name, text in (("CLAUDE.md", claude), ("README.md", readme)):
        row = next(ln for ln in text.splitlines() if ln.startswith("| `05_prompts/`"))
        assert "`prompt-template.md` (a guide for the camera; no command reads it)" in row, name


def test_the_prompt_template_labels_the_blender_form_and_has_a_frames_form():
    path = PLUGIN / "src" / "story_shorts" / "templates" / "project" / "05_prompts" / "prompt-template.md"
    text = path.read_text(encoding="utf-8")
    (frames,) = [ln for ln in text.splitlines() if ln.startswith("This is the `blender` form.")]
    assert "A `frames` shot's camera field has no `{RESTYLE}`" in frames
    assert frames.endswith("One continuous shot, no jump cuts.`")
    assert text.count("{RESTYLE}") == 2  # the blender block, and the sentence that says a frames shot has none


def test_the_prompt_template_thought_row_matches_narration_styles():
    import re

    template = (PLUGIN / "src" / "story_shorts" / "templates" / "project" / "05_prompts" / "prompt-template.md")
    template = template.read_text(encoding="utf-8").replace("<her>", "her")
    styles = (PLUGIN / "skills" / "director" / "references" / "narration-styles.md").read_text(encoding="utf-8")
    (form,) = re.findall(r"VOICE: (<Character>'s inner voice is heard as a voice-over while her mouth stays closed\. "
                         r"<Character> thinks: <line>)", styles)
    assert form in template
    assert "Their mouth stays closed" not in template
    script = (PLUGIN / "src" / "story_shorts" / "templates" / "project" / "01_story" / "script.md")
    assert "inner voice is heard as a voice-over while her mouth stays closed" in script.read_text(encoding="utf-8")


def test_the_prompt_template_is_a_pointer():
    import re

    path = PLUGIN / "src" / "story_shorts" / "templates" / "project" / "05_prompts" / "prompt-template.md"
    text = path.read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 30
    assert "## VOICE" in text and "## Edits" in text
    assert "omni-prompting.md" in text and "story-shorts:camera" in text
    fields = ["SHOT & CAMERA", "STYLE", "LIGHTING", "LOCATION", "ACTION", "VOICE", "SOUND", "ON-SCREEN TEXT"]
    at = [text.index(f + ":") for f in fields]
    assert at == sorted(at)
    for row in ("`DLG`", "`THOUGHT`", "`SOUND`", "`VO`"):
        assert row in text, row
    assert "says: <line>" in text and "thinks: <line>" in text and '"<line>"' not in text
    assert "No dialogue, no voice-over." in text
    assert "outside the quotes" not in text
    assert re.search(r"guide for the camera; no command reads", text)


# --- HappyWan on OpenRouter (issue #48) ---------------------------------------------------------

def _readme():
    return model_docs.visible((PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8"))


def test_camera_stage_11_has_a_happywan_paragraph():
    text = _read("skills/camera/SKILL.md")
    assert "When the film's video model is HappyWan" in text
    para = text.split("When the film's video model is HappyWan", 1)[1].split("\n\n", 1)[0]
    for word in ("480p", "--res 720p", "`frames`", "`attach`", "Image 1", "2 to 45 s", "Omni"):
        assert word in para, word
    assert "1080p" not in text
    assert "sends its frames only" in para and "left out" not in para.split("sends its frames only")[0]
    refusals = text.split("### `story-shorts shot` refusals", 1)[1].split("\n### ", 1)[0]
    assert "HappyWan" not in refusals  # frames plus references on HappyWan is a run-time note, not a refusal
    for word in ("background", "Monitor", "--recover", "\"chain\"", "3 to 15 s"):
        assert word in para, word


def test_director_names_the_happywan_price_and_probe():
    text = _read("skills/director/SKILL.md")
    assert "HappyWan" in text and "US$0.05 per second at 480p and US$0.10 at 720p" in text
    assert "Prime US$0.068 per second at 480p and US$0.14 at 720p" in text
    assert "a 2 s clip at 480p, about US$0.10, or US$0.14 on Prime" in text and "`--route NAME`" in text


def test_readme_cost_section_covers_happywan():
    text = _readme()
    cost = text.split("## What it costs", 1)[1].split("\n## ", 1)[0]
    for word in ("makes Omni video at 360p or 720p", "alibaba/happywan", "480p", "OPENROUTER_API_KEY",
                 "Zero Data Retention", "not in the spend log"):
        assert word in cost, word
    assert "a 2 s clip at 480p, about US$0.10" in text


def test_template_toml_names_happywan():
    toml = (PLUGIN / "src/story_shorts/templates/project/story-shorts.toml").read_text(encoding="utf-8")
    assert "alibaba/happywan-prime" in toml and "needs\n# its own key in .env" in toml
