"""Prop reference folders (02_references/props/<name>/): which props a text names, and each prop's locked description.

Shared by `prompts` (it warns when an action names a prop whose description is not in the prompt), `shot` (it warns
when the image cap drops a named prop's picture) and `check-clip` (it shows the reviewer each named prop's design)."""
import contextlib
import io
import re
from pathlib import Path

from story_shorts import folders
from story_shorts.characters import _words
from story_shorts.variables import read_md_section

HERO = "hero.png"
LOCKED = "Locked description"


def prop_dirs(root: Path) -> list:
    """Every prop folder, sorted; folders that start with "_" (the template) are not props."""
    base = Path(root) / folders.PROPS
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("_"))


def prop_display_name(folder: Path) -> str:
    """The name in `# Prop: <Name> (...)` of the folder's prop.md, "" when absent or still the placeholder."""
    try:
        md = (Path(folder) / "prop.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    m = re.search(r"^#\s*Prop:\s*([^\n(<]+)", md, re.M)
    return m.group(1).strip() if m else ""


def prop_locked(root: Path, folder: Path) -> str:
    """The prop's `## Locked description`, whitespace squeezed. "" when there is no file or section, or the text
    still holds a <placeholder>."""
    try:
        ref = f"@{(Path(folder) / 'prop.md').relative_to(root).as_posix()}#{LOCKED}"
        return re.sub(r"\s+", " ", read_md_section(Path(root), ref)).strip()
    except Exception:  # ProjectError, OSError, a path outside the root: no description to check
        return ""


def name_pattern(name: str) -> str:
    """A regex for `name` as words write it: its words split by spaces, "_" or "-", one or several of it."""
    return _words(name) + ("(?:es)?" if re.search(r"(?:[sxz]|ch|sh)$", name, re.I) else "s?")


def prop_names(folder: Path) -> list:
    """What a prop is called: its folder name and the name in its prop.md heading."""
    return [n for n in (folder.name, prop_display_name(folder)) if n and re.search(r"\w", n)]


def is_named(folder: Path, text: str, plural: bool = True) -> bool:
    """True when `text` holds one of the prop's names. `plural` False takes the name only as it is written: with -s or
    -es it is also how a verb reads ("she watches" for a prop called watch)."""
    form = name_pattern if plural else _words
    return any(re.search(rf"\b{form(n)}\b", text, re.I) for n in prop_names(folder))


def named_props(root: Path, text: str) -> list:
    """The prop folders that `text` names: by folder name or by the name in the prop.md heading (whole words, the
    plural too; "brass compass" matches the folder brass-compass), or by its locked description pasted in, which is
    how a `{VARIABLE}` reaches an expanded prompt."""
    return [d for d in prop_dirs(root) if is_named(d, text) or described_in(root, d, text)]


def described_in(root: Path, folder: Path, text: str) -> bool:
    """True when the prop's locked description (its first 40 characters) is in `text`."""
    locked = prop_locked(root, folder)
    return bool(locked) and locked[:40] in re.sub(r"\s+", " ", text)


def shot_action(root: Path, sid: str) -> str | None:
    """The shot's expanded action from the shot list (05_prompts/shots.json, built as `prompts` builds it).
    None when there is no shot list, no entry for the shot, no action, or the list cannot be read."""
    from story_shorts import prompts  # lazily: prompts imports this module
    from story_shorts.variables import expand

    try:
        with contextlib.redirect_stdout(io.StringIO()):  # _load warns about a missing variables file; not here
            spec = prompts._load(Path(root), Path(prompts.SHOTS_FILE))
        raw = next(x for x in spec["shots"] if x.get("id") == sid)
        action = {**spec.get("defaults", {}), **raw}.get("action")
        return expand(action, spec["variables"]) if isinstance(action, str) and action.strip() else None
    except Exception:  # ProjectError, OSError, odd shapes, StopIteration: fall back to the whole prompt
        return None


def shot_props(root: Path, shot) -> list:
    """The props a shot names: matched on its action when it has one, else on its whole prompt. Camera
    directions and other fields never name a prop ("camera" in a camera line is not the camera prop)."""
    action = shot_action(root, shot.id)
    return named_props(root, action if action is not None else shot.prompt)
