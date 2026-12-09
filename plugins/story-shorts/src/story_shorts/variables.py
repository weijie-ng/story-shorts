"""Prompt variables: "{NAME}" placeholders and "@file.md#Heading" values."""
import re
from pathlib import Path

from story_shorts import folders
from story_shorts.project import ProjectError


def read_md_section(root: Path, ref: str) -> str:
    """'@file.md#Heading' -> the quoted (> ...) text under that heading, joined with spaces."""
    path, _, heading = ref[1:].partition("#")
    try:
        lines = (Path(root) / path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        if path.replace("\\", "/").endswith("style/style.md"):
            fix = (f"copy {folders.STYLE}/_template/style.md to {folders.STYLE}/style.md "
                   "and fill in its Locked style section")
        else:
            fix = f"create {path} with a '## {heading}' section"
        raise ProjectError(f"{path} not found: {fix}") from None
    quoted, inside = [], False
    for line in lines:
        if line.startswith("#"):
            if inside:
                break
            inside = line.lstrip("#").strip().lower() == heading.strip().lower()
        elif inside and line.startswith(">"):
            quoted.append(line[1:].strip())
    text = " ".join(quoted).strip()
    if not text:
        raise ProjectError(f"No quoted text under '## {heading}' in {path}")
    if re.search(r"<[^>]+>", text):
        raise ProjectError(f"'## {heading}' in {path} still has a <placeholder>: fill it in first")
    return text


def resolve_variables(root: Path, variables: dict) -> dict:
    return {
        k: read_md_section(root, v) if isinstance(v, str) and v.startswith("@") else v
        for k, v in variables.items()
    }


def refs_of(variables: dict) -> dict:
    """{name: "@file.md#Heading"} for every variable whose value is a reference, before it is resolved."""
    return {k: v for k, v in variables.items() if isinstance(v, str) and v.startswith("@")}


def expand(text: str, variables: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: variables.get(m.group(1), m.group(0)), text)
