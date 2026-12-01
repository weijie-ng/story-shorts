"""The crew skills: frontmatter, commands, links, length."""
import re
from pathlib import Path

import pytest

from conftest import PLUGIN
from story_shorts import cli
from story_shorts.status import STAGES

SKILLS = PLUGIN / "skills"
NAMES = ["director", "art-designer", "camera", "layout", "editor", "reviewer"]
CREW = ["art-designer", "camera", "layout", "editor", "reviewer"]
BANNED = ["Task tool", "spawn_agent", "subagent_type", "TodoWrite", "AskUserQuestion", "Bash tool"]
# a skill's own references/ (or a sibling skill's), never a project path such as 02_references/
LINK = re.compile(r"(?<![\w/.-])(?:\.\./[\w-]+/)?references/[\w/-]+\.(?:md|json|png|txt)")
COMMAND = re.compile(r"(?<![\w-])story-shorts\s+([A-Za-z][\w-]*)(.*)")


def skill_md(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


def all_docs() -> dict:
    """Every Markdown file our own skills ship: path -> text. The scenario-blender-* skills are vendored
    unchanged from scenario-labs/skills (MIT), so our flag and link rules do not apply to them."""
    docs = {
        p: p.read_text(encoding="utf-8")
        for p in sorted(SKILLS.rglob("*.md"))
        if not p.relative_to(SKILLS).parts[0].startswith("scenario-blender-")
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


def test_command_flags_exist():
    parser, _ = cli._build_parser()
    sub = next(a for a in parser._actions if a.dest == "command")
    for path, text in all_docs().items():
        for cmd, rest in commands(text):
            if cmd not in sub.choices:
                continue
            known = set(sub.choices[cmd]._option_string_actions)
            for flag in re.findall(r"(?<![\w-])(--[a-z][\w-]*)", rest):
                assert flag in known, f"{path.name}: `story-shorts {cmd}` has no {flag}"


def test_bare_flags_exist():
    """A backticked span with no `story-shorts <cmd>` in it (`--plain`, `--only P5 --force`) may only name
    flags that some subcommand, or the top-level parser, really has."""
    parser, _ = cli._build_parser()
    sub = next(a for a in parser._actions if a.dest == "command")
    known = set(parser._option_string_actions)
    for p in sub.choices.values():
        known |= set(p._option_string_actions)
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
    assert "only the cameras that `blender` shots use" in skill_md("art-designer")
    assert len(STAGES) == 14  # the pilot is a sub-step: the stage table keeps its rows


def test_layout_blockouts_only_where_a_blender_shot_uses_them():
    text = skill_md("layout")
    assert "One blockout per location that a `blender` shot uses" in text
    assert "One blockout per location:" not in text
    assert "only the plan cameras that `blender` shots use" in text


def test_omni_guide_states_its_basis():
    text = (SKILLS / "camera" / "references" / "google-flow-omni.md").read_text(encoding="utf-8")
    assert "Field results (December 2026" in text
    assert "not yet measured" in text and "Files API" in text
