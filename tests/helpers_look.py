"""Writers for the look and light tests: a colour script, a location with light states, refs.json and style.md."""
import json
from pathlib import Path


def colour_script(root, rows, keys):
    """02_references/style/colour-script.md. `rows`: list of (from, key, move, reason). `keys`: {key: paragraph}."""
    lines = ["# Colour script: Test", "", "## Plan", "", "| From | Key | Move | Reason |", "|---|---|---|---|"]
    lines += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in rows]
    lines += ["", "## Keys", ""]
    for key, text in keys.items():
        lines += [f"### {key}", f"> {text}" if text else "", ""]
    path = root / "02_references/style/colour-script.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def location(root, name, states):
    """02_references/locations/<name>/location.md. `states`: {heading: paragraph}."""
    lines = [f"# Location: {name}", "", "## Lighting states used", "One heading per state.", ""]
    for heading, text in states.items():
        lines += [f"### {heading}", f"> {text}" if text else "", ""]
    folder = root / "02_references/locations" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "location.md").write_text("\n".join(lines), encoding="utf-8")
    return folder


def refs(root, variables):
    path = root / "02_references/refs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"variables": variables}), encoding="utf-8")
    return path


def style_md(root):
    path = root / "02_references/style/style.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Style: Test\n\n## Locked style\n> Soft clay look.\n", encoding="utf-8")
    return path


COLOUR_SCRIPT = "02_references/style/colour-script.md"
WARM = "Warm amber grade, lifted blacks, soft grain."
COLD = "Cold blue grade, deep blacks, fine grain."
DUSK = "Low orange light from the window."
NIGHT = "Blue moon light, lamp off."


def image_film(project, shots, jobs, **extra):
    location(project, "attic", {"Dusk": DUSK, "Night": NIGHT})
    colour_script(project, [("S01", "warm-attic", "start", ""), ("S03", "cold-night", "change", "turn")], {"warm-attic": WARM, "cold-night": COLD})
    refs(project, {"DUSK": "@02_references/locations/attic/location.md#Dusk",
                   "NIGHT": "@02_references/locations/attic/location.md#Night",
                   "MOOD_WARM_ATTIC": f"@{COLOUR_SCRIPT}#warm-attic"})
    from helpers import _shots
    _shots(project, shots, **extra)
    path = project / "04_frames/frames.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"variables_from": "02_references/refs.json", "jobs": jobs}), encoding="utf-8")
    from story_shorts.jobs import load_spec
    return load_spec(project, Path("04_frames/frames.json"))

