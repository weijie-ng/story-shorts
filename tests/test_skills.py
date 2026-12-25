"""The crew skills: frontmatter, commands, links, length."""
import argparse
import json
import re
from pathlib import Path

import pytest

from conftest import PLUGIN, VENDORED_PREFIXES
from story_shorts import cli, model_docs
from story_shorts.clay_values import PALETTE, check_spec, is_colour_film, luma
from story_shorts.prompts import FIELDS
from story_shorts.status import STAGES

SKILLS = PLUGIN / "skills"
NAMES = ["director", "art-designer", "camera", "layout", "editor", "reviewer"]
CREW = ["art-designer", "camera", "layout", "editor", "reviewer"]
BANNED = ["Task tool", "spawn_agent", "subagent_type", "TodoWrite", "AskUserQuestion", "Bash tool"]
# a skill's own references/ (or a sibling skill's), never a project path such as 02_references/
LINK = re.compile(r"(?<![\w/.-])(?:\.\./[\w-]+/)?references/[\w/-]+\.(?:md|json|png|txt)")
COMMAND = re.compile(r"(?<![\w-])story-shorts\s+([A-Za-z][\w-]*)(.*)")


def skill_md(name: str) -> str:
    return model_docs.visible((SKILLS / name / "SKILL.md").read_text(encoding="utf-8"))


def all_docs() -> dict:
    """Every Markdown file our own skills ship: path -> text. The scenario-blender-* skills (scenario-labs/skills)
    and the blender-* skills (EL4CTEO/blender-skills) are vendored unchanged (both MIT), so our flag and link
    rules do not apply to them."""
    docs = {
        p: p.read_text(encoding="utf-8")
        for p in sorted(SKILLS.rglob("*.md"))
        if not p.relative_to(SKILLS).parts[0].startswith(VENDORED_PREFIXES)
    }
    return docs


def frontmatter(text: str) -> dict:
    lines = text.split("\n")
    assert lines[0] == "---", "SKILL.md must start with a --- frontmatter block"
    end = lines.index("---", 1)
    out = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        assert sep, f"bad frontmatter line {line!r}"
        out[key.strip()] = value.strip()
    return out


def code_spans(text: str) -> list:
    """Every fenced code block line and every inline `code` span."""
    spans = []
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        spans += block.splitlines()
    spans += re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
    return spans


def commands(text: str) -> list:
    """(command, rest of the span) for every `story-shorts <word> ...` inside backticks."""
    return [m.groups() for span in code_spans(text) for m in COMMAND.finditer(span)]


@pytest.mark.parametrize("name", NAMES)
def test_frontmatter_matches_folder(name):
    meta = frontmatter(skill_md(name))
    assert meta["name"] == name
    desc = meta["description"]
    assert 1 <= len(desc) <= 1024
    # a plain YAML scalar: harnesses parse this block as YAML
    assert ": " not in desc and " #" not in desc and desc[0] not in "!&*-?{}[]|>'\"%@`#,"


def test_no_placeholders():
    for name in NAMES:
        assert "Placeholder" not in skill_md(name), name


def test_no_harness_tool_names():
    all_skill_text = "\n".join(all_docs().values())
    for w in BANNED:
        assert w not in all_skill_text, w


def test_commands_exist():
    found = []
    for path, text in all_docs().items():
        for cmd, _ in commands(text):
            found.append(cmd)
            assert cmd in cli.SUBCOMMANDS, f"{path.name}: `story-shorts {cmd}` is not a command"
    assert len(found) > 20  # the skills really do name the commands


def _own_flags(cmd: str, rest: str) -> list[str]:
    """The flags a command's own parser must know: for `blender`, what follows ` -- ` goes to the script."""
    if cmd == "blender":
        rest = rest.split(" -- ", 1)[0]
    return re.findall(r"(?<![\w-])(--[a-z][\w-]*)", rest)


def test_own_flags_stop_at_the_script_arguments():
    assert _own_flags("blender", "run skill:blender-asset-qa/qa_check.py f.blend -- --json --no-such-flag") == []
    assert _own_flags("clay", "S01 --bogus") == ["--bogus"]


def _flags_of(parser) -> set:
    """The flags a parser and its own subcommands know (`take answer --flag`)."""
    known = set(parser._option_string_actions)
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for p in action.choices.values():
                known |= _flags_of(p)
    return known


def test_command_flags_exist():
    parser, _ = cli._build_parser()
    sub = next(a for a in parser._actions if a.dest == "command")
    for path, text in all_docs().items():
        for cmd, rest in commands(text):
            if cmd not in sub.choices:
                continue
            known = _flags_of(sub.choices[cmd])
            for flag in _own_flags(cmd, rest):
                assert flag in known, f"{path.name}: `story-shorts {cmd}` has no {flag}"


def test_bare_flags_exist():
    """A backticked span with no `story-shorts <cmd>` in it (`--plain`, `--only P5 --force`) may only name
    flags that some subcommand, or the top-level parser, really has."""
    parser, _ = cli._build_parser()
    known = _flags_of(parser)
    for path, text in all_docs().items():
        for span in code_spans(text):
            if COMMAND.search(span):
                continue  # checked per command by test_command_flags_exist
            for flag in re.findall(r"(?<![\w-])(--[a-z][\w-]*)", span):
                assert flag in known, f"{path.parent.name}/{path.name}: `{span}` names {flag}, which no command has"


def test_reference_links_exist():
    for name in NAMES:
        folder = SKILLS / name
        for link in LINK.findall(skill_md(name)):
            assert (folder / link).resolve().is_file(), f"{name}: {link} not found"


def test_every_reference_is_linked():
    for name in NAMES:
        text = skill_md(name)
        refs = SKILLS / name / "references"
        for f in sorted(refs.glob("*")) if refs.is_dir() else []:
            assert f"references/{f.name}" in text, f"{name} never links references/{f.name}"


def test_length_limit():
    for name in NAMES:
        assert len(skill_md(name).splitlines()) <= 500, name


def test_director_has_every_stage():
    text = skill_md("director")
    for n, stage in STAGES:
        assert re.search(rf"^\| {n} \| {re.escape(stage)}\b", text, re.M), f"stage {n} {stage} missing"


def test_director_names_the_crew():
    director = skill_md("director")
    for name in CREW:
        assert f"`story-shorts:{name}`" in director, name


def test_no_upscale_past_720p():
    # SKILL.md files; award-winning-shorts.md describes another film's Veo pipeline, not Omni
    for name in NAMES:
        assert "1080p" not in skill_md(name) and "upscale to" not in skill_md(name), name


def test_director_has_route_pilot_and_route_change_rule():
    text = skill_md("director")
    assert "Route pilot" in text and "hardest `blender` shot" in text
    assert "A film with no `blender` shot has no pilot" in text
    assert "When to leave the route" in text and '"route": "frames"' in text
    assert "(medium or high)" in text
    assert "Leave the route when it does not hold" in skill_md("camera")
    assert "route pilot" in skill_md("camera")
    assert "only the view cameras (C1, C2, ...)" in skill_md("art-designer")
    assert len(STAGES) == 14  # the pilot is a sub-step: the stage table keeps its rows


def test_layout_blockouts_only_where_a_blender_shot_uses_them():
    text = skill_md("layout")
    assert "One blockout per location that a `blender` shot uses" in text
    assert "One blockout per location:" not in text
    assert "only the view cameras (C1, C2, ...)" in text


def test_omni_guide_states_its_basis():
    text = (SKILLS / "camera" / "references" / "google-flow-omni.md").read_text(encoding="utf-8")
    assert "Field results (December 2026" in text
    assert "not yet measured" in text and "Files API" in text


def section(text: str, heading: str) -> str:
    """The text under one `## heading`, up to the next `## `."""
    m = re.search(rf"^#{{2,3}} {re.escape(heading)}.*?\n(.*?)(?=^#{{2,3}} |\Z)", text, re.S | re.M)
    assert m, f"no section {heading!r}"
    return m.group(1)


def test_reviewer_checks_pose_and_possible_action():
    """A head that disagrees with its body, or an action the design cannot do, is a must-fix in the frame
    checklist, the clay checks and the takes review."""
    text = skill_md("reviewer")
    for heading in ("Clay (stage 9)", "Takes (stage 11)", "The frame checklist (`frames` shots)"):
        part = section(text, heading)
        assert "**Pose:**" in part, heading
        assert "**Possible:**" in part, heading
        assert "## Cannot" in part and "## Moving" in part, heading
        assert "must-fix" in part, heading
    assert "about 45 degrees" in text and "you say you used the default" in text


def test_reviewer_measures_sizes_and_never_contradicts_its_numbers():
    part = section(skill_md("reviewer"), "The frame checklist (`frames` shots)")
    assert "measured ratio" in part.lower() and "expected ratio" in part.lower()
    assert "story-shorts check-frame" in part and "--grid" in part and "--box" in part
    assert "numbers table" in part
    assert "ore than 10 %" in part and "never contradict" in part


def test_reviewer_safe_zones_are_a_should_fix():
    text = skill_md("reviewer")
    for heading in ("Clay (stage 9)", "The frame checklist (`frames` shots)"):
        part = section(text, heading)
        assert "estimates" in part and "should-fix" in part, heading
        assert "story-structure.md" in part, heading
        assert "never grounds for a must-fix" in part, heading


def test_camera_checks_cannot_and_attaches_the_line_up():
    text = skill_md("camera")
    assert text.count("## Cannot") >= 3  # stages 5, 9 and 10
    stage9 = section(text, "Stage 9: start and end frames (`frames` shots only, paid)")
    assert "height_cm" in stage9 and "size chart only" in stage9 and "last reference" in stage9


def test_camera_never_attaches_an_image_made_for_review_only():
    text = _flat(skill_md("camera"))
    assert "**Never an image made for review only.**" in text
    for name in ("`style/colour-script/<key>.png`", "`color-keys.png`", "the style guide", "`qc/`", "`03_blender/`"):
        assert name in text, name
    assert "`story-shorts shot` leaves one out of the call, with a note" in text
    assert "`story-shorts prompts` warns when a shot's or a group's `attach` lists it" in text


def test_director_rechecks_the_script_against_cannot():
    text = skill_md("director")
    assert "## Cannot" in section(text, "6 References")
    assert "body" in section(text, "3 Script") and "body" in section(text, "5 Shot list, routes and transitions")


def test_art_designer_writes_cannot_and_head_turn():
    text = skill_md("art-designer")
    assert "`## Cannot`" in text and "head turns" in text


def test_director_asks_sizes_at_stage_1_and_gets_three_yeses_at_stage_6():
    text = skill_md("director")
    stage1 = section(text, "1 Brief and the film's shape")
    assert "Size" in stage1 and "miniature" in stage1 and "ask" in stage1
    stage6 = section(text, "6 References")
    assert "scale line-up" in stage6 and "pose sheet" in stage6
    assert "## Moving" in stage6 and "## Cannot" in stage6 and "alternate-state" in stage6
    assert "## User notes" in text and "word for word" in text
    row6 = next(line for line in text.splitlines() if line.startswith("| 6 | References"))
    assert "line-up" in row6 and "pose" in row6 and "fullbody" in row6
    assert "fullbody" in stage6 and "only image" in stage6


def test_director_stage_8_needs_the_end_of_range_render():
    stage8 = section(skill_md("director"), "8 Stand-ins")
    assert "end of its range" in stage8 and "## Moving" in stage8


def test_layout_says_what_check_standin_does_not_check():
    text = skill_md("layout")
    assert "standing pose only" in text and "end of its range" in text


def test_art_designer_takes_sizes_from_the_brief_and_keeps_user_notes():
    text = skill_md("art-designer")
    order = section(text, "Order")
    assert "never choose" in order and "brief" in order and "Size" in order
    assert "key prop" in order and "blank" in order and "stops" in order
    assert "## User notes" in order and "answers" in order
    assert "scale line-up" in order and "pose sheet" in order
    # the line-up needs fullbody.png, so fullbody is the one image made before it
    assert "only image" in order and "fullbody" in order


def test_reviewer_measures_pose_and_state_sheets_and_compares_notes():
    text = skill_md("reviewer")
    part = section(text, "References (stage 6)")
    assert "## Proportions" in part and "## Moving" in part and "table" in part
    assert "## User notes" in part and "outside a limit" in part
    assert "end of its range" in section(text, "Stand-ins (stage 8)")


def test_check_frame_is_named_by_camera_and_director():
    stage9 = section(skill_md("camera"), "Stage 9: start and end frames (`frames` shots only, paid)")
    assert "story-shorts check-frame" in stage9
    assert "story-shorts check-frame" in skill_md("director")


def _scripts_md() -> str:
    return (SKILLS / "layout" / "references" / "scripts.md").read_text(encoding="utf-8")


def test_set_template_builds_only_view_cameras():
    """A frames shot's camera (labelled with its shot id) is a note: a full blockout skips it, and a single-camera
    blockout builds it only when it is listed."""
    build = _scripts_md().split("## Set gate")[0]
    assert "VIEW_CAMERA.match(c[\"label\"])" in build and "c[\"label\"] in ONLY" in build
    assert "a single-camera blockout builds it when it is listed" in skill_md("layout")
    layout = skill_md("layout")
    assert "each plan camera" not in layout and "Put the plan's cameras in it" not in layout
    assert "plan cameras that" not in layout
    assert "view cameras (C1, C2" in layout
    assert "plan cameras that" not in skill_md("director") and "plan cameras that" not in skill_md("art-designer")


def test_layout_review_renders_go_under_qc():
    """The templates write review renders where the skill says: qc/<kind>/, never 03_blender/."""
    text = _scripts_md()
    assert '"qc", "locations"' in text and '"qc", "standins"' in text and '"qc", "clay"' in text
    assert '"03_blender", "locations", "review"' not in text
    assert '"03_blender", "standins", f"{NAME}_front.png"' not in text
    layout = skill_md("layout")
    for old in ("03_blender/standins/<name>_<part>.png", "03_blender/standins/<name>_front.png",
                "03_blender/standins/<prop>_front.png"):
        assert old not in layout


def _paragraph(text: str, start: str) -> str:
    """The paragraph that begins with `start` (a bold lead-in), up to the next blank line."""
    i = text.index(start)
    j = text.find("\n\n", i)
    return text[i:j if j != -1 else len(text)]


def test_route_change_lists_every_step():
    """The route-change paragraph holds each step; the reviewer's opening names its review file."""
    para = _paragraph(skill_md("camera"), "**Leave the route when it does not hold.**")
    steps = {
        "route and mode": '(1) in `shots.json` set `"route": "frames"`',
        "mode or chain": '`"mode"` (`F2V`, or `"chain": true`)',
        "frames key": '`"frames"`',
        "frame jobs": "(2) add the start (and end) frame jobs to `04_frames/frames.json`",
        "no restyle opening": "no `{RESTYLE}` opening",
        "clay variable": "{<LOC>_CLAY}",
        "grey tie-lines": "The light grey ... is ...",
        "colour tie-lines": "The red ... is ...",
        "prompts": "(4) run `story-shorts prompts`",
        "to the director": "report the new prompt to the director, who shows it to the user and gets the user's yes",
        "frames made": "(5) stage 9 makes and approves the start (and end) frames",
        "logged": "Log it under `## Decisions`",
    }
    for what, need in steps.items():
        assert need in para, what
    assert "that the reviewer confirms" in para
    director = _paragraph(skill_md("director"), "- **When to leave the route:**")
    assert "that the reviewer confirms" in director
    assert "the camera's report of the new prompt, which you show to the user for the user's yes" in skill_md("director")
    head = skill_md("reviewer").split("\n## ")[0]
    assert "each as `qc/<kind>/<item>_review.md`" in head
    assert "never a file called `report.md`" in head


def test_prompts_statement_in_route_change_is_true():
    """What the step says `prompts` and `shot` refuse matches the code: no mode and no chain is refused by
    `prompts`; "frames" is not looked at by it."""
    para = _paragraph(skill_md("camera"), "**Leave the route when it does not hold.**")
    assert "refuses a `frames` shot with neither a mode nor a chain" in para
    assert "a chained shot needs `\"frames\"` only for an end frame" in para
    assert "refuses a `frames` shot without them" not in para


OMNI_KEEPS = re.compile(r"Omni keeps (the|its|a)\b")


def test_omni_keeps_ban_matches_the_sentences_it_is_meant_to_ban():
    """The pattern once held a backspace byte where a word boundary was meant, so it matched nothing."""
    assert chr(8) not in OMNI_KEEPS.pattern
    for bad in ("Omni keeps the clay's framing.", "that Omni keeps its framing", "Omni keeps a camera move"):
        assert OMNI_KEEPS.search(bad), bad
    assert not OMNI_KEEPS.search("Omni keeps theatre lighting")
    assert not OMNI_KEEPS.search("Omni is asked to keep the clay")


def test_omni_fidelity_is_a_claim_not_a_fact():
    """Every crew sentence about what Omni keeps of a clay says what it is meant to keep."""
    camera = skill_md("camera")
    assert "and is meant to keep the motion of a clip it is asked to restyle" in _paragraph(
        camera, "The clay route exists because")
    assert "Omni is meant to keep the clay, and a prompt that asks for another view" in _paragraph(
        camera, "Never ask the restyle for a different framing")
    assert "Omni is meant to keep the clay's shapes" in _paragraph(skill_md("reviewer"), "5. **Check upstream")
    for name in ("camera", "reviewer", "director", "layout", "art-designer"):
        text = skill_md(name)
        assert not OMNI_KEEPS.search(text), name
        assert "but keeps the motion of a clip" not in text


OMNI_PROMPTING = SKILLS / "camera" / "references" / "omni-prompting.md"
MARKS = ("**follow**", "**tested difference**", "**Google conflicts**", "**untested on our route**")


def _omni_prompting() -> str:
    assert OMNI_PROMPTING.is_file(), "no skills/camera/references/omni-prompting.md"
    return OMNI_PROMPTING.read_text(encoding="utf-8")


def _item_rows(text: str) -> list:
    """{column name: cell} for each row of the table under `## The items`."""
    lines = [line for line in section(text, "The items").splitlines() if line.startswith("|")]
    assert len(lines) > 2, "no table under ## The items"
    header, *body = ([cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines[:1] + lines[2:])
    assert all(len(cells) == len(header) for cells in body), "a row of ## The items has the wrong number of cells"
    return [dict(zip(header, cells)) for cells in body]


def _item_row(rows: list, item: str) -> dict:
    found = [row for row in rows if row["Item"].startswith(item)]
    assert len(found) == 1, f"{len(found)} rows of ## The items start with {item!r}"
    return found[0]


def test_omni_prompting_reference_shape():
    """Google's guidance item by item, each with one mark, mapped onto the eight fields, dated and sourced."""
    text = _omni_prompting()
    assert re.search(r"^## Contents\s*$", text, re.M) and "- [" in section(text, "Contents")
    assert "Checked 2026-12-07" in text
    for host in ("ai.google.dev/gemini-api/docs/omni", "deepmind.google", "cloud.google.com"):
        assert host in text, host
    rows = _item_rows(text)
    for row in rows:
        assert [m for m in MARKS if m in row["Mark"]] == [row["Mark"]], row["Item"]
    assert {row["Mark"] for row in rows} == set(MARKS)
    assert sum(text.count(m) for m in MARKS) == len(rows), "a bold mark outside the Mark column"
    fields = section(text, "Mapped onto the eight fields")
    for _key, label in FIELDS:
        assert label in fields, label
    assert not OMNI_KEEPS.search(text)


def test_omni_prompting_names_the_tested_differences():
    """Where our tests beat Google's generic advice, the rows say so; the two conflicts quote both pages."""
    text = _omni_prompting()
    rows = _item_rows(text)
    tested = " ".join(" ".join(row.values()) for row in rows if row["Mark"] == "**tested difference**")
    for need in ('task = "edit"', "camera move", "second half", "only as a guide for movement"):
        assert need in tested, need
    assert "2-3%" in tested or "2-3 %" in tested
    negatives = _item_row(rows, "Negatives")
    assert negatives["Mark"] == "**Google conflicts**"
    assert "Cloud" in " ".join(negatives.values()) and "AI Studio" in " ".join(negatives.values())
    cap = [row for row in rows if "MAX_IMAGES" in " ".join(row.values())]
    assert len(cap) == 1 and cap[0]["Mark"] == "**Google conflicts**"
    assert "up to 6" in " ".join(cap[0].values()) and "2 for" in " ".join(cap[0].values())
    dialogue = _item_row(rows, "Dialogue")
    assert dialogue["Mark"] == "**untested on our route**"
    assert "we follow Google's colon form" in dialogue["What we do"]
    assert _item_row(rows, "Seed")["Mark"] == "**follow**"


def test_the_task_row_states_its_evidence_as_the_field_results_do():
    """google-flow-omni.md's field results say "35 restyle takes, nearly all sent without the edit task"; the
    task row must not claim all of them were."""
    source = (SKILLS / "camera" / "references" / "google-flow-omni.md").read_text(encoding="utf-8")
    assert "35 restyle takes, nearly all sent without the edit task" in source
    task = _item_row(_item_rows(_omni_prompting()), "The `task` parameter")["What we do"]
    assert "35 restyle takes, nearly all sent without it," in task
    assert "35 restyle takes sent without it" not in task


def test_google_flow_omni_links_the_reference():
    text = (SKILLS / "camera" / "references" / "google-flow-omni.md").read_text(encoding="utf-8")
    assert "](omni-prompting.md)" in text
    sources = [line for line in text.splitlines() if line.startswith("Sources:")]
    assert len(sources) == 1
    for need in ("deepmind.google", "cloud.google.com", "nereo.io", "roo.beehiiv.com"):
        assert need in sources[0], need
    assert "outside the quotes" not in text
    assert "`Mira says: <line>`" in text
    for pinned in ("720p", "360p tests", "Field results (December 2026", "not yet measured", "Files API"):
        assert pinned in text, pinned


HAPPYWAN_PROMPTING = SKILLS / "camera" / "references" / "happywan-prompting.md"
HAPPYWAN_FACTS = SKILLS / "camera" / "references" / "happywan-facts.md"
HAPPYWAN_MARKS = ("**measured**", "**described**", "**second-hand**", "**sources disagree**", "**untested on our route**")
HAPPYWAN_SOURCE_NAMES = ("Martini", "varg", "Morphic", "eachlabs", "Runware", "Alibaba page", "OpenRouter",
                         "ComfyUI wiki", "kie.ai", "DEV", "XiaoHu.AI", "ImagineArt", "Medium", "invideo",
                         "Alibaba HappyWan guide", "Scenario")
HAPPYWAN_SLUG = '"alibaba/happywan"'


def _happywan_prompting() -> str:
    assert HAPPYWAN_PROMPTING.is_file(), "no skills/camera/references/happywan-prompting.md"
    return HAPPYWAN_PROMPTING.read_text(encoding="utf-8")


def _happywan_facts() -> str:
    assert HAPPYWAN_FACTS.is_file(), "no skills/camera/references/happywan-facts.md"
    return model_docs.visible(HAPPYWAN_FACTS.read_text(encoding="utf-8"))


def _rows(text: str, heading: str, first_column: str = "Item") -> list:
    """{column name: cell} for each row of the table under `## heading`."""
    lines = [line for line in section(text, heading).splitlines() if line.startswith("|")]
    assert len(lines) > 2, f"no table under ## {heading}"
    header, *body = ([cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines[:1] + lines[2:])
    assert header[0] == first_column, header
    assert all(len(cells) == len(header) for cells in body), f"a row of ## {heading} has the wrong number of cells"
    return [dict(zip(header, cells)) for cells in body]


def test_happywan_prompting_reference_shape():
    """Both files exist and are dated and sourced; every item and anti-pattern row carries one mark."""
    text = _happywan_prompting()
    _happywan_facts()
    assert re.search(r"^## Contents\s*$", text, re.M) and "- [" in section(text, "Contents")
    assert "Read 2026-12-09" in text
    for host in ("martini.film", "github.com/vargHQ", "openrouter.ai", "morphic.com", "eachlabs.ai", "runware.ai",
                 "alibabacloud.com"):
        assert host in text, host
    rows = _item_rows(text) + _rows(text, "Anti-patterns", "Pattern")
    for row in rows:
        mark = row["Mark"]
        assert [m for m in HAPPYWAN_MARKS if m in mark] == [mark], row
    assert {row["Mark"] for row in rows} == set(HAPPYWAN_MARKS)
    assert sum(text.count(m) for m in HAPPYWAN_MARKS) == len(rows), "a bold mark outside the Mark column"


def test_happywan_prompting_every_row_names_its_source():
    text = _happywan_prompting()
    for row in _item_rows(text) + _rows(text, "Anti-patterns", "Pattern"):
        assert any(name in row["Source"] for name in HAPPYWAN_SOURCE_NAMES), row


def test_happywan_prompting_covers_the_issue_topics():
    text = _happywan_prompting()
    rows = _item_rows(text)
    for item in ("Structure: short clip", "Structure: long clip", "Structure: form", "Binding references: number",
                 "Binding references: name form", "Binding references: fence", "Single take",
                 "Multi-shot: time ranges", "Multi-shot: layout", "Camera: shot and move", "Camera: facing and travel", "Dialogue: quote",
                 "Audio: effects", "Audio: stop", "Negatives: one final line", "Negatives: where",
                 "Clay or frame input"):
        _item_row(rows, item)
    assert len(_rows(text, "Anti-patterns", "Pattern")) >= 12
    disagree = [line for line in section(text, "Where the sources disagree").splitlines() if re.match(r"\d+\. ", line)]
    assert len(disagree) >= 6
    section(text, "What to test first")
    negatives = " ".join(_item_row(rows, "Negatives: one final line").values())
    assert "4 of 4" in negatives and "2 of the 4" in negatives
    for cell in re.findall(r"[^|\n]*6 of 11[^|\n]*", text):
        assert "without" in cell, cell
    assert "about 4 s" in text
    assert "30 s or less" in _item_row(rows, "Multi-shot: layout")["What we do"]
    assert "45 s" in _item_row(rows, "Grouped take: drift")["Sources say"]
    assert "over 30 s" in section(skill_md("director"), "5 Shot list, routes and transitions")


def test_happywan_prompting_recommends_no_at_form():
    row = _item_row(_item_rows(_happywan_prompting()), "Binding references: name form")
    assert "Image 1" in row["What we do"] and "write @" not in row["What we do"]


def test_happywan_facts_pin_the_catalog():
    text = _happywan_facts()
    assert re.search(r"^## Contents\s*$", text, re.M)
    rows = _rows(text, "Facts")
    names = [row["Item"] for row in rows]
    assert names == ["Model", "Clip length", "Resolution", "Aspect ratios", "Tasks", "Inputs", "Reference limits",
                     "Frames and references", "Prompt length", "Audio", "Seed", "Price", "Time", "Submit and poll",
                     "Billing", "Auth"]
    for need in ("2 to 45", "24 fps", "480p", "720p", "1080p", "21:9", "alibaba/happywan-prime", "https",
                 "frame_images", "50 images"):
        assert need in text, need
    price = " ".join(next(row for row in rows if row["Item"] == "Price").values())
    for need in ("0.068", "0.28", "4.50", "6.30"):
        assert need in price, need
    assert "read 2026-12-09" in text.lower()
    section(text, "Not documented")
    sources = [line for line in text.splitlines() if line.startswith("Sources:")]
    assert len(sources) == 1 and "openrouter.ai" in sources[0]


def test_happywan_facts_agree_with_the_route():
    """The facts say what the happywan backend offers: 720p keepers, frames or references, no edit through
    OpenRouter, audio always sent, set references refused until a live test."""
    text = _happywan_facts()
    rows = {row["Item"]: " ".join(row.values()) for row in _rows(text, "Facts")}
    assert "not offered" in rows["Resolution"] and "720p" in rows["Resolution"]
    assert "never both" in rows["Frames and references"] and "frames win" in rows["Frames and references"]
    assert "public https" in section(text, "Edit and extend")
    assert "send" in rows["Audio"] and "always" in rows["Audio"]
    assert "blender" in section(text, "Edit and extend") and "Omni" in section(text, "Edit and extend")
    assert "set (location)" in text


def test_camera_links_the_happywan_reference():
    part = section(skill_md("camera"), "Prompts when the film's video model is HappyWan")
    for need in ("references/happywan-prompting.md", "references/happywan-facts.md", "alibaba/happywan", "Omni only",
                 "story-shorts prompts", "HappyWan's own checks", "last sentence of ACTION"):
        assert need in part, need
    assert "ignore that warning" not in part


def test_camera_happywan_prompts_are_for_frames_shots():
    part = section(skill_md("camera"), "Prompts when the film's video model is HappyWan")
    opening = part.strip().split("\n\n")[0]
    assert "`frames`" in opening and "`blender`" in opening and "Omni rule" in opening
    where = _paragraph(part, "- **Where it goes")
    assert "no `frames`" in where and "`chain`" in where and "figure looks exactly like" not in where
    checks = _paragraph(part, "- **Checks:**")
    assert "`frames`" in checks and "`blender`" in checks
    stage = _paragraph(skill_md("camera"), "   **When the film's video model is HappyWan**")
    assert "no frames and no chain" in stage
    guide = _happywan_prompting()
    assert "`blender`" in guide.split("## Contents")[0]
    assert "hinge" in section(guide, "What stays the same as Omni")


def test_reviewer_reads_a_happywan_frames_prompt_by_the_happywan_guide():
    para = _paragraph(skill_md("reviewer"), "**On a HappyWan film**")
    for need in (HAPPYWAN_SLUG, "happywan-prompting.md", "`frames`", "quoted", "planned", "`jump`"):
        assert need in para, need
    assert "`jump`" in section(_happywan_prompting(), "What stays the same as Omni")


def test_happywan_first_take_result_stays_in_the_film():
    guide = _happywan_prompting()
    first = section(guide, "What to test first")
    assert "table above" not in first and "omni-prompting.md does" not in first and "## Decisions" in first
    cam = section(skill_md("camera"), "Prompts when the film's video model is HappyWan")
    assert "back into the guide" not in cam and "## Decisions" in cam
    row = _item_row(_item_rows(guide), "Binding references: name form")
    assert "record the result here" not in row["What we do"]


def test_planning_lengths_name_happywan_45_s():
    director = skill_md("director")
    for heading in ("4 Narration", "5 Shot list, routes and transitions"):
        part = section(director, heading)
        assert "HappyWan" in part and "45" in part, heading
    camera = skill_md("camera")
    dur = next(l for l in camera.splitlines() if l.startswith("| `dur` |"))
    assert "45" in dur and "45" in _paragraph(camera, "**Lengths.**")


def test_image_size_note_prices_each_size_from_the_record():
    text = " ".join(section(skill_md("art-designer"), "The image model").split())
    assert "so raise it before a 4K or 8K run" not in text
    assert "leave about US$0.06" not in text and "count only the 2K price" not in text
    assert "price of each size" in text and "cap_usd" in text and "own size" in text
    assert "keeps it as the 2K price" in text and "refused before any call" in text


def test_happywan_docs_use_the_config_key():
    camera = section(skill_md("camera"), "Prompts when the film's video model is HappyWan")
    for text in (_happywan_prompting(), _happywan_facts(), camera):
        assert "[models] video" in text and HAPPYWAN_SLUG in text


def test_pilot_passes_on_confirmed_flags_only():
    """A layout flag the reviewer dismisses does not fail the pilot; a failed pilot is the route-change trigger."""
    director = skill_md("director")
    pilot = director[director.index("**Route pilot"):director.index("### 7 Locations")]
    pass_line = _paragraph(pilot, "- **A pass**")
    assert "no layout flag that the reviewer confirms, and no reviewer reject" in pass_line
    assert "A flag the reviewer dismisses does not fail it" in pass_line
    assert "the reviewer agrees" not in pass_line
    fail_line = _paragraph(pilot, "- **A fail**")
    assert "route-change rule of stage 11 applies to that shot at once" in fail_line
    assert "first round" in fail_line and "confirms" in fail_line


def test_layout_scripts_and_tools_rule():
    """A build script stays beside its .blend; a check, test or helper script goes in tools/. Layout, the director
    and scripts.md say the same, and every run line follows it."""
    rule = _paragraph(skill_md("layout"), "- **Tests go under `qc/`.**")
    assert "A build script stays beside the `.blend` it builds" in rule
    assert "Every other script (a check, a test render, a helper for this film) goes in `tools/`" in rule
    line = _paragraph(skill_md("director"), "Every agent's tests, crops")
    assert "the exceptions are the script that builds a `.blend`, which layout keeps beside it" in line
    scripts = _scripts_md()
    head = scripts.split("## Contents")[0]
    assert "beside the file it builds (a build script)" in head and "into `tools/` at the film's root (a check or test script" in head
    runs = re.findall(r"^Run: `story-shorts blender run (\S+)", scripts, re.M)
    assert runs
    for run in runs:
        name = run.rsplit("/", 1)[-1]
        if name.startswith("build_") or run.startswith("03_blender/shots/"):
            assert run.startswith("03_blender/"), run
        else:
            assert run.startswith("tools/"), run


def test_layout_render_paths_are_the_flat_ones():
    """The stand-in renders layout makes sit beside the check's report, never inside the folder it empties."""
    layout = skill_md("layout")
    assert "qc/standins/<name>_front.png" in layout and "qc/standins/<name>_<part>.png" in layout
    assert "qc/standins/<name>/" not in layout
    assert '"qc", "standins", f"{NAME}_front.png"' in _scripts_md()


def test_examples_are_plain():
    """The sizes example and the no-hands example are the plain ones."""
    assert '"as tall as a kitchen chair"' in skill_md("director")
    assert "six-year-old" not in skill_md("director")
    assert "teeth" not in skill_md("art-designer")
    assert "no mouth" not in _paragraph(skill_md("camera"), "- **Check each action against the body.**")
    assert "teeth" not in _paragraph(skill_md("reviewer"), "- **Possible:** every action in the shot")
    assert "cannot hold a cup" in _paragraph(skill_md("camera"), "- **Check each action against the body.**")
    assert "cannot hold a cup" in _paragraph(skill_md("reviewer"), "- **Possible:**")
    assert "cannot hold a cup" in skill_md("art-designer")


def test_layout_standins_only_for_blender_shots():
    assert "One per character and key prop that appears in a `blender` shot" in skill_md("layout")


def test_reviewer_takes_section_says_what_the_dissolve_hold_sheet_and_ranking_checks_do():
    """Round 2 of check-clip: the dissolve flag is advisory and says what it misses, a long planned hold has a length,
    the sheets sent are in the report, and the ranking reads the shot's other reports."""
    reviewer = skill_md("reviewer")
    takes = section(reviewer, "Takes (stage 11)")
    dissolve = next(ln for ln in takes.splitlines() if ln.lstrip().startswith("- `dissolve`"))
    for need in ("The flag is `medium`: a reason to step through the frames, not a verdict",
                 "It finds a cross-fade of about 0.3 to 1 s between two clearly different pictures",
                 "at 40 grey levels it finds one up to about 1.5 s, and at 60 up to about 2.5 s",
                 "It can miss a cross-fade between similar pictures (the same palette or the same set)",
                 "a cross-fade slower than about half a second between a darker and a brighter picture",
                 "a slower fade, a ghost that fades in and out again, and a fade on a moving shot",
                 "It can be raised when there is no dissolve by a pan over a high-contrast picture",
                 "a fade or a brightness change on a moving shot, and a strong light change in one picture",
                 "the window lengths were checked on one film's 62 real takes",
                 "no window flagged any of the other 61"):
        assert need in dissolve, need
    assert "have not been checked against real takes" not in dissolve
    assert "are not flagged" not in dissolve and "fast-moving" not in dissolve
    assert "the shape and sudden jumps (high); dissolves, audio" in takes
    frozen = next(ln for ln in takes.splitlines() if ln.lstrip().startswith("- `frozen`"))
    assert "`held_head_s` and `held_tail_s`" in frozen and "1.5 s or less is not flagged" in frozen
    assert "holds still for the last" in frozen and "long hold" not in section(reviewer, "Known false positives")
    assert "motion_head" not in reviewer
    assert "`model_sheets`" in takes and "the prompt's list of sheets" not in takes
    assert "`older take not yet kept`" in takes and "has no readable take or end frame" in takes
    assert "reports for more than one take in `qc/clips/`" in takes and "no take is reviewed again" in takes


def _bullet(text: str, start: str) -> str:
    """The one bullet of `text` that opens with `start`."""
    (hit,) = [ln for ln in text.splitlines() if ln.startswith(start)]
    return hit


def test_camera_edit_job_bullet_tells_the_agent_what_the_check_does_not_do():
    edit = _bullet(skill_md("camera"), "- **An edit job**")
    assert "does not look inside an edit" in edit and "must attach that character's sheet" in edit
    assert "_old/<name>.unchanged.png" in edit and "instead of paying again" in edit
    onmodel = _bullet(skill_md("camera"), "- **On-model, with references")
    assert "`note:` line" in onmodel and "no_character_refs" in onmodel


def test_camera_dry_run_paragraph_says_a_late_producer_fails():
    para = _bullet(skill_md("camera"), "`--only` takes one job id")
    assert "listed before it makes its input" in para and "makes later in this file: move" in para
    assert "planned when another job in the file" not in para


def _bullet_block(text: str, start: str) -> str:
    """The one bullet (to the next blank line or bullet) of `text` that opens with `start`."""
    hits = [b for b in re.split(r"\n(?=- |\n)", text) if b.lstrip("\n").startswith(start)]
    assert len(hits) == 1, start
    return hits[0]


def test_round2_look_rules_in_the_text_that_carries_them(tmp_path):
    """The status route, the strict bars, the safe-zone rules and the example report name, each in its own bullet."""
    from story_shorts import check_frame

    reviewer, camera = skill_md("reviewer"), skill_md("camera")
    checklist, verdict = section(reviewer, "The frame checklist"), section(reviewer, "The verdict for the director")
    diag = (SKILLS / "composition" / "references" / "diagnosis.md").read_text(encoding="utf-8")
    # the bars are strict and only the UI zones are estimates: two separate sentences
    severity = diag[diag.index("Severity:"):diag.index("## Report format")]
    sentences = re.split(r"(?<=\.)\s+", severity)
    bars = next(s for s in sentences if "2.39 band" in s)
    assert "**high**" in bars and "any part of a key shape is outside the 2.39 band" in bars
    assert "estimate" not in bars.split("2.39 band")[0]
    zones = next(s for s in sentences if "UI zones" in s)
    assert "clearly inside a zone is **high**" in zones and "near or touching" in zones and "**low**" in zones
    # the camera does not turn a zone flag into a remake
    check = _bullet_block(camera, "- **The reviewer measures each frame**")
    assert "shape and scale flags" in check and "never a reason to remake a frame on its own" in check
    # the hook raises a finding one step but leaves a should-fix alone; feet are said once, the same way
    assert "a should-fix stays a should-fix" in _bullet_block(verdict, "- A finding inside the hook")
    assert "feet" not in _bullet_block(verdict, "- **A should-fix leaves the verdict at approve.**")
    assert "a figure's feet in the bottom zone is not a finding" in _bullet_block(checklist, "- **Safe zones:**")
    # the example report name is the one the code writes
    assert "(`02_references_characters_mira_pose-sheet`)" in _bullet_block(checklist, "- **Sizes and positions are measured")
    (tmp_path / "02_references" / "characters" / "mira").mkdir(parents=True)
    sheet = tmp_path / "02_references" / "characters" / "mira" / "pose-sheet.png"
    sheet.write_bytes(b"x")
    assert check_frame._path_name(sheet.resolve(), tmp_path) == "02_references_characters_mira_pose-sheet"
    # stage 6: one run per sheet, with a box for each figure
    row = next(l for l in reviewer.splitlines() if l.startswith("| Pose sheet and state sheets"))
    assert "one run per sheet, with a `--box` for each figure" in row
    assert "one run per sheet, with a `--box` for each figure" in _bullet_block(section(reviewer, "References"), "- **Measure every figure**")
    # the example of an action the body cannot do
    assert "cannot hold a cup" in _bullet_block(camera, "- **Check the action against `## Cannot`**")
    assert "cannot hold a cup" in _bullet_block(checklist, "- **Possible:**")
    assert "teeth" not in _bullet_block(camera, "- **Check the action against `## Cannot`**") + _bullet_block(checklist, "- **Possible:**")
    # the director's line on "Needs review" matches what status prints
    needs = _bullet_block(skill_md("director"), "- **Needs review:**")
    assert "Each line ends with what clears it" in needs and "Each line says what to do." not in needs



def test_the_directors_older_films_steps_match_what_migrate_does(tmp_path):
    from story_shorts import folders, migrate

    text = skill_md("director").replace("\r\n", "\n")
    steps = re.search(r"^### A film started with story-shorts 0\.2\n.*?(?=^#{1,3} |\Z)", text, flags=re.S | re.M).group(0)
    step2, step3 = (re.search(rf"^{n}\. .*?(?=^\d\. )", steps, flags=re.S | re.M).group(0) for n in (2, 3))
    for shown in ("the changed lines of Python files", "file:line: old text -> new text", "\"Check by hand\" lines"):
        assert shown in step2, shown
    assert "open each \"Check by hand\" line" in step3 and "`story-shorts migrate --dry-run` again" in step3
    assert ".story-shorts/migrate-pending" in step3 and "never touches" in step3 and "spend.jsonl" in step3
    for stop in ("could not rename", "could not rewrite", "the current folder is inside", "close the program"):
        assert stop in step3, stop
    assert "A second run finishes what the first began" in step3
    (tmp_path / folders.STATE).mkdir()
    (tmp_path / folders.STATE / migrate.PENDING).write_text("x", encoding="utf-8")
    said = migrate.layout_problem(tmp_path)  # the message every command gives, as the code prints it
    listed = text.split("## The stages")[0]
    assert f'"{said}"' in listed and "step 3" in listed.split(said)[1].split("\n")[0]


def test_reviewer_standin_row_names_where_each_file_is():
    row = next(l for l in skill_md("reviewer").splitlines() if l.startswith("| Stand-in |"))
    assert "the check's renders and overlays are in `qc/standins/<name>/`" in row
    assert "layout's front still and end-of-range renders are beside that folder" in row
    assert "`qc/standins/<name>_front.png` and `qc/standins/<name>_<part>.png`" in row


def test_the_reviewers_helper_scripts_exception_is_named_wherever_the_rule_is_stated():
    readme = (PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8")
    template = (PLUGIN / "src/story_shorts/templates/project/CLAUDE.md").read_text(encoding="utf-8")
    for what, text in (("README", readme), ("template CLAUDE.md", template)):
        row = next(l for l in text.splitlines() if l.startswith("| `tools/`"))
        assert "any crew member except the reviewer, whose helper scripts go under `qc/`" in row, what
    rule = _paragraph(skill_md("director"), "Every agent's tests, crops")
    assert "the reviewer's helper scripts, which stay under `qc/` (the only place it may write)" in rule
    assert "A helper script an agent writes for the film goes in `tools/`" in rule


def test_route_change_step_one_gives_the_frame_pair_length_limit():
    para = _paragraph(skill_md("camera"), "**Leave the route when it does not hold.**")
    step1 = para[para.index("(1) in"):para.index("(2) add")]
    assert ("a shot with both a start and an end frame runs 3 to 10 s, so give a longer shot a start frame only, "
            "or ask the director to split it") in step1


def test_every_crew_skill_names_the_helper_python():
    for name in CREW:
        bullet = _paragraph(skill_md(name), "- **Helper Python:**")
        assert "`story-shorts-python`" in bullet and "Never plain `python`" in bullet, name


def test_director_session_summary_lists_the_build_script_among_what_needs_review():
    summary = skill_md("director").split("## The stages")[0]
    line = next(l for l in summary.splitlines() if l.lstrip().startswith('- "Needs review ('))
    assert "(or stand-in, `.blend`, build script or reference image)" in line


def test_reviewer_says_a_beat_the_prompt_asked_for_can_still_fail():
    text = skill_md("reviewer")
    assert "can still fail" in text and "not dismissed as planned" in text
    catches = text.split("## Real catches")[1].split("\n## ")[0]
    assert "a beat the prompt asked for" in catches


def test_camera_names_a_beat_with_no_shape_as_a_risk_and_sends_it_to_the_360p_test():
    text = skill_md("camera")
    i = text.index("no shape in the clay or the frame")
    assert "360p" in text[i : i + 400]


def test_reviewer_frame_checklist_has_a_staging_item():
    part = section(skill_md("reviewer"), "The frame checklist (`frames` shots)")
    assert "**Staging:**" in part
    for phrase in ("Bottom", "within 5 points", "must-fix", "start frame", "story-shorts:composition", "by eye alone"):
        assert phrase in part, phrase


def test_reviewer_clay_check_has_a_staging_item():
    assert "**Staging:**" in section(skill_md("reviewer"), "Clay (stage 9)")


def test_reviewer_fix_list_has_a_staging_example():
    assert "the staging reshaped" in skill_md("reviewer")


def test_composition_covers_two_or_more_figures():
    assert "Two or more figures" in skill_md("composition")
    assert "different planes" in skill_md("composition")
    diag = (SKILLS / "composition" / "references" / "diagnosis.md").read_text(encoding="utf-8")
    assert "Two figures in a flat line" in diag


def test_camera_names_staging_for_two_characters():
    assert "which is nearer the camera" in skill_md("camera")

def test_known_flaws_are_listed_before_the_user_watches():
    director = skill_md("director")
    for heading in ("11 Takes", "12 Rough cut", "13 Assemble and export",
                    "Approval: a stage ends only on the user's yes"):
        assert "known flaw" in section(director, heading).lower(), heading
    assert "## Decisions" in section(director, "12 Rough cut")
    assert "covers spending" in section(director, "Approval: a stage ends only on the user's yes")
    assert "unchanged by any join" in section(skill_md("reviewer"), "Rough cut (stage 12)")
    assert "hides" in section(skill_md("editor"), "Report back")
    ed = skill_md("editor")
    assert "Known flaws: none printed" in section(ed, "Report back") and "`Known flaws:` block" in ed
    assert ed.count("`Known flaws:` block") >= 2


def test_director_reruns_the_setup_and_payoff_audit_on_a_cut_line():
    text = skill_md("director")
    s3, s4 = section(text, "3 Script"), section(text, "4 Narration")
    assert "setup and payoff" in s3 and "for length" in s3 and "after the cut, not before it" in s3
    assert "setup and payoff" in s4 and "Must read" in s4 and "name the takes the cut affects" in s4
    assert "setup and payoff" in section(text, "12 Rough cut").lower()
    assert "Must read" in section(text, "5 Shot list, routes and transitions")


def test_camera_plan_carries_the_must_read_line():
    text = skill_md("camera")
    plan = text[text.index("### The camera plan"):text.index("### Size, angle, lens feel and moves")]
    assert "Must read" in plan


def test_reviewer_judges_the_must_read_line_first():
    text = skill_md("reviewer")
    takes = section(text, "Takes (stage 11)")
    assert "Must read" in takes and "must-fix" in takes
    assert "setup and payoff" in section(text, "Rough cut (stage 12)").lower()


def test_storycraft_audit_is_rerun_on_a_late_cut():
    fixing = section(skill_md("storycraft"), "Fixing a beat sheet")
    assert "narration line" in fixing and "rough cut" in fixing
    assert "before any clip exists" in fixing and "After a cut" in fixing

def test_blind_watch_is_in_reviewer_and_director_and_every_paid_list():
    rev = skill_md("reviewer")
    part = section(rev, "The blind watch (stages 12 and 13)")
    for phrase in ("--blind", "every export that goes to the user", "no brief, script, shot list, prompts or `production.md`",
                   "logline", "0.5 s either side", "never a verdict", "unconfirmed medium `story` flag"):
        assert phrase in part, phrase
    whole = section(rev, "Every version is reviewed whole")
    assert "known, open" in whole and "rejected" in whole
    assert "stills only, not watched at speed" in section(rev, "Rough cut (stage 12)")
    director = skill_md("director")
    for heading in ("12 Rough cut", "13 Assemble and export"):
        part = section(director, heading)
        assert "--blind" in part and "yes" in part and "nothing about the story" in part, heading
    assert "without `--listen` or `--blind`" in director
    for name in ("director", "layout", "reviewer"):
        assert "`story-shorts check-cuts --blind`" in skill_md(name), name


def test_sound_needs_a_visible_action():
    """#16: a sound lies on an action the viewer sees; the reviewer checks onsets, big level jumps and hand effects."""
    rev = section(skill_md("reviewer"), "Rough cut (stage 12)")
    assert "Sound onsets" in rev and "onset_*.png" in skill_md("reviewer")
    assert "within about 0.2 s" in rev and "must-fix" in rev and "off-screen" in rev
    assert "10 dB or more" in rev and "whether or not an onset is listed" in rev and "leftover" in rev
    assert "Hand effects (stage 13 export)" in skill_md("reviewer")
    hand = skill_md("reviewer").split("**Hand effects (stage 13 export):**")[1].splitlines()[0]
    for need in ("check-cuts <effects mix> --added-to <the file it was mixed onto>", "(free;", "added_<time>.png",
                 "does not name is first a question for the editor", "(listed for information)"):
        assert need in hand, need
    assert "cannot list them" not in skill_md("reviewer") and "untested on real film sound" not in skill_md("reviewer")
    editor13 = section(skill_md("editor"), "Stage 13: assemble and export")
    assert "--added-to <the file it was mixed onto>" in editor13 and "they are in the cut already" in editor13
    assert "--added-to" in (PLUGIN / "skills" / "editor" / "references" / "ffmpeg.md").read_text(encoding="utf-8")
    assert "`--added-to` report" in skill_md("director")
    blind = section(skill_md("reviewer"), "The blind watch (stages 12 and 13)")
    assert "4 frames a second (by default it reads 1)" in blind and "a quarter second can still fall between" in blind
    assert "US$0.01 a minute" not in skill_md("reviewer") + skill_md("director")
    ed = skill_md("editor")
    assert "Only on an action the viewer sees" in section(ed, "Sound effects")
    assert "off-screen, scripted" in ed and "Effects: door-close_v2.wav" in section(ed, "Report back")
    assert "action a re-cut moved into another shot" in ed
    assert "-ss 7.05" in (PLUGIN / "skills" / "editor" / "references" / "ffmpeg.md").read_text(encoding="utf-8")
    assert "moves an action from one shot into another" in skill_md("director")

def test_sound_effects_are_made_and_laid_the_way_the_command_does_it():
    sound = _flat(section(skill_md("editor"), "Sound effects"))
    for need in ("story-shorts sfx", "--seconds 1", "Name only what is to be heard", "You cannot hear", "`out_s`",
                 "`at_s` is the second of the shot at which the entry's range starts to play"):
        assert need in sound, need
    assert "mixed by hand on the export" not in skill_md("editor")
    ffmpeg = (PLUGIN / "skills" / "editor" / "references" / "ffmpeg.md").read_text(encoding="utf-8")
    for text in (_bullet(ffmpeg, "- The action under an effect"),
                 _bullet(skill_md("reviewer"), "**Hand effects (stage 13 export)")):
        assert "a range of a take has no `hit_at_s`" in text and "its `at_s`" in text  # the edit list has it for files
    for text in (skill_md("director"), (PLUGIN / "agents" / "editor.md").read_text(encoding="utf-8")):
        assert "`story-shorts sfx`" in text
    readme = _flat((PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8"))
    graph = json.loads((PLUGIN / "src/story_shorts/data/comfy/sfx.json").read_text(encoding="utf-8"))
    models = {key: value for node in graph.values() for key, value in node["inputs"].items() if key.endswith("_name")
              and str(value).endswith(".safetensors")}
    assert f"checkpoints/{models['ckpt_name']}" in readme and f"text_encoders/{models['clip_name']}" in readme
    assert "https://stability.ai/community-license-agreement" in readme


def test_reviewer_takes_section_names_the_pop_flag_its_limits_and_the_step_through_instruction():
    """Issue 17: a thing that appears or vanishes in place between two plain stills."""
    takes = section(skill_md("reviewer"), "Takes (stage 11)")
    pop = next(ln for ln in takes.splitlines() if ln.lstrip().startswith("- `pop`"))
    for need in ("a reason to look, never a verdict, and it never turns `keep` into `fix`",
                 "one compact patch of the frame",
                 "no other sharp change within a quarter second",
                 "movement and are not flagged",
                 "zoom of the patch, the frame before beside the frame after",
                 "a light switching on over one area, a glint, a quick hand",
                 "a pop within a quarter second of other movement",
                 "a fade-in over several frames",
                 "about an eighth of the frame width",
                 "one film's 83 takes"):
        assert need in pop, need
    for gone in ("busy", "pop-like", "synthetic clips and have not been checked"):
        assert gone not in pop, gone
    assert "around each `jump`, `dissolve`, `pop` or `tone` time, at most 12" in takes
    assert "step through that gap frame by frame with ffmpeg" in takes
    assert "from the frame edge, from behind something along a path, or appeared in place" in takes


def test_reviewer_names_the_snap_flag_and_the_full_frame_rate_step_through():
    """Issue 47: the set redrawn in one frame during a camera move."""
    takes = section(skill_md("reviewer"), "Takes (stage 11)")
    snap = next(ln for ln in takes.splitlines() if ln.lstrip().startswith("- `snap`"))
    for need in ("never a verdict", "still camera", "`pop` covers", "0.10 or more", "114 real takes of one 9:16 film", "only report"):
        assert need in snap, need
    assert "motion, pops and exposure or colour jumps (medium); a set snap is only reported" in takes
    setline = next(ln for ln in takes.splitlines() if ln.startswith("- **Set (REQUIRED"))
    assert "step through every such time at full frame rate" in setline and "`snap`" in setline
    assert "snap_regions" in setline and "crop=iw*(hi-lo)/360:ih" in setline
    assert "9 bands across" in snap and "8 bands across" not in snap and "does not make up" in snap
    assert "set_moving_steps" in snap and "S04_T02_snap_<t>.jpg" in skill_md("reviewer")
    assert "`snap`" in (PLUGIN / "skills" / "reviewer" / "references" / "continuity.md").read_text(encoding="utf-8")


def test_a_props_design_reaches_the_prompt_and_the_take_check():
    """A prop with its own locked description is pasted into the action, its cut image is a warning, and the
    reviewer compares the prop with its hero image."""
    camera = skill_md("camera")
    assert "has its own `## Locked description`" in camera and "`story-shorts prompts` warns when it is missing" in camera
    assert "prints a `warning:` when the image of a prop its action names is cut" in camera
    assert "is acceptable" not in camera
    assert "| ACTION, one line per prop with its own locked description |" in skill_md("art-designer")
    reviewer = skill_md("reviewer")
    part = section(reviewer, "Takes (stage 11)")
    assert "**Props with a design:**" in part and "`hero.png`" in part and "(prop design)" in part
    assert "as in Props with a design" in section(reviewer, "Real catches: don't dismiss these")


def test_logged_flaws_are_in_the_crew_skills():
    director, reviewer, editor = skill_md("director"), skill_md("reviewer"), skill_md("editor")
    assert 'story-shorts flaw <shot> <take> "<what, with its time>"' in director
    assert '`--hand-fix`' in director and "story-shorts flaw --answer N" in director
    assert "story-shorts flaw <shot> <take>" in section(reviewer, "Rough cut (stage 12)")
    assert "--hand-fix" in editor and "story-shorts flaw <shot> <take>" in editor
    assert "story-shorts flaw" in (PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8")


def test_director_says_a_kept_reject_has_no_number_and_where_its_answer_goes():
    director = " ".join(skill_md("director").split())
    assert "A kept reject has no number: its answer goes under `## Decisions`" in director
    assert "printed only when its shot and take are the clip the cut uses" in director


def test_added_to_limits_are_said_where_the_reader_acts():
    reviewer = " ".join(skill_md("reviewer").split())
    assert "on louder, sharper sound than that the re-encode can leave a short line (20 to 40 ms" in reviewer
    assert "first a question for the editor" in reviewer and "only once the editor confirms" in reviewer
    assert "check each quieter stretch" in reviewer and "step the export at its time with ffmpeg stills" in reviewer
    editor = " ".join(skill_md("editor").split())
    assert "check each quieter stretch against your list" in editor and "for a sound you did not lay" in editor


def test_camera_stage_10_names_the_door_swing():
    stage10 = section(skill_md("camera"), "Every prompt")
    assert "A door that opens in the shot" in stage10
    assert "swings" in stage10 and "hinge" in stage10


def test_camera_stage_10_names_the_door_threshold():
    door = " ".join(next(b for b in section(skill_md("camera"), "Every prompt").split("\n- ")
                         if b.startswith("**A door that opens in the shot")).split())
    assert "`threshold`" in door and "from the first frame to the last" in door and "flush" in door and "sill" in door
    assert "no `threshold` in the plan goes to the director" in door
    assert "any other still piece that a moving object covers or uncovers, or that is a low step beside one" in door


def test_layout_says_how_to_place_a_mover_and_names_the_threshold():
    stage7 = " ".join(section(skill_md("layout"), "Stage 7: set blockouts").split())
    assert "**Anything that moves in front of a still piece" in stage7 and "a door leaf, a lid, a curtain, a cart" in stage7
    assert "level with the room floor on both sides" in stage7
    assert "uncovers none later" in stage7 and "the plan's `threshold`" in stage7 and "light plane" in stage7
    assert "low step" in stage7 and "0.5 to 8 cm" in stage7 and "`check-clay`" in stage7
    assert "set_<location>_threshold" not in stage7 and "*_threshold" not in stage7
    assert "a moving character is not a cover" in stage7.lower()
    layout = " ".join(skill_md("layout").split())
    assert "set pieces a moving object covers or uncovers, low steps beside a mover" in layout
    assert "No still piece covered or uncovered by a moving object" in layout
    assert "what a moving object covers of each still set piece" in layout
    assert "set pieces a moving object covers or uncovers" in " ".join(skill_md("reviewer").split())


def test_the_reveal_numbers_in_the_layout_doc_are_the_checks():
    from story_shorts import clay_check as cc

    stage7 = " ".join(section(skill_md("layout"), "Stage 7: set blockouts").split())
    assert f"more than {round(cc.REVEAL_CHANGE * 100)}% of the piece or {round(cc.REVEAL_FRAME_SHARE * 100)}% of the frame" in stage7
    assert f"{cc.LOW_STEP_MIN_M * 100:g} to {cc.LOW_STEP_MAX_M * 100:g} cm" in stage7
    assert f"within {round(cc.LOW_STEP_NEAR_M * 100)} cm" in stage7


def test_layout_names_the_feet_and_the_entry_rule():
    layout = skill_md("layout")
    stage8 = " ".join(section(layout, "Stage 8: stand-ins").split())
    assert "**Name the contact parts:**" in stage8 and "`<name>_foot_L`" in stage8 and "`<name>_foot_R`" in stage8
    assert "`check-clay` finds a character's contact points by these names" in stage8 and "`_contact`" in stage8
    assert "a step onto a stair, a platform or a bed is not a lift" in stage8
    rules = " ".join(section(layout, "Staging rules the restyle taught").split())
    assert "**Contact parts enter planted, step at a walk and stay planted.**" in rules and "mid-air" in rules and "skating" in rules and "sinks into it" in rules and "3 cm" in rules
    assert "more than 4 steps in one second" in rules and "2 cm" in rules and "from any camera" in rules
    assert "a ray straight down" in rules and "exclude that foot" not in rules and "reads as a lift" not in rules
    flat = " ".join(layout.split())
    assert "parallax, set pieces a moving object covers or uncovers, low steps beside a mover, contact parts)" in flat
    assert "no contact part first seen in the air, sliding or sunk" in flat
    assert "what a moving object covers of each still set piece, contact parts)" in flat
    assert "low steps beside a mover, contact parts, measured" in " ".join(skill_md("reviewer").split())


def test_layout_feet_opt_out_goes_through_the_camera_and_a_re_render():
    text = skill_md("layout")
    line = next(l for l in text.splitlines() if "clay_checks.exclude" in l and "contact" in l)
    assert "camera" in line and "story-shorts clay" in line and "check-clay" in line and "`sizes`" in line
    meant = next(l for l in text.splitlines() if "`clay_checks.glide`" in l and "`clay_checks.float`" in l)
    assert "no re-render" in meant and "not walking" in meant and "slide flag only" in meant


def test_layout_rendering_bullet_names_the_must_fix_feet_flags():
    from story_shorts import clay_check as cc

    flat = " ".join(skill_md("layout").split())
    assert f"a whole contact part first seen {round(cc.ENTRY_LIFT_MUST_M * 100)} cm or more above the surface under it" in flat
    assert f"more than {cc.MAX_STEPS_PER_S} steps a second held for half a second" in flat
    assert cc.MUST_RUN_S == 0.5
    assert f"{round(cc.SKATE_M * 100)} cm or more along its surface over a stance of {cc.SKATE_MIN_DRAWINGS} drawings" in flat
    assert f"more than {cc.SINK_M * 100:g} cm below its surface" in flat


def test_art_designer_records_the_door_threshold_in_the_plan():
    text = " ".join(skill_md("art-designer").split())
    assert 'its threshold' in text and '`"threshold"`' in text and "`story-shorts refs` prints a note for a door with" in text


def _h2_section(text: str, heading: str) -> str:
    """The text under one `## heading`, its `###` subsections included, up to the next `## `."""
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, f"no section {heading!r}"
    return m.group(1)


def test_layout_example_values_file_passes_check_spec():
    """The skill's example values file is a valid colour file, and its red figure clears the colour film's 0.15
    from the floor she stands on and the walls behind her, as the skill says."""
    block = re.search(r"```json\n(.*?)```", section(skill_md("layout"), "The file"), re.S)
    assert block, "no json block under ### The file"
    spec = json.loads(block.group(1))
    assert check_spec(spec) == [] and is_colour_film(spec)
    rules = spec["rules"]
    assert any("character" in r for r in rules) and any("prop" in r for r in rules)
    assert any("grey" in r for r in rules) and any("colour" in r for r in rules)
    value = {r["role"]: r["grey"] if "grey" in r else luma(PALETTE[r["colour"]]) for r in rules}
    for touching in ("ground", "set"):
        assert abs(value["mira"] - value[touching]) >= 0.15, touching


def test_layout_example_says_the_attic_examples_are_not_this_values_file():
    clay = " ".join(_h2_section(skill_md("layout"), "Clay values").split())
    assert "The art designer's and the camera's attic examples are not this values file" in clay
    assert "blue cannot sit beside these 0.25 walls" in clay
    assert "only red or yellow clears both by 0.15" in clay


def test_layout_palette_table_matches_the_code():
    rows = [ln for ln in _h2_section(skill_md("layout"), "Clay values").splitlines() if ln.startswith("|")]
    for name, rgb in PALETTE.items():
        srgb = ", ".join(f"{c:.2f}" for c in rgb)
        assert any(row.startswith(f"| {name} |") and srgb in row and f"{luma(rgb):.2f}" in row for row in rows), name


def test_layout_states_the_colour_rules():
    clay = " ".join(_h2_section(skill_md("layout"), "Clay values").split())
    assert "at least 0.15 in brightness in a colour film" in clay
    assert "the craft rule is 0.12" in clay and "`check-clip` sees an edge only at 0.15 or more" in clay
    for refusal in ("one colour on two roles", "one role with two colours", "an unknown colour",
                    "a rule with both `grey` and `colour`"):
        assert refusal in clay, refusal
    assert "at least 0.05 from every colour's brightness" in clay


def test_layout_handoff_has_a_colour_legend():
    report = _h2_section(skill_md("layout"), "Report to the director")
    assert "red = mira, yellow = compass; set greys: floor 0.58, walls 0.25" in report
    assert "Greys and what they mark" not in report


def test_grey_films_keep_a_legend_and_grey_rules():
    """A grey film's handoff lists every role's grey (the camera's grey tie-lines are built from it), and a
    character or prop added to a grey film gets a grey rule, since one colour rule turns the film into colour."""
    report = " ".join(_h2_section(skill_md("layout"), "Report to the director").split())
    m = re.search(r"In a grey film the legend lists every role's grey instead: `Grey legend: ([^`]+)`", report)
    assert m, "no grey film legend"
    legend = re.fullmatch(r"mira ([\d.]+), compass ([\d.]+); set greys: floor ([\d.]+), walls ([\d.]+); "
                          r"eyes and mouth ([\d.]+), background ([\d.]+)", m.group(1))
    assert legend, m.group(1)
    mira, compass, floor, walls, eyes, background = (float(v) for v in legend.groups())
    spec = {"background": background, "rules": [{"match": f"{role}*", "role": role, "grey": grey} for role, grey in
            (("eyes", eyes), ("mira", mira), ("compass", compass), ("floor", floor), ("walls", walls))]}
    assert check_spec(spec) == [] and not is_colour_film(spec)
    assert "the colour or grey legend (the tie-lines take their colours or greys from it)" in report
    clay = " ".join(_h2_section(skill_md("layout"), "Clay values").split())
    assert ("In a grey film every new rule is a grey rule, for a character or prop added later too: "
            "one colour rule is already the switch.") in clay
    restyle = " ".join(section(skill_md("camera"), "Restyle prompts for").split())
    assert "the colours or greys and what each marks" in restyle


# Every doc that states the grey gap rule must give the colour film's 0.15 beside it. Each doc task of the colour
# clay sweep appends its files here.
SWEEP_FILES = [
    "skills/layout/SKILL.md",
    "skills/layout/references/scripts.md",
    "agents/layout.md",
    "skills/composition/SKILL.md",
    "skills/composition/references/clay-values.md",
    "skills/composition/references/diagnosis.md",
    "skills/art-designer/SKILL.md",
    "skills/art-designer/references/STANDARDS.md",
    "skills/camera/SKILL.md",
    "skills/reviewer/SKILL.md",
    "skills/transitions/SKILL.md",
    "skills/transitions/references/catalogue.md",
    "skills/director/SKILL.md",
]
GAP_RULE = re.compile(r"0\.12|12-15|12 or more|(?<![\d.])12(?!\d)[^.\n]{0,40}\b(grey|gap|apart|steps?)\b", re.I)
COLOUR_FILM_RULE = re.compile(r"0\.15|(?<![\d.])15(?!\d)|colour film", re.I)


def _units(text: str) -> list:
    """Each Markdown list item or table row on its own, otherwise each blank-line paragraph."""
    units = []
    for block in re.split(r"\n\s*\n", text):
        current = []
        for line in block.splitlines():
            if current and re.match(r"\s*(?:[-*] |\d+\. |\|)", line):
                units.append("\n".join(current))
                current = []
            current.append(line)
        if current:
            units.append("\n".join(current))
    return units


@pytest.mark.parametrize("path", SWEEP_FILES)
def test_clay_docs_state_the_colour_film_rule(path):
    """A passage that states the grey gap (0.12, 12-15, 12 or more, a 12 with a gap word) also states the colour
    film's rule. Pixel measures (grey levels) and sheet backgrounds are not the gap rule."""
    hits = [u for u in _units((PLUGIN / path).read_text(encoding="utf-8"))
            if GAP_RULE.search(u) and "grey levels" not in u and not ("light grey" in u and "sheet" in u)
            and not COLOUR_FILM_RULE.search(u)]
    assert not hits, f"{path}: the grey gap rule without the colour film's 0.15:\n" + "\n---\n".join(hits)


def _composition(name: str) -> str:
    return " ".join((SKILLS / "composition" / name).read_text(encoding="utf-8").split())


def test_composition_premise_is_colour_labels_value_edges():
    why = section((SKILLS / "composition" / "references" / "clay-values.md").read_text(encoding="utf-8"),
                  "Why values matter here")
    why = " ".join(why.split())
    assert "the clay labels identity with colour; brightness still carries edges and the focal hierarchy" in why
    assert "the clay offers no colour" not in why
    assert "The clay carries value and shape only" not in skill_md("composition")


def test_composition_colours_characters_and_props_not_the_set():
    steps = " ".join((SKILLS / "composition" / "references" / "clay-values.md").read_text(encoding="utf-8").split())
    assert "give each character and prop one plain colour name; the set stays in neutral greys" in steps
    text = _composition("SKILL.md")
    assert "a named colour for each character and prop" in text
    assert "one named colour) per element" not in text
    assert "a colour for each character and prop" in " ".join(skill_md("layout").split())
    assert "The set stays in neutral greys" in skill_md("layout")  # already true on main: layout is the reference
    assert "its own role and grey or colour" not in steps
    assert "its own role and grey or colour" not in " ".join(skill_md("layout").split())


def test_composition_gives_both_gap_rules():
    values = (SKILLS / "composition" / "references" / "clay-values.md").read_text(encoding="utf-8")
    thresholds = section(values, "Thresholds")
    for pair in ("Touching or overlapping elements", "Each depth plane against the next"):
        row = next(r for r in thresholds.splitlines() if pair in r)
        assert "12" in row and "15" in row and "colour film" in row and "grey film" in row, row
    flat = _composition("references/clay-values.md")
    assert "the clay comparison sees an edge only at 0.15 or more" in flat
    assert "hue alone gives no edge" in flat and "equal-brightness colours fuse" in flat


def test_diagnosis_has_the_equal_brightness_colour_row():
    rows = [r for r in (SKILLS / "composition" / "references" / "diagnosis.md").read_text(encoding="utf-8").splitlines()
            if r.startswith("| Two coloured elements fuse although their colours differ")]
    assert len(rows) == 1
    assert "equal brightness" in rows[0] and "0.15" in rows[0]


RESTYLE_SECOND_HALF = ("by giving every shape its real materials, colours and light, and keep every shape, its position "
                       "and size, every movement and its timing, the framing and the camera move exactly as in this video.")
GREY_RESTYLE = ("This grey clay video is a finished animation that has no materials yet; each shade of grey marks a "
                "different material. Turn it into <the locked style> " + RESTYLE_SECOND_HALF)


def _restyle_step() -> str:
    """Stage 2 step 4 of the art-designer skill, from its first line to the next numbered step."""
    m = re.search(r"^4\. Write `## Restyle sentence`.*?(?=^\d+\. )", skill_md("art-designer"), re.S | re.M)
    assert m, "no step 4 (Write `## Restyle sentence`) in stage 2"
    return m.group(0)


def test_restyle_sentences_share_the_tested_second_half():
    """Both forms keep the tested second half word for word; the grey one is unchanged; the colour one cannot be
    taken for the grey one (Part C's check tells them apart by "colour-coded" and "grey clay")."""
    quotes = re.findall(r"^\s*>\s*(.+)$", _restyle_step(), re.M)
    assert len(quotes) == 2, quotes
    for quote in quotes:
        assert quote.endswith(RESTYLE_SECOND_HALF), quote
    colour = [q for q in quotes if q.startswith("This colour-coded clay video")]
    grey = [q for q in quotes if q.startswith("This grey clay video")]
    assert grey == [GREY_RESTYLE] and len(colour) == 1, quotes
    assert "only labels" in colour[0] and "grey clay video" not in colour[0]


def test_art_designer_says_which_sentence_a_film_uses():
    step = " ".join(_restyle_step().split())
    for need in ("must match the film's clay kind",
                 "has any `colour` rule uses the colour sentence",
                 "keeps the grey sentence",
                 "a new film starts with the colour sentence",
                 "tests the colour sentence and the colour tie-lines together"):
        assert need in step, need
    assert "first 360p take" in step and "route pilot" in step


def test_clay_materials_name_set_greys_and_coloured_props():
    # sliced by hand: the section's example block holds a `## Clay materials` line, where section() would stop
    text = skill_md("art-designer")
    start = text.index("## Before stage 10: the clay materials")
    clay = " ".join(text[start:text.index("\n## Changing a reference", start)].split())
    for need in ("the blue box is the trunk",
                 "leave out the characters and the props they carry",
                 "into LOCATION for every shot in the set",
                 "Characters are tied once, in ACTION",
                 "A switch from grey to colour",
                 "rewrite the restyle sentence and every clay materials paragraph"):
        assert need in clay, need


def test_art_designer_attic_example_does_not_pair_blue_with_darker_grey():
    """Blue is 0.24 bright: against 0.25 walls (a 'darker grey') it fuses. The example's walls are a pale grey."""
    text = skill_md("art-designer")
    start = text.index("## Before stage 10: the clay materials")
    clay = text[start:text.index("\n## Changing a reference", start)]
    example = next(ln for ln in clay.splitlines() if ln.startswith("> "))
    assert "the blue box is the trunk" in example
    assert "darker grey" not in example and "the pale grey walls" in example
    attic = (PLUGIN / "src/story_shorts/templates/example/02_references/locations/example_attic/location.md"
             ).read_text(encoding="utf-8")
    paragraph = next(ln for ln in section(attic, "Clay materials").splitlines() if ln.startswith("> "))
    assert "the blue box under the round window" in paragraph and "darker grey" not in paragraph
    assert "the pale grey slopes" in paragraph


COLOUR_TIE_LINE = "The red figure is Mira, and she looks exactly like the reference images of Mira:"
GREY_TIE_LINE = "The light grey girl is Mira, and she looks exactly like the reference images of Mira:"


def test_camera_tie_lines_follow_the_films_clay_kind():
    """A tie-line names the colour the values file's rule gives (read from layout's legend), with a plain shape word,
    one per character and the same in every shot; a grey film keeps its grey line. The colour clay and its tie-lines
    are untested, so the first take tests them; the built example and the shots.json example use the colour form."""
    camera = skill_md("camera")
    restyle = section(camera, "Restyle prompts for")
    flat = " ".join(restyle.split())
    for need in (COLOUR_TIE_LINE, GREY_TIE_LINE,
                 "the values file's rule", "the colour legend in layout's `handoff.md`", "never invent",
                 "a plain shape word", "One tie-line per character", "the same colour in every shot",
                 "Three things were not part of the tested restyle", "the colour clay and its tie-lines",
                 "first 360p take", "together with the colour sentence", "route pilot"):
        assert need in flat, need
    action = next(ln for ln in restyle.splitlines() if ln.startswith("ACTION: "))
    assert action.startswith("ACTION: " + COLOUR_TIE_LINE), action
    assert "The yellow ball is the compass from its reference image;" in action
    shots = json.loads(re.search(r"```json\n(.*?)```", camera, re.S).group(1))["shots"]
    s04 = next(s for s in shots if s["id"] == "S04")
    assert s04["action"].startswith(COLOUR_TIE_LINE + " {MIRA}"), s04["action"]


def test_reviewer_checks_colours_and_values():
    text = skill_md("reviewer")
    clay = section(text, "Clay (stage 9)")
    bullet = next(ln for ln in clay.splitlines() if ln.startswith("- **Colours and values:**"))
    assert not any(ln.startswith("- **Greys:**") for ln in clay.splitlines())
    # both gaps on the 0-1 scale (not 12 pixel levels), and the value study for either film
    for need in ("at least 0.15 apart on the lit tiles in a colour film (0.12 in a grey film),",
                 "by a value study on request: ask layout for one when two look close;",
                 "each colour means one role in every shot",
                 "matches layout's legend", "`format=gray` is the tool's BT.601 luma"):
        assert need in bullet, need
    assert "the colours and greys of the render, not the current file" in clay


def test_reviewer_flags_a_coloured_set_in_a_colour_film():
    clay = section(skill_md("reviewer"), "Clay (stage 9)")
    bullet = " ".join(next(ln for ln in clay.splitlines() if ln.startswith("- **Colours and values:**")).split())
    assert "in a colour film the set is grey" in bullet
    assert "a coloured floor, wall or other set mass that is not a named prop is a finding for layout" in bullet


def test_reviewer_sends_a_take_in_the_clays_flat_colour_to_the_camera():
    takes = " ".join(section(skill_md("reviewer"), "A `blender` take against its clay").split())
    for need in ("A take that keeps a clay colour (a flat red figure)", "\"only labels\" did not land",
                 "the fix is the prompt (camera), not layout"):
        assert need in takes, need


def test_transitions_match_cut_uses_one_colour_and_brightness():
    text = " ".join(skill_md("transitions").split())
    for need in ("share one role, so the same colour and brightness (or their own grey), distinct from everything else",
                 "a flat colour or grey that nothing else uses, at least 0.15 from its neighbours in a colour film"):
        assert need in text, need
    catalogue = (SKILLS / "transitions" / "references" / "catalogue.md").read_text(encoding="utf-8")
    assert "same colour or grey" in catalogue


def test_director_offers_the_switch_to_colour_with_its_cost():
    text = " ".join(section(skill_md("director"), "9 Blocking and clay").split())
    assert "Switching a grey film to colour clay" in text
    for need in ("the director's offer", "the user's choice", "a new values file",
                 "rewriting the restyle sentence and every clay-materials paragraph",
                 "re-rendering every `blender` shot", "approving every clay again",
                 "no money, but every clay approval",
                 "the first render of any shot after the values file changes is colour",
                 "shots not rendered again stay approved on grey clay",
                 "the prompts check warns shot by shot"):
        assert need in text, need


def test_director_route_change_names_colour_shape_lines():
    text = " ".join(skill_md("director").split())
    assert "no clay-colour or grey-shape lines in the action" in text
    assert "Changing a role's grey or colour in `03_blender/clay-values.json` means rendering every shot that uses it again" in text


def _flat(text: str) -> str:
    return " ".join(text.split())


ONE_SHOT = "One continuous shot, no jump cuts."


def test_camera_every_prompt_follows_the_omni_reference():
    text = _flat(section(skill_md("camera"), "Every prompt"))
    assert "references/omni-prompting.md" in text
    assert "Mira says: " in text and "Mira thinks: " in text
    assert "no quotation marks" in text
    assert "quoted line becomes the colon form" in text
    assert "never go in a prompt" in text and "laid over the cut" in text
    assert "The narrator says: <line>" in text
    assert "exact words in quotes" in text
    assert "Positive wording" in text
    for neg in ("No dialogue", "No music", "No extra sound effects"):
        assert neg in text
    assert "at most two characters" in text and "three images" in text
    assert "outside the quotes" not in text


def test_camera_three_characters_keep_every_sheet_and_pose():
    text = _flat(section(skill_md("camera"), "Every prompt"))
    assert "The attach rule wins" in text
    assert "three or more characters" in text
    assert "every character's sheet first, then its closest pose, as the 6-image cap allows" in text
    assert "one 360p test" in text and "restage" in text
    row = _item_row(_item_rows(_omni_prompting()), "Reference images")["What we do"]
    assert "the attach rule wins" in row
    assert "every character's sheet first, then closest poses, as the 6-image cap allows" in row
    assert "restage" in row and "one 360p test" in row
    para = _paragraph(skill_md("reviewer"), "**Check the prompt before the take.**")
    assert "a third character" in para and "two-character limit" in para
    assert "three or more" in para and "no more than two characters' references" not in para


# The sound negatives the plugin's own prompt text uses: the camera skill, the prompt template and narration-styles.
SOUND_NEGATIVES = ("No dialogue, no voice-over.", "No music", "No extra sound effects", "No overlapping speakers",
                   "No words")


def test_negatives_are_for_sound_and_name_every_one_the_prompts_use():
    """The positive-wording rule allows negatives for sound only and names each one the template ships, in the
    camera skill and in the reference's Negatives row, so neither forbids the template's own audio lines."""
    template = (PLUGIN / "src" / "story_shorts" / "templates" / "project" / "05_prompts" / "prompt-template.md")
    template = _flat(template.read_text(encoding="utf-8"))
    for neg in ("No dialogue, no voice-over.", "No overlapping speakers.", "No words.", "No music."):
        assert neg in template, neg
    (rule,) = [l for l in section(skill_md("camera"), "Every prompt").splitlines()
               if l.startswith("- **Positive wording.**")]
    negatives = _item_row(_item_rows(_omni_prompting()), "Negatives")["What we do"]
    for where, text in (("camera SKILL.md", rule), ("omni-prompting.md", negatives)):
        assert "The only negatives are" not in text, where
        assert "only for sound" in text, where
        for neg in SOUND_NEGATIVES:
            assert neg in text, (where, neg)


def test_the_shipped_non_sound_negatives_are_named_as_exceptions():
    from story_shorts.backends import ROLES_REFS

    style = (PLUGIN / "src" / "story_shorts" / "templates" / "project" / "02_references" / "style" / "_template"
             / "style.md").read_text(encoding="utf-8")
    assert "No text, no watermark, no logos." in style and "Do not copy their backgrounds" in ROLES_REFS
    (rule,) = [l for l in section(skill_md("camera"), "Every prompt").splitlines()
               if l.startswith("- **Positive wording.**")]
    negatives = _item_row(_item_rows(_omni_prompting()), "Negatives")["What we do"]
    for where, text in (("camera SKILL.md", rule), ("omni-prompting.md", negatives)):
        assert "deliberate exceptions" in text, where
        assert "No text, no watermark, no logos." in text, where
        assert "Do not copy their backgrounds" in text, where
        assert "paid test take" in text, where


def test_camera_frames_prompts_end_with_one_continuous_shot():
    text = _flat(section(skill_md("camera"), "Prompts for `frames` shots"))
    assert ONE_SHOT in text
    assert "camera field ends with" in text


def test_camera_move_row_uses_the_word_map():
    row = next(l for l in skill_md("camera").splitlines() if l.startswith("| Move |"))
    assert "omni-prompting.md" in row and "word map" in row


def test_the_negatives_claim_is_not_a_fact():
    camera = _flat(skill_md("camera"))
    assert "Negatives are ignored" not in camera
    assert "a negative tends to draw what it names" in camera
    assert "Google's two pages disagree" in camera


def test_route_change_step_3_ends_the_camera_field_with_one_continuous_shot():
    para = _paragraph(skill_md("camera"), "**Leave the route when it does not hold.**")
    assert ONE_SHOT in para


def test_narration_styles_voice_blocks_use_the_colon_form():
    text = (SKILLS / "director" / "references" / "narration-styles.md").read_text(encoding="utf-8")
    assert 'says: "' not in text
    assert "says: <line>" in text
    assert "outside the quotes" not in text


GOOGLE_BEST_PRACTICES = "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/best-practice"


def test_narration_styles_cites_google_for_googles_advice():
    """The sentence that says Google advises the colon form links Google's own best-practices page, not a
    third-party blog."""
    text = (SKILLS / "director" / "references" / "narration-styles.md").read_text(encoding="utf-8")
    (sentence,) = [s for s in re.split(r"(?<=\.) (?=[A-Z])", text) if "Google advises" in s]
    assert GOOGLE_BEST_PRACTICES in sentence
    assert "veo3ai" not in sentence
    assert GOOGLE_BEST_PRACTICES in _omni_prompting()  # the same page the reference's Dialogue row quotes


REFERENCE_LINK = "../camera/references/omni-prompting.md"


def _restyle_step_text(text: str) -> str:
    """Step 4 of art-designer stage 2, up to the next numbered step."""
    i = text.index("4. Write `## Restyle sentence`")
    m = re.search(r"^\d+\. ", text[i + 1:], re.M)
    return text[i:i + 1 + m.start()] if m else text[i:]


def test_art_designer_restyle_step_points_to_the_reference():
    step = _restyle_step_text(skill_md("art-designer"))
    before_quote = step.split("\n   > ")[0]
    assert REFERENCE_LINK in before_quote
    assert "second half stays word for word" in before_quote
    assert "tested difference" in before_quote
    assert "simple prompts" in before_quote


def test_reviewer_checks_the_prompt_before_blaming_the_take():
    text = skill_md("reviewer")
    assert "check these seven, each a must-fix" in text
    para = _paragraph(text, "**Check the prompt before the take.**")
    assert REFERENCE_LINK in para
    assert "05_prompts/<shot>.md" in para
    for case in ("a cut in a `frames` shot", "words on screen from a spoken line", "a third character"):
        assert case in para
    for rule in ("One continuous shot, no jump cuts.", "colon form", "two-character limit"):
        assert rule in para
    assert "the camera's fix" in para
    assert "must-fix" not in para
    assert text.index("- **Props with a design:**") < text.index("**Check the prompt before the take.**")


def test_the_restyle_sentences_second_half_is_unchanged():
    half = (
        "keep every shape, its position and size, every movement and its timing, "
        "the framing and the camera move exactly as in this video"
    )
    assert half in skill_md("art-designer")
    assert half in (SKILLS / "camera" / "references" / "omni-prompting.md").read_text(encoding="utf-8")
    camera = skill_md("camera")
    assert "The camera move and the key beats, in words, with their times" in camera
    assert "edit task" in camera


BLENDER_SKILLS = SKILLS / "layout" / "references" / "blender-skills.md"
# each rule in the reader's own words around it; lowercase, matched against the lowercased reference
OUR_RULES = ("24 fps", "3 to 15 s", "never a whole-shot bezier conversion", "one scene camera per clip",
             "walks go to the frames route", "clay-values.json", "eyes and mouth", "append, never link",
             "absolute output paths", "studio light", "36 mm sensor", "story-shorts blender run",
             "skill:<skill>/<script>.py", "scenario's paid video flow", "seedance", "blender-mcp",
             "run_in_blender.py", "bx_rig.mannequin()", "rigify", "19 unbundled", "a geometry check, never the clay",
             "never plain python", "runs nothing paid", "a skill is bundled only if", "even one the skill tool lists",
             "bake and to-keys options together", "bake the cache for real", "draws the cloth at rest",
             "take the host's clay value", "a rule for the source collection or object does nothing",
             "the clay does not refuse a source with no rule", "comes back with it",
             "keep the source collection outside", "inherits it", "show_render = false", "the render profile, always",
             "separate real objects named for their role",
             "keeps the change only with its save option", "run them again after every rebuild",
             "only with aspect 1", "never with aspect 9/16", "clamps the lens to 14–85 mm",
             "that holds for the workbench clay only", "blender's default light grey",
             "in a shot with depth of field scatter nothing and instance nothing")


def _rules_rows() -> list[str]:
    """The body rows of the `## Our rules win` table: lines starting with `|` after its header and separator."""
    lines = [ln for ln in section(BLENDER_SKILLS.read_text(encoding="utf-8"), "Our rules win").splitlines()
             if ln.startswith("|")]
    assert len(lines) > 2 and re.fullmatch(r"\|(\s*:?-+:?\s*\|)+", lines[1].strip()), "no table under Our rules win"
    return lines[2:]


def test_blender_skills_reference_is_linked_and_complete():
    text = BLENDER_SKILLS.read_text(encoding="utf-8")
    assert "](references/blender-skills.md)" in skill_md("layout")
    assert "](../layout/references/blender-skills.md)" in skill_md("camera")
    agent_body = (PLUGIN / "agents" / "layout.md").read_text(encoding="utf-8").split("---", 2)[2]
    assert "references/blender-skills.md" in agent_body
    for heading in ("Contents", "When to use each skill", "Our rules win", "What does not exist here",
                    "Colour and QA renders"):
        assert re.search(rf"^## {re.escape(heading)}\s*$", text, re.M), heading
    vendored = sorted(p.name for p in SKILLS.iterdir() if p.is_dir() and p.name.startswith(VENDORED_PREFIXES))
    assert len(vendored) == 15
    for name in vendored:  # by exact name: blender-animation is inside scenario-blender-animation
        assert re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text), name


def test_blender_skills_reference_states_our_rules():
    text = BLENDER_SKILLS.read_text(encoding="utf-8").lower()
    for rule in OUR_RULES:
        assert "`" not in rule and rule == rule.lower(), rule
        assert rule in text, rule
    assert "if the skill tool does not list a skill, it is not bundled" not in text  # a user-level skill is listed too
    rows = _rules_rows()
    assert len(rows) == 12
    assert any("tools/" in row for row in rows) and any("eyes and mouth" in row.lower() for row in rows)


def _use_rows() -> list[str]:
    """The body rows of the `## When to use each skill` table."""
    lines = [ln for ln in section(BLENDER_SKILLS.read_text(encoding="utf-8"), "When to use each skill").splitlines()
             if ln.startswith("|")]
    assert len(lines) > 2, "no table under When to use each skill"
    return lines[2:]


def test_blender_skills_cloth_scatter_and_lens_advice_matches_the_vendored_code():
    """sim_setup's bake option only steps the frames (no ptcache bake), so the clay on twos draws an unbaked cloth
    at rest; scatter.py excludes its source collection, so scattered pieces draw in the target's value with no
    refusal, but only in the Workbench clay: with depth of field the clay renders in EEVEE and gives its material
    only to objects with a rule, so the pieces keep their source's own; lens_for_coverage divides the 36 mm by the
    aspect and clamps at 85 mm. The rows say so."""
    sim = (SKILLS / "blender-simulation" / "scripts" / "sim_setup.py").read_text(encoding="utf-8")
    assert "if rigid and to_keys" in sim and "ptcache" not in sim
    assert "lc.exclude = True" in (SKILLS / "blender-environment-kits" / "scripts" / "scatter.py").read_text(
        encoding="utf-8")
    clay = (PLUGIN / "src" / "story_shorts" / "blender_lib" / "scene.py").read_text(encoding="utf-8")
    assert "if uses_dof(scene):\n        _eevee(scene, flat, lit, background)" in clay  # flat: the objects with a rule
    blockout = (SKILLS / "scenario-blender-blockout" / "scripts" / "bx_blockout.py").read_text(encoding="utf-8")
    assert "sensor_height = sensor_width / aspect" in blockout and "hi=85.0" in blockout
    text = BLENDER_SKILLS.read_text(encoding="utf-8")
    rows = _use_rows()
    (sim_row,) = [r for r in rows if "story-shorts:blender-simulation" in r]
    assert "a cloth beat into its cache" in sim_row and "cloth or rigid-body beat to keys" not in sim_row
    assert "point_cache=mod.point_cache): bpy.ops.ptcache.bake(bake=True)`" in sim_row
    assert "`story-shorts clay <shot> --ones`" in sim_row
    (kit_row,) = [r for r in rows if "story-shorts:blender-environment-kits" in r]
    (gn_row,) = [r for r in rows if "story-shorts:blender-geometry-nodes" in r]
    for row in (kit_row, gn_row):
        assert "host's value" in row and "Workbench clay" in row and "depth of field" in row, row
    assert "trees or rocks scattered" not in kit_row
    para = next(p for p in text.split("\n\n") if p.startswith("**Scattered and instanced pieces"))
    for needle in ("scatter.py", "gn_builder.py", "export-points option", "the ground's value",
                   "Workbench clay only", "depth of field", "EEVEE", "realize option"):
        assert needle in para, needle
    assert "SET_<location>" in para and "collection.hide_render = True" in para
    run = next(p for p in text.split("\n\n") if p.startswith("**Running a skill's script.**"))
    assert "save option" in run and "rebuild" in run
    (lens_row,) = [r for r in _rules_rows() if "36 mm" in r]
    assert "`B.lens_for_coverage(distance, height, aspect=1)`" in lens_row
    (blockout_row,) = [r for r in rows if "B.lens_for_coverage" in r and "story-shorts:scenario-blender-blockout" in r]
    assert "aspect 1" in blockout_row


def test_quoted_vendored_rules_exist_upstream():
    """A quote in the second column is a verbatim span (12 characters or more) of the skill column one names."""
    quoted = 0
    for row in _rules_rows():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        assert len(cells) == 3, row
        quotes = re.findall(r'"([^"]{12,})"', cells[1])
        if not quotes:
            continue  # a rule no vendored text contradicts
        skill, _, place = cells[0].replace("`", "").partition(" ")
        assert skill.startswith(VENDORED_PREFIXES) and (SKILLS / skill).is_dir(), f"{cells[0]}: no such vendored skill"
        assert place.strip(), f"{cells[0]}: name the file the quote is in"
        upstream = [" ".join(p.read_text(encoding="utf-8").split())
                    for p in sorted((SKILLS / skill).rglob("*")) if p.suffix in (".md", ".py")]
        for quote in quotes:
            assert any(" ".join(quote.split()) in t for t in upstream), f"{skill} never says {quote!r}"
        quoted += 1
    assert quoted >= 5


def test_qa_check_runs_with_the_render_profile():
    """qa_check's default profile is game, which makes inverted normals, scale, UVs and weights errors: every
    example passes render after ` -- `, and the running paragraph says so."""
    source = (SKILLS / "blender-asset-qa" / "scripts" / "qa_check.py").read_text(encoding="utf-8")
    assert 'add_argument("--profile", default="game"' in source and re.search(r'^\s*"render":\s*dict\(', source, re.M)
    reference = BLENDER_SKILLS.read_text(encoding="utf-8")
    for name, text in (("blender-skills.md", reference), ("layout SKILL.md", skill_md("layout"))):
        runs = [span for span in code_spans(text) if COMMAND.search(span) and "qa_check.py" in span]
        assert runs, f"{name} gives no qa_check example"
        for span in runs:
            assert "--profile render" in span.partition(" -- ")[2], f"{name}: `{span}` runs the game profile"
    para = next(p for p in reference.split("\n\n") if p.startswith("**Running a skill's script.**"))
    assert "render profile" in para and "game profile" in para


def test_layout_no_longer_says_the_specialists_are_missing():
    text = skill_md("layout")
    assert "are not bundled and the clay does not need them" not in text
    para = _bullet(text, "- **Blender skills:**")
    assert "skill:" in para and "references/blender-skills.md" in para and "story-shorts rules win" in para


def test_playblast_advice_keeps_the_object_colours():
    """bx_review.playblast defaults to the Material colour type, which hides the clay's object colours, and
    blockout's playblast keeps that default: every playblast layout gives passes the Object colour type."""
    upstream = (SKILLS / "scenario-blender-expert" / "scripts" / "bx_review.py").read_text(encoding="utf-8")
    assert re.search(r'def playblast\([^)]*color_type="MATERIAL"\)', upstream)
    reference = BLENDER_SKILLS.read_text(encoding="utf-8")
    for name, text in (("blender-skills.md", reference), ("layout SKILL.md", skill_md("layout"))):
        calls = re.findall(r"bx_review\.playblast(\([^)]*\))?", text)
        assert calls, f"{name} names no playblast"
        for call in calls:
            assert 'color_type="OBJECT"' in call, f"{name}: bx_review.playblast{call} keeps the Material default"
    para = next(p for p in reference.split("\n\n") if p.startswith("**Never use blockout's playblast.**"))
    for avoid in ("Material colour type", "`CUT_`", "`B.solid_view()`", "headless playblast never reads it"):
        assert avoid in para, avoid


def test_credits_cover_every_vendored_skill():
    credits = (PLUGIN / "CREDITS.md").read_text(encoding="utf-8")
    for folder in sorted(p.name for p in SKILLS.iterdir() if p.is_dir() and p.name.startswith(VENDORED_PREFIXES)):
        assert re.search(r"(?<![\w-])" + re.escape(folder) + r"(?![\w-])", credits), f"CREDITS.md never names {folder}"
    for needle in ("b1354d7893b63bc0667f6b4bcae0f0ee1eaac99d", "9e2c3aa216bafc7561287b1dcd3a40a09e69f508",
                   "Copyright (c) 2026 EL4CTEO", "Copyright (c) 2026 Scenario Inc.", "_bpyx.py", "1.4.2"):
        assert needle in credits, needle
    assert "copied unchanged" in credits.lower()
    assert re.search(r"scenario-blender-blockout[^\n]*2026-10-16", credits)
    assert "EL4CTEO" in (PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8")
    readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
    vendored = sorted(p.name for p in SKILLS.iterdir() if p.is_dir() and p.name.startswith(VENDORED_PREFIXES))
    for folder in vendored:
        assert re.search(r"(?<![\w-])" + re.escape(folder) + r"(?![\w-])", readme), f"README.md never names {folder}"
    assert len(vendored) == 15 and "fifteen Blender skills" in " ".join(readme.split())


def test_camera_has_frames_from_the_shot_camera():
    camera = skill_md("camera")
    text = section(camera, "Frames from the shot camera")
    for needle in ("story-shorts clay S05 --stills", "Edit of the first attached image", "start frame", "--over",
                   '"chain": true', "real last frame"):
        assert needle in text, needle
    same_set = next(p for p in section(camera, "Stage 9").split("\n") if p.startswith("- **Same set.**"))
    assert "which is the start frame's own render when the camera is still" in same_set and "Frames from the shot camera" in same_set
    assert "- Stills: layout renders the first and last frame (story-shorts clay S05 --stills)" in camera
    # the fit test of a chained part 2 names a path: the real frame is not a frame job
    assert "story-shorts check-frame 04_frames/S05_base.png --over 03_blender/shots/S05/stills/S05_first.png" in text
    assert "check-frame S05_base " not in text and "qc/frames/04_frames_S05_base_over.png" in text
    # an edit job of a clay still gets the film's look only through use_style
    block = re.search(r"\*\*The two jobs:\*\*\s+```json\n(.*?)```", text, re.S).group(1)
    jobs = json.loads("[" + block + "]")
    assert [j["id"] for j in jobs] == ["S05_start", "S05_end"] and all(j["edit"] and j["use_style"] for j in jobs)
    # the start frame is made and approved before the end frame, in the first run and after new stills
    assert "frames --only S05_start --force" in text and "frames --only S05_end --force" in text
    ten = next(l for l in text.splitlines() if l.startswith("10. **New stills do not remake old frames.**"))
    assert "--only S05 --force" not in ten


def test_blender_need_and_sets_count_moving_frames_shots():
    setup = " ".join(section(skill_md("director"), "0 Setup").split())
    assert "A film with no `blender` shot can go on without Blender" not in setup
    assert "moving-camera `frames` shot" in setup
    look = " ".join(section(skill_md("art-designer"), "Stage 7").split())
    assert "A location with only `frames` shots gets no set" not in look
    assert "a `frames` shot moves its camera gets a blockout" in look


def test_layout_has_a_camera_only_blocking():
    layout = skill_md("layout")
    assert "a `frames` shot whose camera moves" in section(layout, "Stage 7: set blockouts")
    text = section(layout, "A camera-only blocking")
    for needle in ("--stills", "stills/", "no stand-ins", "never approved"):
        assert needle in text, needle
    assert "03_blender/shots/<shot>/stills/" in section(layout, "Files")


def test_director_builds_blockouts_for_moving_frames_shots():
    director = skill_md("director")
    assert "a `frames` shot whose camera moves" in section(director, "7 Locations")
    assert "a `frames` shot whose camera moves" in section(director, "9 Blocking and clay")


def test_reviewer_checks_the_frame_pair():
    reviewer = skill_md("reviewer")
    text = section(reviewer, "The frame checklist")
    for needle in ("Frame pair", "check-frame", "--over", "5 %", "must-fix"):
        assert needle in text, needle
    assert "--over" in section(reviewer, "Which check to run")
    assert "stills" in section(reviewer, "Clay (stage 9)") and "not a clay" in section(reviewer, "Clay (stage 9)")


def test_director_offers_an_omni_edit_with_its_estimate():
    director = " ".join(skill_md("director").split())
    rough = " ".join(section(skill_md("director"), "12 Rough cut").split())
    for word in ("Omni edit", "--dry-run", "free hand fix", "--fix <type>"):
        assert word in rough, word
    takes = " ".join(section(skill_md("director"), "11 Takes").split())
    assert "Edit or retake" in takes and "an edit keeps the source's motion" in takes
    assert "Edit the 720p keeper" in director


def test_camera_has_the_edit_or_retake_rule_and_the_resolution_rule():
    camera = skill_md("camera")
    stage = " ".join(section(camera, "Stage 11: takes").split())
    assert "Edit or retake" in stage and "--src" in stage
    for cmd in re.findall(r"`story-shorts edit [^`]*`", stage):  # a 360p test is never edited at 360p
        assert "T01" not in cmd or "--res 720p" in cmd, cmd
    assert "on the 720p keeper" in stage and "once-per-film" in stage
    edits = " ".join(section(camera, "Edits: fix a detail instead of rerolling").split())
    for word in ("Edit the keeper by default", "--res 720p", "unmeasured", "once per film", "Check every edit"):
        assert word in edits, word
    omni = (PLUGIN / "skills" / "camera" / "references" / "google-flow-omni.md").read_text(encoding="utf-8")
    assert "not yet measured" in " ".join(section(omni, "Edits: a fix on a kept take").split())


def test_reviewer_names_a_fix_type():
    reviewer = " ".join(skill_md("reviewer").split())
    for word in ("edit", "retake", "trim", "hand fix", "accept"):
        assert f"`{word}`" in reviewer, word
    assert "--fix <type>" in reviewer and "Each Fix item starts with its type word" in reviewer
    assert "A kept reject line shows the fix its flags suggest, marked `suggested`" in reviewer and "references/flaw-fixes.md" in reviewer
    assert "each with an optional fix type (`--fix`, or `--set-fix N TYPE` on one already logged" in (PLUGIN.parents[1] / "README.md").read_text(encoding="utf-8")


def test_editor_calls_ffmpeg_work_a_hand_fix():
    editor = " ".join(skill_md("editor").split())
    assert "a hand fix of yours" in editor and "hand fix in the cut" in editor
    assert "`edit` in this plugin means `story-shorts edit`" in editor
    assert "your own edit hides" not in editor


def test_stage_11_budgets_one_wrong_shape_retry_per_blender_keeper():
    director = skill_md("director")
    assert "one retry for each keeper whose call cannot set its output shape" in director and "US$13.20" in director and "US$4.32" in director
    assert "usually does" in director and "3 of 7" in director


def test_camera_retries_a_blender_wrong_shape_once_and_never_a_frames_one():
    camera = skill_md("camera")
    rules = section(camera, "Rules for the take log")
    rule = next(ln for ln in rules.splitlines() if ln.startswith("- A wrong-shape refusal"))
    assert "`frames` take" in rule and "do not retry" in rule
    assert "one retry" in rule and "--retry-shape 1" in rule and "second wrong shape in a row" in rule and "`frames` route" in rule
    assert "portrait-frame sentence" in camera
    assert "or `story-shorts edit` the failure" not in rule
    assert "an edit is not retried" in rule and "story-shorts edit ... --retry-shape 1" in rule
    assert "request can set the shape" in rule
    assert "recorded and left to `story-shorts check-clip`" in rule


def test_omni_docs_say_the_output_shape_of_an_edit_cannot_be_set():
    refs = SKILLS / "camera" / "references"
    flow = (refs / "google-flow-omni.md").read_text(encoding="utf-8")
    assert "**Output shape.**" in flow and "usually does" in flow and "OmniAPI.edit" in flow
    prompting = (refs / "omni-prompting.md").read_text(encoding="utf-8")
    assert "| Output frame shape on an edit |" in prompting


def test_art_designer_asks_for_positive_wording_in_every_pasted_paragraph():
    text = _flat(section(skill_md("art-designer"), "Your words in the restyle prompt"))
    assert "Write every paragraph that reaches a prompt in positive wording" in text
    for part in ("light states", "clay materials", "`## Locked description`", "`## Moving`", "`## Cannot`",
                 "the restyle sentence", "`story-shorts prompts`"):
        assert part in text, part
    assert "teeth" not in skill_md("art-designer")
    assert "positive wording" in _flat(section(skill_md("art-designer"), "Before stage 10: the clay materials"))


def test_camera_skill_and_reference_name_the_negatives_and_length_checks():
    rule = _flat(section(skill_md("camera"), "Every prompt"))
    negatives = _item_row(_item_rows(_omni_prompting()), "Negatives")["What we do"]
    edits = _item_row(_item_rows(_omni_prompting()), "Simple edit prompts")["What we do"]
    for where, text in (("camera SKILL.md", rule), ("omni-prompting.md", negatives)):
        assert "Three shipped negatives" in text, where
        assert "has no materials yet" in text, where
        assert "`story-shorts prompts` prints a `block` line at each negative outside VOICE and SOUND" in text, where
        assert "1,000 words" in text, where
    assert "1,000 words" in edits and re.search(r"is \d+ words", edits)


def test_camera_clay_checks_row_names_the_layout_feet_opt_out():
    line = next(l for l in skill_md("camera").splitlines() if l.startswith("| `clay_checks`"))
    assert "to exclude a part it cannot fix" in line and "`glide` and `float` are read by `check-clay` alone" in line
    assert '"glide": [' in line and '"float": [' in line and "slide flag only" in line
    assert "next `story-shorts clay`" in line and "must-fix flags" in line


def test_art_designer_states_the_image_model_notes():
    text = " ".join(section(skill_md("art-designer"), "The image model").split())
    for word in ("gemini-nano-banana-3", "14 reference images", "8K", "capital K", "US$0.07"):
        assert word in text, word
    unused = text[text.index("Do not use yet"):]
    for word in ("transparent", "layer", "mask", "grounding"):
        assert word in unused, word
    assert "US$0.07" in skill_md("director") and "US$0.13 each" not in skill_md("director")
    assert "US$0.13 an image)" not in skill_md("art-designer")


def test_reviewer_names_the_tone_flag_and_its_limits():
    takes = section(skill_md("reviewer"), "Takes (stage 11)")
    assert "`tone` (\"the exposure or colour of the whole frame jumps in one frame\")" in takes
    assert "step through every frame around it at full frame rate" in takes and "misses a slow ramp" in takes


# ---- look and light (#78) ----

PROJECT_TEMPLATE = PLUGIN / "src" / "story_shorts" / "templates" / "project"


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_director_plans_the_colour_script_at_stage_5():
    text = skill_md("director")
    stage5 = section(text, "5 Shot list, routes and transitions")
    flat = _flat(stage5)
    assert "02_references/style/colour-script.md" in flat and "`## Plan` table" in flat
    assert "From, Key, Move and Reason" in flat
    assert "`start`, `hold` or `change`" in flat
    assert "place, time, weather, turn, reality or inner" in flat
    assert "Changes fall only at scene or beat boundaries" in flat
    assert "Inside a scene a change is a light change" in flat and "written as a light state" in flat
    assert "names each shot's key in `mood`" in flat
    assert "the colour script, `01_story/timing.json`" in flat  # the hand-off to the camera
    assert "02_references/style/colour-script.md" in text.split("## The crew")[1]  # the director's own row


def test_director_stage_2_asks_for_the_base_grade_and_stage_7_for_keys():
    text = skill_md("director")
    assert "also gives the base grade: contrast, black level, saturation, grain and any filter" in _flat(
        section(text, "2 Look and voice lock"))
    stage7 = _flat(section(text, "7 Locations"))
    assert "words each key of the colour script as one paragraph and makes the key's image" in stage7
    assert "Each light state also gives its weather" in stage7
    assert "approves the look, the keys of the colour script, the light states with their weather" in stage7
    stage10 = _flat(section(text, "10 Prompts"))
    assert "warns when a shot names no key" in stage10 and "LIGHTING uses none of its location's light states" in stage10
    assert "Look and light:" in section(text, "11 Takes")


def test_story_structure_points_to_the_colour_script_instead_of_a_one_line_tip():
    text = (SKILLS / "director" / "references" / "story-structure.md").read_text(encoding="utf-8")
    assert "Plan colour in a colour script" in text and "Plan colour per beat" not in text
    visual = _flat((SKILLS / "director" / "references" / "visual-styles.md").read_text(encoding="utf-8"))
    assert "Leave out** lighting, time of day, weather, mood changes and camera" in visual
    assert "Give the base grade:" in visual


def test_art_designer_owns_the_base_grade_the_keys_and_the_weather():
    text = _flat(skill_md("art-designer"))
    assert "Give the base grade: contrast, black level, saturation, grain and any filter" in text
    assert "Leave lighting, time of day, weather, mood changes and camera out" in text
    assert "`MOOD_COLD_NIGHT`" in text and "`### <key>` in `style/colour-script.md`" in text
    assert "`02_references/style/colour-script/<key>.png`" in text
    assert "an edit job on `02_references/style/style-frame.png` that changes only the grade" in text
    assert "`MOOD_<KEY>` variable to `refs.json` only when the paragraph is filled and approved" in text
    assert "Use positive wording" in text
    assert "rain streaks the round window; the floorboards by the door are wet" in text
    assert "The panels run left to right in the order of the `### <State>` headings" in text
    assert "The key images, `color-keys.png` and the style guide go to the reviewer only, never to any video model" in text
    standards = _flat((SKILLS / "art-designer" / "references" / "STANDARDS.md").read_text(encoding="utf-8"))
    assert "Colour script keys" in standards and "`style/colour-script/<key>.png`" in standards
    assert "for the reviewer, never for a video model" in standards
    assert "the base grade" in standards and "weather and atmosphere" in standards


def test_camera_has_the_mood_field_and_pastes_it_after_the_style():
    text = skill_md("camera")
    row = next(line for line in text.splitlines() if line.startswith("| `mood` |"))
    assert '"{STYLE} {MOOD_WARM_ATTIC} {MOTION}"' in row
    for warning in ("names no key", "names an unknown key", "names one the colour script does not plan there",
                    "leaves the key's paragraph out of STYLE", "changes key inside a scene with no change planned"):
        assert warning in row, warning
    assert '"mood": "warm-attic"' in text and '"MOOD_WARM_ATTIC": "@02_references/style/colour-script.md#warm-attic"' in text
    flat = _flat(text)
    assert "STYLE is the base look, then the shot's mood key, then the motion feel, each pasted unchanged" in flat
    assert "STYLE: <{STYLE}> <{MOOD_WARM_ATTIC}> <{MOTION}>" in text
    assert "Paste the base look, the key and the light unchanged" in flat
    assert "warns when LIGHTING uses none of the location's states" in flat
    assert "STYLE and LIGHTING follow the same rule as a restyle" in flat  # the frames prompts
    for name in ("omni-prompting.md", "happywan-prompting.md"):
        assert "mood key" in _flat((SKILLS / "camera" / "references" / name).read_text(encoding="utf-8")), name


def test_layout_blocks_weather_only_where_it_changes_shapes():
    text = _flat(section(skill_md("layout"), "Light changes"))
    assert "Block weather only where it changes shapes the restyle must keep (snow cover, puddles)" in text
    assert "Rain in the air, fog, dust and smoke come from the LIGHTING words, not from the clay" in text
    assert "read the location's weather in `location.md`" in text


def test_reviewer_fills_the_look_and_light_lines():
    text = skill_md("reviewer")
    flat = _flat(text)
    assert "set continuity, look, light, logic and physics" in flat
    assert "`look` is the base look and the key's grade; `light` is the light and the weather" in flat
    assert "In the stills, also check these seven" in text
    assert "**Look and light (REQUIRED for every take, flags or none):**" in text
    assert "the STYLE line, the mood key's paragraph and image, the LIGHTING line and the location's colour key" in flat
    take = _paragraph(text, "VERDICT S04 T02: fix")
    assert "\nLook and light: stills every 0.5 s read against STYLE, key warm-attic (02_references/style/colour-script/warm-attic.png)" in take
    assert "**Look and light across shots (REQUIRED for every scene sheet):**" in text
    assert "`Look and light <scene> (<shots>):`" in flat and "Look and light attic (S03,S05,S09):" in text
    assert "`light`, medium from `[checks] light_step_medium` (4 L*) and high from `light_step_high` (8)" in flat
    assert "`look` for colour, medium" in flat and "The limits are provisional" in flat
    assert "not yet measured; calibration on real takes sets it" in flat
    continuity = _flat((SKILLS / "reviewer" / "references" / "continuity.md").read_text(encoding="utf-8"))
    assert "## Look and light across a scene" in continuity or "Look and light across a scene" in continuity
    assert "`planned_change`" in continuity


def test_editor_explains_a_look_or_light_jump_by_the_plan():
    text = _flat(skill_md("editor"))
    assert "a look or light jump (the `look` and `light` flags of `check-cuts`" in text
    assert "a jump that the colour script or a light change plans is not flagged" in text
    assert "limits are provisional" in text
    assert "Do not hide a look or light change that the colour script and the light states do not plan" in text


def test_templates_ask_for_the_base_grade_the_weather_and_the_mood():
    style = _flat((PROJECT_TEMPLATE / "02_references" / "style" / "_template" / "style.md").read_text(encoding="utf-8"))
    assert "base grade" in style and "colour-script.md" in style and "Keep lighting, weather and mood out" in style
    location = _flat((PROJECT_TEMPLATE / "02_references" / "locations" / "_template" / "location.md")
                     .read_text(encoding="utf-8"))
    assert "weather and atmosphere" in location and "in the order of the states below" in location
    prompt = (PROJECT_TEMPLATE / "05_prompts" / "prompt-template.md").read_text(encoding="utf-8")
    assert "{STYLE} {MOOD_<KEY>} {MOTION}" in prompt and "`mood`" in prompt
    assert "`mood`" in (PROJECT_TEMPLATE / "CLAUDE.md").read_text(encoding="utf-8")


def test_local_only_recheck_does_not_read_look_and_light():
    for name, heading in (("reviewer", None), ("camera", None)):
        text = " ".join(skill_md(name).split())
        assert "--local-only" in text and "does not" in text
    assert "no look and light text" in " ".join(skill_md("reviewer").split())
    assert "re-measure does not" in " ".join(skill_md("camera").split())


# Grouped takes (#79): several shots as one call, on a model whose record says it can cut within a take.

GROUP_TEST = SKILLS / "camera" / "references" / "grouped-takes-test.md"
SRC = PLUGIN / "src" / "story_shorts"


def _grouped(name: str = "camera") -> str:
    return section(skill_md(name), "Grouped takes")


def test_camera_says_when_to_group_and_when_to_keep_a_shot_alone():
    part = _grouped()
    when = _bullet_block(part, "- **When to group.**")
    for need in ("consecutive `frames` shots", "one scene", "colour script", "`blender`", "group_min_shot_s", "group_max_shots", "provisional",
                 "references", "one conversation", "one action across angles", "longest clip"):
        assert need in when, need
    alone = _bullet_block(part, "- **When to keep a shot alone.**")
    for need in ("hero beat", "hard effect", "retakes", '"solo": true', "--dry-run", "retake line"):
        assert need in alone, need
    assert "cannot cut" in part and "One take per shot stays the default" in part
    assert "references/grouped-takes-test.md" in part


def test_camera_group_rows_and_the_groups_object_are_in_the_shots_json_table():
    camera = skill_md("camera")
    group = next(line for line in camera.splitlines() if line.startswith("| `group` |"))
    assert "G01" in group and "consecutive" in group and "`frames`" in group
    solo = next(line for line in camera.splitlines() if line.startswith("| `solo` |"))
    assert "alone" in solo and "hero beat" in solo
    para = _paragraph(camera, "`groups` (top level, optional)")
    for need in ("`map`", "`attach`", "`setup`", "in `attach` order", "{VARIABLES}"):
        assert need in para, need


def test_camera_group_prompt_restates_each_character_and_writes_shared_text_once():
    how = _bullet_block(_grouped(), "- **How to write it.**")
    for need in ("Name every character", "in each shot", "one continuous shot", "no cuts", '"chain": true',
                 "groups.G01.map", "never in a member's action", "written once", "time range", "whole seconds"):
        assert need in how, need
    inputs = _bullet_block(_grouped(), "- **The group sends frames or references, never both.**")
    assert "start frame" in inputs and "words alone" in inputs


def test_camera_no_longer_puts_time_ranges_in_action_for_a_multi_shot_clip():
    camera = skill_md("camera")
    assert "in ACTION for a multi-shot clip" not in camera
    assert "has `story-shorts prompts` build the ranges from `dur`" in camera


def test_camera_group_takes_start_at_the_test_resolution_then_split_and_report_drift():
    block = _paragraph(skill_md("camera"), "**A group**")
    stage = skill_md("camera")[skill_md("camera").index("**A group**"):]
    stage = stage[:stage.index("### `story-shorts shot` refusals")]
    for need in ("story-shorts shot G01 --dry-run", "test_res", "--skip-test", "background", "many minutes",
                 "--recover", "one piece per shot", "cut_search_s", "piece 2 of 3", "_groups/", "cut_tol_s", "`trim`", "`head`",
                 "story-shorts check-clip G01", "check-clip G01 --take R01", "keeper per shot"):
        assert need in stage, need
    assert "suggests a `head`" in stage and "only" in stage
    assert block


def test_camera_group_retake_shows_both_costs_and_the_director_chooses():
    stage = skill_md("camera")
    retakes = _bullet_block(stage[stage.index("**A group**"):], "- **Retakes.**")
    for need in ("story-shorts shot S03 --alone", "--with-refs", "story-shorts shot G01", "story-shorts shot S03 --dry-run",
                 "both costs", "chain frame", "frames or references, not both", "The director chooses", "Never pick for the director"):
        assert need in retakes, need


def test_camera_refusals_and_the_take_log_cover_groups():
    camera = skill_md("camera")
    refusals = section(camera, "`story-shorts shot` refusals, and the way out of each")
    for need in ("a grouped shot run without `--alone`", "a group on a model that cannot cut within a take",
                 "members not consecutive", "a group of one shot", "a member that is not a `frames` shot",
                 "shorter with a start and an end frame", "no run at the test resolution yet", "`G01.md` missing or out of date", "story-shorts prompts"):
        assert need in refusals, need
    log = section(camera, "Rules for the take log")
    assert "A group's pieces are ordinary takes" in log and "one ✓ per shot" in log and "_groups/" in log
    report = section(camera, "Report back")
    assert "drift report" in report and "group check" in report


def test_camera_links_the_group_test_and_the_files_exist():
    assert "references/grouped-takes-test.md" in skill_md("camera")
    assert "references/grouped-takes.md" in _grouped()
    assert (SKILLS / "camera" / "references" / "grouped-takes.md").is_file()
    assert GROUP_TEST.is_file()
    assert "grouped-takes-test.md" in skill_md("director")


def test_director_names_the_group_column_the_group_estimate_and_the_retake_choice():
    director = skill_md("director")
    stage5 = section(director, "5 Shot list, routes and transitions")
    assert "Group column" in stage5 and "`G01`" in stage5
    groups = _bullet_block(stage5, "- **Groups.**")
    for need in ("one conversation", "hero beats", "colour script", "warns where the list and `shots.json` differ on `group`"):
        assert need in groups, need
    stage11 = section(director, "11 Takes")
    group = _bullet_block(stage11, "- **A group**")
    for need in ("whole call", "story-shorts shot G01 --dry-run", "retake line", "test_res", "before a group goes to the record's `keeper_res`",
                 "--alone", "story-shorts shot G01", "both costs", "## Decisions", "provisional"):
        assert need in group, need
    gate = section(director, "Cost gate: nothing paid runs without the user's yes to an estimate")
    assert "A group's estimate is for the whole call" in gate


def test_reviewer_requires_the_group_line_and_the_continuity_recipe():
    reviewer = skill_md("reviewer")
    takes = section(reviewer, "Takes (stage 11)")
    group = _bullet_block(takes, "- **Group (REQUIRED")
    for need in ("`Group:` line", "qc/groups/G01_R01.md", "planned and found", "early and late", "as strictly as the first",
                 "positions and screen direction", "`look` and `light`", "confirmed on stills"):
        assert need in group, need
    assert "Group:" in section(reviewer, "The verdict for the director")
    continuity = (SKILLS / "reviewer" / "references" / "continuity.md").read_text(encoding="utf-8")
    part = section(continuity, "Across a cut inside a take")
    for need in ("Identity, early and late", "Position", "Screen direction", "Look and light", "model sheet"):
        assert need in part, need
    for agent in ("camera", "reviewer"):
        text = (PLUGIN / "agents" / f"{agent}.md").read_text(encoding="utf-8")
        assert "group" in text.lower(), agent


def test_the_happywan_guide_has_the_grouped_take_rows_with_marks():
    rows = _item_rows(_happywan_prompting())
    for item, mark in (("Grouped take: when to group", "**second-hand**"),
                       ("Grouped take: what goes once and what goes in each range", "**described**"),
                       ("Grouped take: drift", "**measured**"),
                       ("Grouped take: one call against one by one", "**untested on our route**")):
        assert _item_row(rows, item)["Mark"] == mark, item
    text = _happywan_prompting()
    first = section(text, "What to test first")
    assert "grouped-takes-test.md" in first and "one by one" in first
    disagree = section(text, "Where the sources disagree")
    assert "we now send a run of shots as one grouped take" in disagree and "live test decides the caps" in disagree


def test_the_group_prompt_form_lives_in_a_neutral_page_and_the_model_files_point_to_it():
    refs = SKILLS / "camera" / "references"
    page = (refs / "grouped-takes.md").read_text(encoding="utf-8")
    form = section(page, "The group's prompt")
    for need in ("ONE TAKE:", "REFERENCES:", "SETUP:", "time range", "whole seconds", "Name each character in each shot",
                 "one continuous shot", "never both"):
        assert need in form, need
    assert "HappyWan" not in form and "HappyWan" not in section(page, "Retaking one shot of a group")
    assert "grouped-takes-test.md" in page
    prompting = _happywan_prompting()
    assert "ONE TAKE:" not in prompting and "grouped-takes.md" in section(prompting, "A group's prompt")
    assert "grouped-takes.md" in _happywan_facts() and "grouped-takes-test.md" in _happywan_facts()
    template = (PLUGIN / "src" / "story_shorts" / "templates" / "project" / "05_prompts" / "prompt-template.md").read_text(encoding="utf-8")
    assert "references/grouped-takes.md" in template and "happywan" not in template
    assert not (refs / "happywan-group-test.md").exists()


def test_camera_retake_and_recovery_say_what_a_lone_group_call_sends_and_how_to_split_again():
    stage = skill_md("camera")
    stage = stage[stage.index("**A group**"):]
    retakes = " ".join(_bullet_block(stage, "- **Retakes.**").split())
    for need in ("first shot of a reference group", "reference map", "no start frame and no chain frame"):
        assert need in retakes, need
    wait = " ".join(_bullet_block(stage, "- Start it in the background").split())
    for need in ("the split failed", "--recover R01 --res <test_res>", "no new call and no new spend"):
        assert need in wait, need


def test_the_facts_list_every_provisional_value_and_name_light_and_colour_as_78s():
    facts = section(_happywan_facts(), "Grouped takes")
    for need in ("PROVISIONAL_GROUP_SHOTS", "PROVISIONAL_GROUP_MIN_SHOT_S", "PROVISIONAL_CUT_MIN_STEP",
                 "PROVISIONAL_CUT_RATIO", "light_step_medium", "look_light.PROVISIONAL_LOOK_CHROMA", "look and light checks",
                 "cuts_in_take", "group_max_shots", "group_min_shot_s", "cut_tol_s", "cut_search_s", "US$4.50", "US$6.30",
                 "10 to 12 minutes", "new draw", "never both", "only the first shot", "only the last"):
        assert need in facts, need
    assert "- [Grouped takes](#grouped-takes)" in section(_happywan_facts(), "Contents")


@pytest.mark.parametrize("name,module", [("PROVISIONAL_GROUP_SHOTS", "model_table.py"),
                                         ("PROVISIONAL_GROUP_MIN_SHOT_S", "model_table.py"),
                                         ("PROVISIONAL_CUT_MIN_STEP", "group_take.py"),
                                         ("PROVISIONAL_CUT_RATIO", "group_take.py")])
def test_each_provisional_constant_the_facts_name_is_in_the_code(name, module):
    assert name in (SRC / module).read_text(encoding="utf-8")
    assert name in _happywan_facts()


def test_the_group_test_procedure_is_written_with_its_decision_rules():
    text = GROUP_TEST.read_text(encoding="utf-8")
    for need in ("STORY_SHORTS_LIVE", "STORY_SHORTS_LIVE_FILM", "STORY_SHORTS_LIVE_MAX_USD", "story-shorts shot G01 --dry-run",
                 "story-shorts shot S02 --alone", "story-shorts check-clip S01", "group_compare.py", "G01_comparison.md",
                 "provisional", "group_max_shots", "cut_tol_s", "PROVISIONAL_CUT_MIN_STEP", "light_step_medium",
                 "look_light.PROVISIONAL_LOOK_CHROMA", "tests/live/README.md", "## Decisions", "model_table.py",
                 "identity", "cost", "at least 3 groups", "cut_search_s", "Who reads what"):
        assert need in text, need
    assert "alibaba" not in text.lower(), "the procedure names no model route"


def test_group_docs_name_no_model_in_their_rules():
    """Behaviour comes from the model's record: the group rules in the skills say 'the model's record', and HappyWan
    appears only in the files that are about it."""
    camera_part = _grouped()
    assert "HappyWan" not in camera_part and "Omni" not in camera_part
    assert "HappyWan" not in _bullet_block(section(skill_md("director"), "11 Takes"), "- **A group**")
    assert "HappyWan" not in _bullet_block(section(skill_md("reviewer"), "Takes (stage 11)"), "- **Group (REQUIRED")
    director_group = _bullet_block(section(skill_md("director"), "11 Takes"), "- **A group**")
    for neutral in (camera_part, director_group):
        for figure in ("Prime", "US$4.50", "US$6.30", "10 to 12 minutes", "4 shots", "within 1 s", "more than 0.5 s"):
            assert figure not in neutral, figure


def test_frame_jobs_and_the_frame_checklist_carry_the_shots_look_and_light():
    camera, reviewer = skill_md("camera"), skill_md("reviewer")
    assert "A frame job for a shot with a mood key pastes the key's `{MOOD_<KEY>}` variable" in camera
    assert "warn, as advice only, when any image job built for a shot (its start frame, its end frame, or an edit of either)" in camera
    assert "No video model gets them" in camera
    assert "- **Look and light:** the frame's grade against the shot's mood key image" in reviewer
    assert "colour key panel for each light state the shot pastes, in order" in reviewer


def test_the_neutral_group_text_names_the_records_resolutions_and_caps_not_a_models_values():
    """A model with its own `test_res`, `keeper_res` and caps is told its own values: the text says which record field
    holds each, and quotes none."""
    camera = skill_md("camera")
    steps = section(camera, "Stage 11")
    steps = steps[steps.index("**A group** (a `frames` shot"):]
    rows = [ln for ln in camera.splitlines() if ln.startswith("| a group")]
    neutral = {
        "camera steps": steps,
        "camera refusal rows": "\n".join(rows),
        "director": _bullet_block(section(skill_md("director"), "11 Takes"), "- **A group**"),
        "camera section": _grouped(),
        "test procedure": GROUP_TEST.read_text(encoding="utf-8"),
        "README": next(ln for ln in (PLUGIN / "README.md").read_text(encoding="utf-8").splitlines() if "grouped takes" in ln),
    }
    assert len(rows) == 4
    for where, text in neutral.items():
        for figure in ("480p", "720p", "4 shots", "3 s a shot"):
            assert figure not in text, (where, figure)
    assert "test_res" in neutral["camera steps"] and "test_res" in neutral["test procedure"]
    assert "keeper_res" in neutral["director"] and "group_max_shots" in neutral["README"]


def test_any_frames_location_can_get_a_single_camera_blockout():
    """The frame-from-render procedure is not tied to camera motion: a location whose frames shots hold a still
    camera may have a single-camera blockout, and the four skills that spoke of 'no blockout' now say so."""
    for name in ("layout", "director", "art-designer", "camera"):
        text = skill_md(name)
        assert "single-camera blockout" in text, name
        assert "gets none" not in text and "needs no blockout, and its frames" not in text, name
        assert "gets no set; its frame jobs" not in text, name
    assert "-- attic C1" in _scripts_md()


def test_the_docs_send_a_wrong_shape_take_to_the_probe_of_its_own_route():
    """The camera skill names the probe of a take's route, and the director's stage 0 says doctor probes each route the
    film uses; the routes named are the ones `doctor --live --route` takes."""
    from story_shorts import doctor

    camera, director = skill_md("camera"), skill_md("director")
    assert "`story-shorts doctor --live --route frames`" in camera and "`--route image`" in camera
    assert "probes each route the film uses" in director
    for route in doctor.PROBES:
        assert f"`{route}`" in director, f"the director's stage 0 does not name the {route} probe"
