"""Test helpers for approvals that record their inputs: characters with a character.md and a shots.json using them."""
import json
from pathlib import Path

from PIL import Image

CHARACTER_MD = """# Character: {name}

## User notes
- 2025-01-01: "keep the scarf red"

## Locked description

> {name}, a small figure with a red scarf.

## Proportions
- **Head height to full body height:** 0.4 (240 / 600 px)

## Moving
- the head turns at most 45 degrees from the body.

## Cannot
- has no tail: never wags one.

## Never changes
- the scarf stays red.
"""


def write_character(root, name) -> Path:
    """02_references/characters/<name>/ with a character.md (every rule section) and a portrait."""
    folder = Path(root) / "02_references" / "characters" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "character.md").write_text(CHARACTER_MD.format(name=name), encoding="utf-8")
    Image.new("RGB", (40, 40), (9, 9, 9)).save(folder / "portrait.png")
    return folder


def edit_rule(root, name, old, new) -> Path:
    """Replace `old` with `new` in the character's character.md."""
    md = Path(root) / "02_references" / "characters" / name / "character.md"
    text = md.read_text(encoding="utf-8")
    assert old in text
    md.write_text(text.replace(old, new), encoding="utf-8")
    return md


def write_cast(root, rows: dict) -> None:
    """`rows` = {shot id: [character folder names]}: the folders, and 05_prompts/shots.json listing them."""
    for names in rows.values():
        for name in names:
            if not (Path(root) / "02_references" / "characters" / name).is_dir():
                write_character(root, name)
    (Path(root) / "05_prompts").mkdir(parents=True, exist_ok=True)
    (Path(root) / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [{"id": sid, "characters": names} for sid, names in rows.items()]}), encoding="utf-8")
