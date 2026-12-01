"""Character reference folders (02_references/characters/<name>/): which characters a text names, and their images.

Shared by `check-clip` (it shows the reviewer each named character's model sheet) and `frames` (it refuses an
image job that names a character without attaching any of that character's references)."""
import re
from pathlib import Path

from story_shorts.variables import read_md_section

CHARACTERS = "02_references/characters"
IMAGES = (".png", ".jpg", ".jpeg", ".webp")
POSE_SHEET = "pose-sheet.png"  # the poses the character uses in motion; the design's truth for movement
FALLBACK_SHEET = "character-sheet.png"


def character_dirs(root: Path) -> list:
    """Every character folder, sorted; folders that start with "_" (the template) are not characters."""
    base = Path(root) / CHARACTERS
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("_"))


def images_in(folder: Path) -> list:
    return sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in IMAGES)


def _words(name: str) -> str:
    return r"[\s_-]+".join(re.escape(w) for w in re.split(r"[\s_-]+", name.strip()) if w)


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
