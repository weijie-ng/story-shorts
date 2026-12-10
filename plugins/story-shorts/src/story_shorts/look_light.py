"""Look and light across shots: the colour script, the light states of a location, and the cut comparison.

One rule holds for every property that must hold across a scene or the whole film: its owner writes it once, the
camera pastes it into the prompt, it is attached as a reference image where one exists, and QC checks the take
against that same text and image. Base look, mood key, light and weather are four cases of it.

This module holds what `prompts`, `check-clip`, `check-cuts` and the group check share:
- the colour script (`02_references/style/colour-script.md`): a Plan table and one quoted paragraph for each key;
- the location folder of a shot and the light states of its `location.md`;
- `Rules`, the advisory checks that do not depend on the video model (declared in CHECKS, run by `prompt_checks.COMMON`), and `ImageRules`, the same rule for every image job built
  for a shot (a start frame, an end frame, an edit of either), run by `prompt_checks.image_warnings`;
- the comparison of look and light between two frames, takes or pieces, with limits that are provisional until
  they are calibrated on real cuts (see tests/live/README.md)."""
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from story_shorts import folders
from story_shorts.project import ProjectError
from story_shorts.prompt_check_types import Check, Finding
from story_shorts.review import Flag
from story_shorts.shotfile import SHOT_ID
from story_shorts.variables import read_md_section, refs_of

COLOUR_SCRIPT = f"{folders.STYLE}/colour-script.md"
COLOUR_KEY_DIR = f"{folders.STYLE}/colour-script"
STYLE_FRAME = f"{folders.STYLE}/style-frame.png"
COLOUR_KEYS_IMAGE = "color-keys.png"
STATES_HEADING = "Lighting states used"
MOVES = ("start", "hold", "change")
REASONS = ("place", "time", "weather", "turn", "reality", "inner")
# Provisional: set from reasoning, not from real cuts. Replace them with the calibration (tests/live/README.md).
PROVISIONAL_LIGHT_DL = 12.0  # L* (0 to 100): a brightness jump this big at a cut inside one scene is flagged
PROVISIONAL_LOOK_CHROMA = 10.0  # sqrt(da^2 + db^2): a colour jump this big at such a cut is flagged
KEY_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_STATE_REF = re.compile(rf"@{re.escape(folders.LOCATIONS)}/([^/#]+)/location\.md#(.+)")
_VARIABLE = re.compile(r"\{(\w+)\}")
_PLACEHOLDER = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class Row:
    from_shot: str  # "S06"
    key: str  # "cold-night"
    move: str  # one of MOVES, lower case; "" if the cell was blank
    reason: str  # one of REASONS, lower case, or ""


@dataclass(frozen=True)
class ColourScript:
    path: str  # COLOUR_SCRIPT
    rows: tuple  # of Row, in file order
    keys: tuple  # key names under "## Keys" (the "### name" headings), in file order
    unread: tuple = ()  # the From cells of Plan table rows that were skipped because they are not a shot id
    short: tuple = ()  # the From cells of Plan table rows that have a shot id but too few cells to be a row


def _cells(line: str) -> list:
    return [c.strip().strip("`*").strip() for c in line.strip().strip("|").split("|")]


def _heading(line: str) -> tuple:
    """(level, text) of a Markdown heading line, else (0, "")."""
    m = re.match(r"(#+)\s*(.*?)\s*$", line)
    return (len(m.group(1)), m.group(2)) if m else (0, "")


def load(root) -> "ColourScript | None":
    """None when 02_references/style/colour-script.md does not exist. Never raises for a bad table: a row
    with a From that is not a shot id is skipped (its From cell goes to `unread`), and one with a shot id but too few cells is skipped (its From cell goes to `short`). Raises ProjectError only when the file exists but cannot be read."""
    path = Path(root) / COLOUR_SCRIPT
    if not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise ProjectError(f"{COLOUR_SCRIPT} cannot be read: {e}") from None
    rows, keys, unread, short, section, head = [], [], [], [], "", None
    for line in lines:
        level, text = _heading(line)
        if level:
            section = text.lower() if level == 2 else section
            if level == 2:
                head = None
            elif level >= 3 and section == "keys" and text and not _PLACEHOLDER.search(text):
                keys.append(text)
            continue
        if section != "plan" or not line.strip().startswith("|"):
            continue
        cells = _cells(line)
        if cells[0].lower() == "from":
            head = [c.lower() for c in cells]
            continue
        if len(cells) < 2 and re.fullmatch(SHOT_ID, cells[0]):
            short.append(cells[0])
            continue
        if len(cells) < 2 or not re.fullmatch(SHOT_ID, cells[0]):
            if cells[0] and not re.fullmatch(r"[-:\s]*", cells[0]):  # not a blank or a |---| divider row
                unread.append(cells[0])
            continue
        cols = dict(zip(head or ["from", "key", "move", "reason"], cells))
        rows.append(Row(cols.get("from", cells[0]), cols.get("key", ""), cols.get("move", "").lower(),
                        cols.get("reason", "").lower()))
    return ColourScript(COLOUR_SCRIPT, tuple(rows), tuple(keys), tuple(unread), tuple(short))


def key_text(root, key: str) -> str:
    """The key's quoted paragraph, via variables.read_md_section(root, f"@{COLOUR_SCRIPT}#{key}"). "" when the
    key has no heading, no quoted text, or still has a <placeholder> (ProjectError is caught here)."""
    try:
        return read_md_section(Path(root), f"@{COLOUR_SCRIPT}#{key}")
    except (ProjectError, OSError, UnicodeDecodeError):
        return ""


def mood_variable(key: str) -> str:
    """'cold-night' -> 'MOOD_COLD_NIGHT'."""
    return "MOOD_" + re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_").upper()


def key_image(root, key: str) -> "Path | None":
    """02_references/style/colour-script/<key>.png when the file exists, else None."""
    path = Path(root) / COLOUR_KEY_DIR / f"{key}.png"
    return path if path.is_file() else None


def read_spec(root) -> dict:
    """05_prompts/shots.json as a dict with a "shots" list. {"shots": []} when the file is missing, not JSON or
    not that shape. Never raises (the callers are advisory)."""
    try:
        spec = json.loads((Path(root) / folders.PROMPTS / "shots.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"shots": []}
    if not isinstance(spec, dict) or not isinstance(spec.get("shots"), list):
        return {"shots": []}
    return spec


def _shots(spec: dict) -> list:
    shots = spec.get("shots") if isinstance(spec, dict) else None
    return [s for s in shots if isinstance(s, dict)] if isinstance(shots, list) else []


def merged(spec: dict, sid: str) -> dict:
    """{**spec["defaults"], **the shot} for shot `sid`; {} when there is no such shot."""
    defaults = spec.get("defaults") if isinstance(spec.get("defaults"), dict) else {}
    shot = next((s for s in _shots(spec) if s.get("id") == sid), None)
    return {**defaults, **shot} if shot is not None else {}


def order(spec: dict) -> list:
    """The shot ids in shots.json order."""
    return [s["id"] for s in _shots(spec) if isinstance(s.get("id"), str)]


def planned_row(cs: ColourScript, spec: dict, sid: str) -> "Row | None":
    """The row in effect at shot `sid`: the last row whose from_shot is at or before `sid` in shots.json order.
    Rows naming a shot that is not in shots.json are ignored. None when no row applies."""
    index = {s: i for i, s in enumerate(order(spec))}
    if sid not in index:
        return None
    best = None
    for row in cs.rows:
        if row.from_shot in index and index[row.from_shot] <= index[sid] \
                and (best is None or index[row.from_shot] >= index[best.from_shot]):
            best = row
    return best


def colour_change(root, spec: dict, a_id: str, b_id: str) -> "Row | None":
    """The colour-script row marked change that starts at a shot after the earlier of `a_id` and `b_id` up to and
    including the later (film order is shots.json order; the two may be given in either order), else None. They
    need not be neighbours. No colour script, or a or b not in shots.json: None.
    A caller that groups shots may let a group span a change of place when this returns a row whose reason is "place"."""
    try:
        cs = load(root)
    except ProjectError:
        return None
    index = {s: i for i, s in enumerate(order(spec))}
    if cs is None or a_id not in index or b_id not in index:
        return None
    lo, hi = sorted((index[a_id], index[b_id]))
    for row in cs.rows:
        if row.move == "change" and row.from_shot in index and lo < index[row.from_shot] <= hi:
            return row
    return None


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def location_dir(root, scene, need: str = "") -> "Path | None":
    """The folder under 02_references/locations/ that a shot's "scene" names. Found by name, then by name read
    without case, spaces and punctuation, then as the one folder whose name holds the scene or is held by it.
    A folder whose name starts with "_" is never found. With `need`, only folders holding that file count.
    None when there is none or two fit. (Moved from check_cuts.establishing_image; same rules.)"""
    if not isinstance(scene, str) or not _norm(scene):
        return None
    base = Path(root) / folders.LOCATIONS
    if not base.is_dir():
        return None
    names = sorted(d.name for d in base.iterdir()
                   if d.is_dir() and not d.name.startswith("_") and (not need or (d / need).is_file()))
    want = _norm(scene)
    for hits in ([n for n in names if n == scene], [n for n in names if _norm(n) == want],
                 [n for n in names if _norm(n) and (want in _norm(n) or _norm(n) in want)]):
        if len(hits) == 1:
            return base / hits[0]
        if hits:
            return None
    return None


def _variable_refs(root, spec: dict) -> dict:
    """{name: "@file.md#Heading"} for the film's variables, unresolved. A spec as prompts._load returns it carries
    them in "variable_refs"; a raw shots.json is read through its "variables_from" file and its own "variables"."""
    if isinstance(spec.get("variable_refs"), dict):
        return dict(spec["variable_refs"])
    refs = {}
    ref_file = spec.get("variables_from") or f"{folders.REFERENCES}/refs.json"
    try:
        base = json.loads((Path(root) / ref_file).read_text(encoding="utf-8"))
        if isinstance(base, dict) and isinstance(base.get("variables"), dict):
            refs.update(refs_of(base["variables"]))
    except (OSError, ValueError):
        pass
    own = spec.get("variables")
    if isinstance(own, dict):
        refs.update(refs_of(own))
    return refs


def _lighting_refs(root, spec: dict, sid: str) -> list:
    """[(variable name, location folder name, state heading)] for each {NAME} in the shot's own `lighting` text whose
    variable points at a state in a location.md, in text order, each use kept (a shot can return to a state)."""
    lighting = merged(spec, sid).get("lighting")
    if not isinstance(lighting, str):
        return []
    refs, out = _variable_refs(root, spec), []
    for name in _VARIABLE.findall(lighting):
        m = _STATE_REF.fullmatch(refs[name]) if name in refs else None
        if m:
            out.append((name, m.group(1), m.group(2).strip()))
    return out


def light_states(root, spec: dict, sid: str) -> list:
    """The light-state headings, as written in location.md (for example "Dusk"), that the shot's own `lighting`
    text pastes, in text order. Read from the raw text: each {NAME} in merged(spec, sid)["lighting"] whose
    variable is defined as "@02_references/locations/<folder>/location.md#<Heading>" gives <Heading>. Variables
    come from refs.json (spec["variables_from"], else 02_references/refs.json) and spec["variables"], unresolved.
    Only a state repeated straight after itself (compared without case) is collapsed, so a shot that goes back
    to an earlier state lists it again: Dusk, Lamp on, Dusk. The first is the state the shot starts in and the
    last is the one it ends in."""
    out = []
    for _name, _folder, heading in _lighting_refs(root, spec, sid):
        if not out or out[-1].lower() != heading.lower():
            out.append(heading)
    return out


def state_variables(refs: dict, folder: str, states) -> list:
    """The names of the variables in `refs` (name -> "@file.md#Heading") that point at one of `states` (headings, any
    case) in the location folder `folder`, in the order refs lists them. What a check suggests the camera writes."""
    wanted = {s.lower() for s in states}
    names = []
    for name, ref in refs.items():
        m = _STATE_REF.fullmatch(ref) if isinstance(ref, str) else None
        if m and m.group(1) == folder and m.group(2).strip().lower() in wanted:
            names.append(name)
    return names


def states_of(location_md: str) -> list:
    """Every heading (level 3 or deeper) under '## Lighting states used' that has a quoted paragraph and no
    <placeholder>, in file order."""
    found, inside, current, quoted = [], False, None, []

    def close():
        if current and quoted and not _PLACEHOLDER.search(" ".join(quoted)) and not _PLACEHOLDER.search(current):
            found.append(current)

    for line in location_md.splitlines():
        level, text = _heading(line)
        if level:
            close()
            current, quoted = None, []
            if level <= 2:
                inside = level == 2 and text.lower() == STATES_HEADING.lower()
            elif inside:
                current = text
        elif inside and current and line.startswith(">") and line[1:].strip():
            quoted.append(line[1:].strip())
    close()
    return found


@dataclass
class ShotLook:
    sid: str
    mood: "str | None"  # the shot's own "mood" field (defaults merged)
    planned: "str | None"  # the key the colour script plans at this shot
    mood_text: str  # key_text(...) for `mood`; "" when none
    mood_image: "Path | None"
    style_image: "Path | None"  # STYLE_FRAME when the file exists
    location: "Path | None"  # location_dir for the shot's scene (the folder the lighting variables point into wins)
    states: list  # light_states(...)
    state_order: list  # states_of(location.md), in order; [] when no location
    colour_key: "Path | None"  # <location>/color-keys.png when it exists
    notes: tuple = ()  # what was set aside while reading, such as a mood that is not a key name


def shot_look(root, spec: dict, sid: str) -> ShotLook:
    """Everything the review needs about a shot's look and light. Never raises."""
    root = Path(root)
    shot = merged(spec, sid)
    mood = shot.get("mood") if isinstance(shot.get("mood"), str) and shot.get("mood") else None
    notes = []
    if mood is not None and not KEY_NAME.fullmatch(mood):
        notes.append(f'mood "{mood}" is not a key name (lower case letters, digits and hyphens); read as no mood')
        mood = None
    planned = mood_text = ""
    try:
        cs = load(root)
        row = planned_row(cs, spec, sid) if cs else None
        planned = row.key if row else None
    except ProjectError:
        planned = None
    mood_text = key_text(root, mood) if mood else ""
    states = light_states(root, spec, sid)
    location = None
    for _name, folder, _heading_text in _lighting_refs(root, spec, sid):
        if (root / folders.LOCATIONS / folder).is_dir():
            location = root / folders.LOCATIONS / folder
            break
    if location is None:
        location = location_dir(root, shot.get("scene"))
    state_order, colour_key = [], None
    if location is not None:
        try:
            state_order = states_of((location / "location.md").read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            state_order = []
        colour_key = location / COLOUR_KEYS_IMAGE if (location / COLOUR_KEYS_IMAGE).is_file() else None
    style = root / STYLE_FRAME
    return ShotLook(sid, mood, planned, mood_text, key_image(root, mood) if mood else None,
                    style if style.is_file() else None, location, states, state_order, colour_key, tuple(notes))


def prompt_line(prompt: str, label: str) -> str:
    """The text after 'LABEL: ' on the line that starts with it in a built prompt ('' when absent)."""
    for line in prompt.splitlines():
        if line.startswith(f"{label}: "):
            return line[len(label) + 2:].strip()
    return ""


def change_planned(root, spec: dict, a_id: str, b_id: str) -> "str | None":
    """Why a look or light change between shot a and the shot b after it is planned, as a short phrase, or None.
    1. colour_change(...) gives a Row: "colour script: <reason> change at <from_shot>".
    2. Else both shots paste light states and a's last state differs from b's first (compared without case):
       "light: <a state> to <b state>".
    None when neither."""
    row = colour_change(root, spec, a_id, b_id)
    if row is not None:
        return f"colour script: {row.reason} change at {row.from_shot}" if row.reason \
            else f"colour script: change at {row.from_shot}"
    a, b = light_states(root, spec, a_id), light_states(root, spec, b_id)
    if a and b and a[-1].lower() != b[0].lower():
        return f"light: {a[-1]} to {b[0]}"
    return None


# --- comparing look and light between two frames, takes or pieces ---

def lab_mean(img):
    """Mean CIELAB of a BGR image: L* 0 to 100, a* and b* centred on 0 (the scale check-cuts uses)."""
    import cv2
    import numpy as np

    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    return lab[..., 0].mean() * 100 / 255, lab[..., 1].mean() - 128, lab[..., 2].mean() - 128


def tone_shift(frame_a, frame_b) -> dict:
    """Mean CIELAB change from frame a to frame b (BGR uint8 arrays, as review.imread returns):
    {"dL": float, "da": float, "db": float, "chroma": float}, each rounded to 1 decimal. dL, da, db are b minus a,
    on the scale check_cuts.lab_mean uses (L* 0 to 100, a* and b* centred on 0). chroma = sqrt(da^2 + db^2)."""
    la, aa, ba = lab_mean(frame_a)
    lb, ab, bb = lab_mean(frame_b)
    dl, da, db = float(lb - la), float(ab - aa), float(bb - ba)
    return {"dL": round(dl, 1), "da": round(da, 1), "db": round(db, 1),
            "chroma": round((da * da + db * db) ** 0.5, 1)}


def look_light_flags(shift: dict, *, planned: "str | None", where: str, at: "float | None" = None) -> list:
    """list[Flag]. Empty when `planned` is not None. A `light` Flag ("medium") when abs(dL) >= PROVISIONAL_LIGHT_DL;
    a `look` Flag ("medium") when chroma >= PROVISIONAL_LOOK_CHROMA. `shift` needs "dL", "da", "db" ("chroma" is
    worked out when missing). `where` is a phrase such as "at the cut S04>S05" or "between piece 1 and piece 2"."""
    if planned is not None:
        return []
    dl, da, db = shift["dL"], shift["da"], shift["db"]
    chroma = shift["chroma"] if "chroma" in shift else (da * da + db * db) ** 0.5
    flags = []
    if abs(dl) >= PROVISIONAL_LIGHT_DL:
        flags.append(Flag("light", "medium",
                          f"brightness changes {dl:+.1f} L* {where}, inside one scene, and no light change or "
                          f"colour-script change is planned there (provisional limit {PROVISIONAL_LIGHT_DL:g} L*): "
                          "compare the two frames; plan the change in the colour script or the light states, "
                          "or retake", at))
    if chroma >= PROVISIONAL_LOOK_CHROMA:
        flags.append(Flag("look", "medium",
                          f"colour changes by {chroma:.1f} (a* {da:+.1f}, b* {db:+.1f}) {where}, inside one scene, "
                          "and no light change or colour-script change is planned there "
                          f"(provisional limit {PROVISIONAL_LOOK_CHROMA:g}): compare the two frames; plan the "
                          "change in the colour script or the light states, or retake", at))
    return flags


@dataclass
class Comparison:
    shift: dict  # tone_shift result
    planned: "str | None"  # change_planned result
    flags: list  # look_light_flags result


def compare(root, spec: dict, a_id: str, b_id: str, frame_a, frame_b, *, at: "float | None" = None,
            where: str = "") -> Comparison:
    """tone_shift + change_planned + look_light_flags for two frames. `where` defaults to f"between {a_id} and {b_id}"."""
    shift = tone_shift(frame_a, frame_b)
    planned = change_planned(root, spec, a_id, b_id)
    flags = look_light_flags(shift, planned=planned, where=where or f"between {a_id} and {b_id}", at=at)
    return Comparison(shift, planned, flags)


def compare_takes(root, spec: dict, a_id: str, a_clip, b_id: str, b_clip, *, at: "float | None" = None,
                  where: str = "") -> Comparison:
    """compare() on the last frame of `a_clip` (media.last_frame) and the first frame of `b_clip`
    (media.frame_at(clip, out, 0.0)), written to a temp folder. Raises ProjectError when ffmpeg or a frame fails."""
    from story_shorts import media, review

    with tempfile.TemporaryDirectory() as tmp:
        pa = media.last_frame(a_clip, Path(tmp) / "a.png")
        pb = media.frame_at(b_clip, Path(tmp) / "b.png", 0.0)
        fa, fb = review.imread(pa), review.imread(pb)
    if fa is None or fb is None:
        raise ProjectError(f"could not read a frame of {Path(a_clip if fa is None else b_clip).name}")
    return compare(root, spec, a_id, b_id, fa, fb, at=at, where=where)


# --- the advisory checks that run for every video model (prompt_checks.COMMON) ---

CHECKS = [
    Check("L1", "video", "any", "the camera skill's colour script rules: the film's grade across shots is planned once",
          "documented", {"mood": "warm-attic"}, True),
    Check("L2", "video", "any", "the camera skill: a shot names its colour-script key in mood and pastes it after STYLE",
          "documented", {"mood": "no-such-key"}, True),
    Check("L3", "video", "any", "the camera skill: LIGHTING pastes one of the location's light states",
          "documented", {"lighting": "Soft."}, True),
    Check("L4", "image", "any",
          "the camera skill, look and light on a frame job: an image job built for a shot pastes the shot's mood key; "
          "the take opens on that frame, so a frame in the base grade makes it drift (issue 82)",
          "documented", {"id": "S01_start", "out": f"{folders.FRAMES}/S01_start.png", "prompt": "A quiet attic."}, True),
    Check("L5", "image", "any",
          "the camera skill, look and light on a frame job: an image job built for a shot pastes the light state "
          "of its role, the first for a start frame and the last for an end frame (issue 82)",
          "documented", {"id": "S01_start", "out": f"{folders.FRAMES}/S01_start.png", "prompt": "A quiet attic."}, True),
]


class Rules:
    """The common rule set for one `prompts` run (see prompt_checks): checks on look and light that do not depend on
    the video model. `shot` returns the messages for one shot; the film's own messages come with the first shot."""

    def __init__(self, root, spec: dict):
        self.root, self.spec = Path(root), spec
        self.order = order(spec)
        self.cs, self.refs, self.keys, self.film_wide, self.failed = None, {}, [], [], None
        try:
            self.cs = load(self.root)
            self.refs = _variable_refs(self.root, spec)
            self.keys = list(dict.fromkeys(r.key for r in self.cs.rows if KEY_NAME.fullmatch(r.key))) if self.cs else []
            self.film_wide = [Finding(m, "L1") for m in self._film()]
        except (ProjectError, OSError, ValueError) as e:
            self.failed = str(e)

    def _scene(self, sid):
        scene = merged(self.spec, sid).get("scene")
        return scene if isinstance(scene, str) and scene else None

    def _film(self) -> list:
        root, out = self.root, []
        if self.cs is None:
            if (root / folders.STYLE / "style.md").is_file():
                out.append(f"no colour script ({COLOUR_SCRIPT}): the film's grade across shots is not planned; the "
                           "director plans it at stage 5 and the art designer words it "
                           f"(copy {folders.STYLE}/_template/colour-script.md)")
            return out
        out += [f"colour script row {cell}: From is not a shot id such as S06" for cell in self.cs.unread]
        out += [f"colour script row {cell}: the row needs From, Key and Move cells" for cell in self.cs.short]
        if not self.cs.rows:
            return out or ["colour script has no plan rows: fill in its ## Plan table"]
        index = {s: i for i, s in enumerate(self.order)}
        before, furthest = None, None
        first = self.cs.rows[0]
        if first.from_shot in index and self.order and first.from_shot != self.order[0]:
            out.append(f"colour script plan starts at {first.from_shot}; the shots before it ({self.order[0]} on) "
                       "have no planned key")
        if first.move != "start":
            out.append(f'colour script first row {first.from_shot} is marked "{first.move}"; the first row is start')
        for row in self.cs.rows:
            where = f"colour script row {row.from_shot}"
            if row.from_shot not in index:
                out.append(f"{where}: {row.from_shot} is not a shot in shots.json")
                continue
            if not KEY_NAME.fullmatch(row.key):
                out.append(f'{where}: ' + ("the Key cell is blank" if not row.key else
                           f'key "{row.key}" is not a key name (lower case letters, digits and hyphens)'))
            if row.move == "start" and row is not first:
                out.append(f"{where}: marked start but it is not the first row; a later row is hold or change")
            if row.move not in MOVES:
                out.append(f'{where}: Move "{row.move}" is not start, hold or change')
            if row.move == "change" and row.reason not in REASONS:
                out.append(f"{where}: a change needs a reason, one of {', '.join(REASONS)}")
            if row.move == "change" and before and row.key == before.key:
                out.append(f"{where}: marked change but its key is the same as the row before")
            if row.move == "hold" and before and row.key != before.key:
                out.append(f"{where}: marked hold but its key differs from the row before")
            if row.move == "change" and row.reason in ("place", "time"):
                i = index[row.from_shot]
                scene, earlier = self._scene(row.from_shot), self._scene(self.order[i - 1]) if i else None
                if scene and scene == earlier:
                    out.append(f"{where}: a {row.reason} change starts inside scene {scene}; "
                               "a change of place or time falls at a scene boundary")
            if furthest is not None and index[row.from_shot] < index[furthest.from_shot]:
                out.append(f"colour script rows are not in film order: {row.from_shot} comes before "
                           f"{furthest.from_shot}")
            if furthest is None or index[row.from_shot] >= index[furthest.from_shot]:
                furthest = row
            before = row
        out += [f'colour script key "{k}" has no filled paragraph under ## Keys'
                for k in self.keys if not key_text(root, k)]
        return out

    def shot(self, raw: dict, shot: dict, texts: dict, route: str) -> list:
        """The messages for one shot; `raw` is the shot as written, `shot` has the defaults, `texts` its expanded
        text fields. Never raises: a read error becomes one message."""
        out, self.film_wide = list(self.film_wide), []
        if self.failed is not None:
            return out + [Finding(f"look and light checks skipped: {self.failed}", "L1")] if raw.get("id") == self._first() else []
        try:
            return (out + [Finding(m, "L2") for m in self._mood(raw, shot, texts)]
                    + [Finding(m, "L3") for m in self._light(raw, shot)])
        except (ProjectError, OSError, ValueError) as e:
            return out + [Finding(f"look and light checks skipped: {e}", "L1")]

    def _first(self):
        return self.order[0] if self.order else None

    def _mood(self, raw: dict, shot: dict, texts: dict) -> list:
        if self.cs is None or not self.cs.rows:
            return []
        sid, mood = raw["id"], shot.get("mood")
        listed = f"({', '.join(self.keys)})"
        if not isinstance(mood, str) or not mood:
            return [f'no "mood" key; name one from the colour script {listed}']
        if mood not in self.keys:
            return [f'mood "{mood}" is not a key of the colour script {listed}']
        out, mismatch = [], False
        plan = planned_row(self.cs, self.spec, sid)
        if plan is not None and plan.key in self.keys and plan.key != mood:
            mismatch = True
            out.append(f'mood "{mood}" but the colour script plans "{plan.key}" here (row from {plan.from_shot})')
        text = re.sub(r"\s+", " ", key_text(self.root, mood))
        if text and "style" in texts and text not in texts["style"]:
            out.append(f'mood "{mood}" is not in STYLE; write {{{mood_variable(mood)}}} after {{STYLE}} (the art '
                       f'designer defines it in refs.json as "@{COLOUR_SCRIPT}#{mood}")')
        i = self.order.index(sid) if sid in self.order else 0
        if i:
            prev = self.order[i - 1]
            before = merged(self.spec, prev).get("mood")
            scene = self._scene(sid)
            if not mismatch and scene and scene == self._scene(prev) and isinstance(before, str) and before and before != mood \
                    and colour_change(self.root, self.spec, prev, sid) is None:
                out.append(f'mood "{mood}" differs from {prev}\'s "{before}" in the same scene ({scene}) and the '
                           "colour script plans no change there")
        return out

    def _light(self, raw: dict, shot: dict) -> list:
        if not isinstance(shot.get("lighting"), str):
            return []
        look = shot_look(self.root, self.spec, raw["id"])
        if look.location is None or not look.state_order:
            return []
        if {s.lower() for s in look.states} & {s.lower() for s in look.state_order}:
            return []
        shown = f"{look.location.name}'s light states ({', '.join(look.state_order)})"
        names = state_variables(self.refs, look.location.name, look.state_order)
        if names:
            return [f"LIGHTING pastes none of {shown}; write one of " + ", ".join(f"{{{n}}}" for n in names)]
        return [f"LIGHTING pastes none of {shown}; no variable in refs.json points at them yet: ask the art "
                "designer to add one for each state"]


# --- the same rule for every image job built for a shot (prompt_checks.image_warnings, for `frames` and `prompts`) ---

def _norm_path(p) -> str:
    return str(p).replace("\\", "/").removeprefix("./")


def frame_job_shots(root, shots_spec: dict, jobs: list) -> dict:
    """{job id: (shot id, role)} for each image job built for a shot; role is "start", "end" or None (a job tied to the
    shot but not to one of its frames). Never raises. This mapping is where a later kind of image job joins the rule.
    1. A job whose id, or the stem of its `out` under 04_frames/, is listed in a shot's `frames`: the first entry is
       the start frame and a later one the end frame (a "-" entry is no frame).
    2. An edit job whose first ref is the `out` of a mapped job takes that job's shot and role, again and again, so an
       edit of an edit is covered.
    3. Any other job whose id starts with a shot id and "_" or "-": that shot, role None."""
    from story_shorts import jobs as jobs_mod

    jobs = [j for j in jobs if isinstance(j, dict) and isinstance(j.get("id"), str)]
    listed = {}
    for shot in _shots(shots_spec):
        frames = merged(shots_spec, shot.get("id")).get("frames") if isinstance(shot.get("id"), str) else None
        for i, name in enumerate(frames if isinstance(frames, list) else []):
            if isinstance(name, str) and name != "-":
                listed.setdefault(name, (shot["id"], "start" if i == 0 else "end"))
    found = {}
    for job in jobs:
        stems = [job["id"]]
        out = _norm_path(job.get("out", ""))
        if out.startswith(f"{folders.FRAMES}/"):
            stems.append(Path(out).stem)
        hit = next((listed[n] for n in stems if n in listed), None)
        if hit:
            found[job["id"]] = hit
    outs = {_norm_path(j.get("out", "")): j["id"] for j in jobs}
    grew = True
    while grew:
        grew = False
        for job in jobs:
            refs = job.get("refs")
            if job["id"] in found or not refs or not isinstance(job.get("prompt"), str):
                continue
            source = outs.get(_norm_path(refs[0]))
            if source in found and jobs_mod.is_edit_job(job, job["prompt"]):
                found[job["id"]] = found[source]
                grew = True
    ids = sorted(order(shots_spec), key=len, reverse=True)
    for job in jobs:
        if job["id"] not in found:
            sid = next((s for s in ids if job["id"][:len(s) + 1] in (f"{s}_", f"{s}-")), None)
            if sid:
                found[job["id"]] = (sid, None)
    return found


class ImageRules:
    """The look and light rules for the image jobs of one run: every job `frame_job_shots` ties to a shot must paste
    that shot's mood key paragraph and the light state of its role, as the shot's own prompt does for STYLE and
    LIGHTING. `job(job, prompt, edit, made)` takes the prompt the model is sent; `made` says the job's image already
    exists, so the advice is to remake it. Advice only; never raises."""

    def __init__(self, root, jobs: list):
        self.root = Path(root)
        self.spec = read_spec(self.root)
        self.refs = _variable_refs(self.root, self.spec)
        self.shots = frame_job_shots(self.root, self.spec, jobs)

    def _uses(self, sid: str) -> list:
        """[(folder, heading)] for each state the shot's LIGHTING pastes, a straight repeat collapsed."""
        out = []
        for _name, folder, heading in _lighting_refs(self.root, self.spec, sid):
            if not out or out[-1][1].lower() != heading.lower():
                out.append((folder, heading))
        return out

    def job(self, job: dict, prompt: str, edit: bool, made: bool = False) -> list:
        if job.get("id") not in self.shots:
            return []
        sid, role = self.shots[job["id"]]
        text = re.sub(r"\s+", " ", prompt)
        out = []
        remake = f"this frame was made without it: remake it with `frames --only {job['id']} --force` after fixing the prompt"
        mood = merged(self.spec, sid).get("mood")
        if isinstance(mood, str) and KEY_NAME.fullmatch(mood):
            key = re.sub(r"\s+", " ", key_text(self.root, mood))
            if key and key not in text:
                fix = f'write {{{mood_variable(mood)}}} after the locked style' + (' (an edit job sets "use_style": true)' if edit else "")
                fix = f"{remake}; {fix}" if made else fix
                out.append(Finding(f'{sid} has mood "{mood}" but this image job leaves out the key\'s paragraph; the take '
                                   f"opens on this frame, so it opens in the base grade: {fix}", "L4"))
        uses = self._uses(sid)
        if uses:
            texts = []
            for folder, heading in uses:
                try:
                    texts.append(re.sub(r"\s+", " ", read_md_section(
                        self.root, f"@{folders.LOCATIONS}/{folder}/location.md#{heading}")))
                except (ProjectError, OSError, UnicodeDecodeError):
                    texts.append("")
            if role in ("start", "end"):
                wanted = [uses[0 if role == "start" else -1]], [texts[0 if role == "start" else -1]]
                what = f'the light state it {"starts" if role == "start" else "ends"} in'
            else:
                wanted, what = (uses, texts), "one of the shot's light states"
            if all(wanted[1]) and not any(t in text for t in wanted[1]):
                names = [n for folder, heading in wanted[0] for n in state_variables(self.refs, folder, [heading])]
                shown = ", ".join(f'"{h}"' for _f, h in wanted[0])
                fix = ("write " + " or ".join(f"{{{n}}}" for n in names)) if names else \
                    "no variable in refs.json points at it yet: ask the art designer to add one"
                fix = f"{remake}; {fix}" if made else fix
                out.append(Finding(f"{sid}'s image job leaves out {what} ({shown}); the take opens on this frame, "
                                   f"so it opens in another light: {fix}", "L5"))
        return out
