"""Character reference folders (02_references/characters/<name>/): which characters a text names, and their images.

Shared by `check-clip` (it shows the reviewer each named character's model sheet) and `frames` (it refuses an
image job that names a character without attaching any of that character's references)."""
import json
import re
from pathlib import Path

from story_shorts import folders
from story_shorts.variables import read_md_section

CHARACTERS = folders.CHARACTERS
IMAGES = (".png", ".jpg", ".jpeg", ".webp")
POSE_SHEET = "pose-sheet.png"  # the poses the character uses in motion; the design's truth for movement
FALLBACK_SHEET = "character-sheet.png"
MAX_SHEETS = 4  # model sheets sent to one review: more costs tokens and dilutes the check
# shots.json keys that are not text about the shot (style is the pasted style lock, which is not about a character)
NOT_TEXT_KEYS = {"id", "dur", "route", "mode", "style", "scene", "characters", "sheets", "variables", "clay_checks",
                 "mood", "group", "solo", "route_reason", "to_camera", "state_in", "state_out", "state_reason", "beats",
                 "motion_checks", "edit"}


def character_dirs(root: Path) -> list:
    """Every character folder, sorted; folders that start with "_" (the template) are not characters."""
    base = Path(root) / CHARACTERS
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("_"))


def unmarked(value: str) -> str:
    """A value typed in a markdown file without its backticks and bold or italic asterisks."""
    return re.sub(r"[`*]", "", value)


def character_type(folder: Path) -> str:
    """The `**Type:**` line of the folder's character.md, lower case; "" when there is none."""
    try:
        text = (Path(folder) / "character.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    m = re.search(r"^[ \t]*(?:[-*][ \t]+)?\*\*Type:\*\*[ \t]*(.*)$", text, re.M | re.I)
    return unmarked(m.group(1)).strip().lower() if m else ""


def is_real_person(folder: Path) -> bool:
    """True when the folder's character.md says `**Type:** real person` (the template's unfilled list of types does
    not)."""
    return character_type(folder).startswith("real person")


def images_in(folder: Path) -> list:
    return sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in IMAGES)


def _words(name: str) -> str:
    return r"[\s_-]+".join(re.escape(w) for w in re.split(r"[\s_-]+", name.strip()) if w)


def meant_to_look(wanted, who: str) -> bool:
    """Whether `to_camera` (as shot_fields.to_camera_ids reads it) covers `who`: a character's id, or a reply's words
    for one. Case, spaces, hyphens and underscores do not count. The one reading of it: off_lens on a clay or a driver
    and lens_look on a take both ask here."""
    return wanted is True or any(re.search(rf"\b{_words(n)}\b", who, re.I) for n in wanted or ())


def _display_name(folder: Path) -> str:
    """The name in `# Character: <Name> (...)` of the folder's character.md, "" when absent or still the placeholder."""
    md = folder / "character.md"
    if not md.is_file():
        return ""
    m = re.search(r"^#\s*Character:\s*([^\n(<]+)", md.read_text(encoding="utf-8"), re.M)
    return m.group(1).strip() if m else ""


def _locked(root: Path, folder: Path) -> str:
    try:
        return read_md_section(root, f"@{(folder / 'character.md').relative_to(root).as_posix()}#Locked description")
    except Exception:  # no file, no section or a placeholder: the name still matches
        return ""


def is_named(root: Path, folder: Path, text: str) -> bool:
    """True when `text` names the character: by its folder name, by the name in its character.md heading, or by
    its locked description pasted in (which is how a `{VARIABLE}` reaches an expanded prompt)."""
    names = [n for n in (folder.name, _display_name(folder)) if n]
    if any(re.search(rf"\b{_words(n)}\b", text, re.I) for n in names):
        return True
    locked = _locked(Path(root), folder)
    return len(locked) >= 20 and locked[:80] in re.sub(r"\s+", " ", text)


def clauses_naming(folder: Path, text: str):
    """The clauses of `text` (split at . ; , ! ? and line breaks) that hold the character's folder name or display
    name, each as (clause, name pattern). None when no name is written out (the character is matched only by its
    pasted locked description), because then the mentions cannot be told apart."""
    names = [n for n in (folder.name, _display_name(folder)) if n]
    pattern = "|".join(_words(n) for n in names)
    found = []
    for clause in re.split(r"[.;,!?\n]+", text):
        if re.search(rf"\b(?:{pattern})\b", clause, re.I):
            found.append((clause, pattern))
    return found or None


def named_characters(root: Path, text: str) -> list:
    """The character folders (with at least one image) that `text` names."""
    return [d for d in character_dirs(root) if images_in(d) and is_named(root, d, text)]


def model_sheets(root: Path, text: str, limit: int = 3) -> list:
    """Each named character's pose sheet, else its character sheet: the design the clip must keep."""
    out = []
    for d in named_characters(root, text):
        sheet = next((d / n for n in (POSE_SHEET, FALLBACK_SHEET) if (d / n).is_file()), None)
        if sheet:
            out.append(sheet)
    return out[:limit]


def _variable_definitions(root: Path, spec: dict) -> dict:
    """The raw (unresolved) variables of shots.json: the `variables_from` file's, then the file's own."""
    out = {}
    ref = spec.get("variables_from", f"{folders.REFERENCES}/refs.json")
    try:
        base = json.loads((Path(root) / ref).read_text(encoding="utf-8"))
        out.update(base.get("variables", {}))
    except (OSError, ValueError, AttributeError, TypeError):
        pass  # no shared variables: shots.json's own still count
    own = spec.get("variables")
    if isinstance(own, dict):
        out.update(own)
    return out


def _variable_folder(definition) -> str:
    """The character folder a variable's definition points into ("@02_references/characters/<name>/..."), else ""."""
    m = re.match(rf"@?(?:\./)?{re.escape(CHARACTERS)}/([^/#]+)/", str(definition).replace("\\", "/"))
    return m.group(1) if m else ""


def _entry_text(spec: dict, entry: dict) -> str:
    """The shot's own unexpanded text fields (its row over `defaults`), without the style lock."""
    defaults = spec.get("defaults") if isinstance(spec.get("defaults"), dict) else {}
    merged = {**defaults, **entry}
    return "\n".join(v for k, v in merged.items() if k not in NOT_TEXT_KEYS and isinstance(v, str))


def _mentioned(root: Path, text: str, variables: dict) -> list:
    """Character folders (with images) that `text` mentions, in order of first mention: by folder or display
    name, or through a {VARIABLE} that points into the folder."""
    found = []
    for d in character_dirs(root):
        if not images_in(d):
            continue
        spots = [m.start() for n in (d.name, _display_name(d)) if n
                 for m in [re.search(rf"\b{_words(n)}\b", text, re.I)] if m]
        spots += [m.start() for m in re.finditer(r"\{(\w+)\}", text)
                  if _variable_folder(variables.get(m.group(1), "")) == d.name]
        if spots:
            found.append((min(spots), d))
    return [d for _, d in sorted(found, key=lambda x: x[0])]


def shot_characters(root: Path, spec: dict, sid: str, prompt: str = "") -> list:
    """The character folders in shot `sid`, in order.

    The shot's `"characters"` list in shots.json when it has one (used as given; a name with no folder or no images
    is skipped with a printed note). Else the characters its own text names (see `_mentioned`), so the pasted style
    lock does not drag in the whole cast. Else, for a shot with no row in shots.json, the characters the expanded
    `prompt` names."""
    entry = next((s for s in spec.get("shots", []) if isinstance(s, dict) and s.get("id") == sid), None)
    if entry is None:
        return named_characters(root, prompt)
    listed = entry.get("characters")
    if isinstance(listed, list) and all(isinstance(n, str) for n in listed):
        out = []
        for name in listed:
            d = Path(root) / CHARACTERS / name
            if d.is_dir() and images_in(d):
                out.append(d)
            else:
                print(f"  note: {sid} lists character {name!r}, but {folders.CHARACTERS}/{name}/ has no images: skipped")
        return out
    if listed is not None:
        print(f'  note: {sid}: "characters" must be a list of character folder names: ignored')
    return _mentioned(root, _entry_text(spec, entry), _variable_definitions(root, spec))


def _sheet_of(sid: str, folder: Path, sheets: dict) -> "Path | None":
    """The model sheet for one character in one shot: the file the shot names in "sheets", else the pose sheet,
    else the character sheet. A named file that does not exist is a printed note and the fallback."""
    named = sheets.get(folder.name)
    if isinstance(named, str):
        if Path(named).name == named and (folder / named).is_file():
            return folder / named
        print(f"  note: {sid} names sheet {named!r} for {folder.name}, which is not in its folder: using the default sheet")
    return next((folder / n for n in (POSE_SHEET, FALLBACK_SHEET) if (folder / n).is_file()), None)


def shot_model_sheets(root: Path, spec: dict, sid: str, prompt: str = "", limit: int = MAX_SHEETS) -> list:
    """The model sheets to show the reviewer for shot `sid`: one per character (see `shot_characters`), each the
    sheet that fits the shot (see `_sheet_of`). Past `limit` sheets the rest are left out, and a note says whose."""
    entry = next((s for s in spec.get("shots", []) if isinstance(s, dict) and s.get("id") == sid), {})
    sheets = entry.get("sheets") if isinstance(entry.get("sheets"), dict) else {}
    out = []
    for d in shot_characters(root, spec, sid, prompt):
        sheet = _sheet_of(sid, d, sheets)
        if sheet:
            out.append(sheet)
        else:
            print(f"  note: {d.name} has no {POSE_SHEET} or {FALLBACK_SHEET}: no model sheet for it")
    if len(out) > limit:
        print(f"  note: {sid} has {len(out)} characters; model sheets sent for {limit}, left out: "
              + ", ".join(p.parent.name for p in out[limit:]))
    return out[:limit]
