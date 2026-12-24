"""What the brief says about the film (01_story/brief.md), and the one rule that follows from it: a film that is
photoreal or mixed, or has real people, needs a "route" and a "route_reason" on every generated shot.

    - **Film kind:** animated | photoreal | mixed
    - **Real people:** none | <character ids>
    - **Narration register:** <how the narrator speaks>

A value is read without its (parentheses), which hold the template's hint (the music mood drops only that hint, so the
user's own parentheses stay), and without backticks or bold. A brief with none of these lines needs nothing."""
import re
from pathlib import Path

from story_shorts import characters, folders, shot_fields

BRIEF = f"{folders.STORY}/brief.md"

MOOD_HINT = "(style, instruments and tempo, no artist or song names)"  # the brief template's own


def _line(root: Path, label: str, hint: str = r"\([^)]*\)") -> str:
    """The value of the brief's `**label:**` line without its markdown marks and what matches `hint` (by default
    anything in parentheses); "" when there is none."""
    try:
        text = (Path(root) / BRIEF).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    m = re.search(rf"^[ \t]*(?:[-*][ \t]+)?\*\*{label}:\*\*(.*)$", text, re.M | re.I)
    return re.sub(hint, "", characters.unmarked(m.group(1))).strip().rstrip(".").strip() if m else ""


def film_kind(root: Path) -> "str | None":
    """"animated", "photoreal" or "mixed"; None when the brief does not say (or still lists the choices)."""
    value = _line(root, "Film kind").lower()
    m = re.match(r"(animated|photo[- ]?real|mixed)", value)
    return re.sub(r"[- ]", "", m.group(1)) if m and not re.search(r"[/|]", value) else None


def narration_register(root: Path) -> "str | None":
    """The brief's narration register as written; None when the brief does not say."""
    return _line(root, "Narration register") or None


def music_mood(root: Path) -> str:
    """The brief's music mood as written, without the template's hint; "" when the brief does not say."""
    return _line(root, "Music / sound mood", re.escape(MOOD_HINT))


def _key(name: str) -> str:
    """A name as people write it: case, spaces, hyphens and underscores do not count."""
    return re.sub(r"[\s_-]+", "", name).casefold()


def _listed_people(root: Path) -> set:
    """The ids the brief's "Real people" line lists. A listed name is read as the folder it names ("Ann Lee" is
    ann-lee); one that names no folder stays as written."""
    value = _line(root, "Real people")
    if re.match(r"(none|no one|nobody|no|n/?a|-)(?=$|[\s,;.:])", value, re.I):  # "none, all invented"
        value = ""
    ids = {_key(d.name): d.name for d in characters.character_dirs(root)}
    return {ids.get(_key(n), n.strip()) for n in re.split(r"[,;]|\band\b", value) if n.strip()}


def _declared_people(root: Path) -> list:
    """The character folders whose character.md says `**Type:** real person`."""
    return [d for d in characters.character_dirs(root) if characters.is_real_person(d)]


def real_people(root: Path) -> set:
    """The ids of the real people in the film: those the brief's "Real people" line lists, and every character folder
    whose character.md says `**Type:** real person`."""
    return _listed_people(root) | {d.name for d in _declared_people(root)}


def _route_causes(root: Path) -> list:
    """Why this film needs a route and a reason on every shot, each naming the file that says so; [] when it needs
    none."""
    brief = []
    if (kind := film_kind(root)) in ("photoreal", "mixed"):
        brief.append(f"says the film is {kind}")
    if _listed_people(root):
        brief.append("lists real people")
    causes = [f"{BRIEF} {' and '.join(brief)}"] if brief else []
    causes += [f"{characters.CHARACTERS}/{d.name}/character.md says real person" for d in _declared_people(root)]
    return causes


def needs_route_reason(root: Path) -> bool:
    return bool(_route_causes(root))


def route_problems(root: Path, spec: dict) -> list[str]:
    """One line for each shot of `spec` (shots.json as read) that lacks the "route" or "route_reason" this film needs.
    [] for a film that needs none. Edit-only shots are not generated, so they need neither."""
    if not needs_route_reason(root):
        return []
    defaults = spec.get("defaults") if isinstance(spec.get("defaults"), dict) else {}
    out = []
    for raw in spec.get("shots", []):
        if not isinstance(raw, dict) or shot_fields.is_edit_only(raw):
            continue
        shot = {**defaults, **raw}
        missing = [f'no "{k}"' for k in ("route", "route_reason") if not str(shot.get(k) or "").strip()]
        if missing:
            out.append(f"{raw.get('id')}: {' and '.join(missing)}")
    return out


def route_refusal(root: Path, spec: "dict | None" = None) -> "str | None":
    """The text `prompts` and a paid `shot` refuse with while `route_problems` is not empty; None otherwise. `spec`
    defaults to the film's shots.json."""
    from story_shorts import look_light  # lazily: it pulls in the image libraries

    spec = look_light.read_spec(root) if spec is None else spec
    problems = route_problems(root, spec)
    if not problems:
        return None
    lacking: dict = {}  # what is missing -> the shots missing it, so a long film is not one line per shot
    for line in problems:
        sid, _, what = line.partition(": ")
        lacking.setdefault(what, []).append(sid)
    order = [str(s.get("id")) for s in spec.get("shots", []) if isinstance(s, dict)]
    return (f"{' and '.join(_route_causes(root))}, so every shot in {folders.PROMPTS}/shots.json needs a \"route\" "
            'and a "route_reason" (why that route): '
            + "; ".join(f"{shot_fields.shot_ranges(ids, order)}: {what}" for what, ids in lacking.items()))
