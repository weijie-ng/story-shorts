"""Look and light across shots: the colour script, the light states of a location, and the cut comparison.

One rule holds for every property that must hold across a scene or the whole film: its owner writes it once, the
camera pastes it into the prompt, it is attached as a reference image where one exists, and QC checks the take
against that same text and image. Base look, mood key, light and weather are four cases of it.

This module holds what `prompts`, `check-clip`, `check-cuts` and the group check share:
- the colour script (`02_references/style/colour-script.md`): a Plan table and one quoted paragraph for each key;
- the location folder of a shot and the light states of its `location.md`;
- `Rules`, the advisory checks that do not depend on the video model (declared in CHECKS, run by `prompt_checks.COMMON`), and `ImageRules`, the same rule for every image job built
  for a shot (a start frame, an end frame, an edit of either), run by `prompt_checks.image_warnings`;
- the comparison of look and light between two frames, takes, pieces or the two sides of a cut. A light step is the
  change of the mean L* between the last second before and the first second after; its limits are [checks]
  light_step_medium and light_step_high of story-shorts.toml. The limits are provisional until they are calibrated on
  real cuts (see tests/live/README.md)."""
import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from story_shorts import folders, media, shot_fields
from story_shorts.project import DEFAULT_CHECKS, ProjectError, load_config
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
# The light step's limits are [checks] light_step_medium and light_step_high (4 and 8 L*, from one film's cuts: a jump
# of 8.6 L* was seen at once, and unreported same-scene cuts went up to 5.8, so medium is advice to look).
# Provisional: set from reasoning, not from real cuts. Replace it with the calibration (tests/live/README.md).
PROVISIONAL_LOOK_CHROMA = 10.0  # sqrt(da^2 + db^2): a colour jump this big at such a cut is flagged
WINDOW_FRAMES = media.FPS  # the second each side of a cut that a step is measured over
STAT_SIDE = 320  # frames are measured with their longer side shrunk to this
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
    last is the one it ends in. An edit-only shot with no `lighting` of its own is seen in its source's take, so it
    has the source's states."""
    raw = next((s for s in _shots(spec) if s.get("id") == sid), {})
    if shot_fields.is_edit_only(raw) and "lighting" not in raw and isinstance(raw["edit"]["from"], dict):
        sid = raw["edit"]["from"].get("shot")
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


def _states_as_cut(root, spec: dict, sid: str) -> list:
    """light_states in the order the cut shows them: the other way round for a shot played in reverse."""
    edit = next((s.get("edit") for s in _shots(spec) if s.get("id") == sid), None)
    states = light_states(root, spec, sid)
    return states[::-1] if isinstance(edit, dict) and edit.get("reverse") else states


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
    a, b = _states_as_cut(root, spec, a_id), _states_as_cut(root, spec, b_id)
    if a and b and a[-1].lower() != b[0].lower():
        return f"light: {a[-1]} to {b[0]}"
    return None


# --- comparing look and light between two frames, takes, pieces or the two sides of a cut ---

def shrink(frame):
    """`frame` with its longer side at most STAT_SIDE, the size every statistic is measured at."""
    import cv2

    k = STAT_SIDE / max(frame.shape[:2])
    return cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else frame


def frame_stats(frames):
    """One row for each of `frames` (BGR uint8, any iterable): [mean L*, 95th percentile of L*, mean a*, mean b*], with
    L* from 0 to 100 and a*, b* centred on 0, as an (n, 4) array."""
    import cv2
    import numpy as np

    rows = []
    for frame in frames:
        lab = cv2.cvtColor(shrink(frame).astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
        light = lab[..., 0]
        rows.append((light.mean(), np.percentile(light, 95), lab[..., 1].mean(), lab[..., 2].mean()))
    return np.array(rows, np.float64).reshape(-1, 4)


def step(before, after) -> dict:
    """The change from the frames of `before` to those of `after` (two frame_stats arrays): {"dL", "da", "db",
    "chroma", "dp95"}, each the difference of the two means (after minus before), rounded to 1 decimal; chroma is
    sqrt(da^2 + db^2). dp95, the step of the highlights, is reported and never flagged alone: it moves as much with
    what fills the frame."""
    light, p95, da, db = (float(x) for x in after.mean(axis=0) - before.mean(axis=0))
    return {"dL": round(light, 1), "da": round(da, 1), "db": round(db, 1),
            "chroma": round((da * da + db * db) ** 0.5, 1), "dp95": round(p95, 1)}


def tone_shift(a, b) -> dict:
    """step() from a to b, each one BGR uint8 frame (as review.imread returns) or a stack of them (n, h, w, 3)."""
    return step(frame_stats(a if a.ndim == 4 else [a]), frame_stats(b if b.ndim == 4 else [b]))


def read_small(clip, first: int = 0, count: "int | None" = None):
    """Frames first..first+count-1 of `clip` as the film reads them (all from `first` when count is None; see
    media.trim_filter), converted exactly from the clip's own colour tags and shrunk for measuring;
    a generator of BGR frames."""
    import numpy as np

    w, h = media.clip_size(clip)
    k = min(1.0, STAT_SIDE / max(w, h))
    w, h = max(2, round(w * k / 2) * 2), max(2, round(h * k / 2) * 2)
    trim = media.trim_filter(first, None if count is None else first + count)
    args = media.decode_args(clip, (w, h), filters=trim)
    with tempfile.TemporaryFile() as err:
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err) as p:
            while len(raw := p.stdout.read(w * h * 3)) == w * h * 3:
                yield np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        if p.returncode != 0:
            err.seek(0)
            raise ProjectError(f"ffmpeg failed: {err.read().decode('utf-8', 'replace').strip()[-400:]}")


def cut_steps(root, spec: dict, rows: list, stats) -> list:
    """The step at every cut of an edit: `rows` are the edit list's shots and `stats` the frame_stats of the cut's own
    frames. Each cut is a dict: cut ("S01>S02"), a, b (the two rows), frame (the first of b), same_scene, planned
    (change_planned, only inside one scene) and step()'s numbers over the WINDOW_FRAMES either side."""
    out = []
    for a, b in zip(rows, rows[1:]):
        n = b["start_frame"]
        before = stats[max(n - WINDOW_FRAMES, a["start_frame"]):n]
        after = stats[n:n + min(WINDOW_FRAMES, b["frames"])]
        if not len(before) or not len(after):
            raise ProjectError("the edit list does not match its cut; rebuild it with story-shorts cut")
        same = a.get("scene") == b.get("scene")
        out.append({"cut": f"{a['id']}>{b['id']}", "a": a, "b": b, "frame": n, "same_scene": same,
                    "planned": change_planned(root, spec, a["id"], b["id"]) if same else None, **step(before, after)})
    return out


def tone_line(shot: str, mode: str = "match_prev") -> str:
    """The change to shots.json that matches `shot`'s light to a neighbour in the next cut, free."""
    return f'add "tone": "{mode}" to {shot}\'s "edit" in {folders.PROMPTS}/shots.json'


def tone_fix(steps: list, k: int, medium: float) -> str:
    """The free fix of the light step at cut k of cut_steps: which shot to match, and how. A shot that steps at both
    of its cuts is matched to both neighbours; else the later shot of the cut takes the earlier one's light."""
    def odd(i):
        return 0 <= i < len(steps) and steps[i]["same_scene"] and steps[i]["planned"] is None \
            and abs(steps[i]["dL"]) >= medium

    a, b = steps[k]["a"], steps[k]["b"]
    of_a, of_b = ((row.get("edit") or {}).get("tone") for row in (a, b))
    if of_b and of_b != "match_next":
        return f'the "tone" of {b["id"]} does not close this step: look at the two shots'
    if of_b or odd(k + 1):
        line = tone_line(b["id"], "match_both")
    elif of_a == "match_prev" or (not of_a and odd(k - 1)):
        line = tone_line(a["id"], "match_both")  # it keeps the match it has, or needs, at its start
    elif of_a in ("match_next", "match_both"):
        return f'the "tone" of {a["id"]} does not close this step: look at the two shots'
    else:
        line = tone_line(b["id"]) + ("" if of_a else f' (or "match_next" to the "edit" of {a["id"]})')
    return f"match it free: {line}, then cut again"


def look_light_flags(shift: dict, *, planned: "str | None", where: str, at: "float | None" = None,
                     checks: "dict | None" = None, hint: str = "", between: "str | None" = None) -> list:
    """list[Flag]. Empty when `planned` is not None. A `light` Flag when abs(dL) is at or above the light_step_medium
    of `checks` ([checks]; the defaults when None), high from light_step_high; a `look` Flag ("medium") when chroma >=
    PROVISIONAL_LOOK_CHROMA. `shift` needs "dL", "da", "db" ("chroma" is worked out when missing). `where` is a phrase
    such as "at the cut S04>S05" or "between piece 1 and piece 2"; `hint` names the free fix of a light step and
    `between` ("S04/S05") the two shots, so that the light flag suggests that fix before a paid one."""
    if planned is not None:
        return []
    checks = checks or DEFAULT_CHECKS
    medium, high = checks["light_step_medium"], checks["light_step_high"]
    dl, da, db = shift["dL"], shift["da"], shift["db"]
    chroma = shift["chroma"] if "chroma" in shift else (da * da + db * db) ** 0.5
    flags = []
    if abs(dl) >= medium:
        fix = f"{hint}; or plan" if hint else "plan"
        flags.append(Flag("light", "high" if abs(dl) >= high else "medium",
                          f"brightness changes {dl:+.1f} L* {where}, inside one scene, and no light change or "
                          f"colour-script change is planned there (limit {medium:g} L*, high from {high:g}): compare "
                          f"the two sides; {fix} the change in the colour script or the light states", at,
                          between=between))
    if chroma >= PROVISIONAL_LOOK_CHROMA:
        flags.append(Flag("look", "medium",
                          f"colour changes by {chroma:.1f} (a* {da:+.1f}, b* {db:+.1f}) {where}, inside one scene, "
                          "and no light change or colour-script change is planned there "
                          f"(provisional limit {PROVISIONAL_LOOK_CHROMA:g}): compare the two sides; plan the "
                          "change in the colour script or the light states, or retake", at))
    return flags


@dataclass
class Comparison:
    shift: dict  # tone_shift result
    planned: "str | None"  # change_planned result
    flags: list  # look_light_flags result


def compare(root, spec: dict, a_id: str, b_id: str, frames_a, frames_b, *, at: "float | None" = None,
            where: str = "") -> Comparison:
    """tone_shift + change_planned + look_light_flags for the end of shot a and the start of shot b (a frame or a
    stack of frames each). `where` defaults to f"between {a_id} and {b_id}"."""
    shift = tone_shift(frames_a, frames_b)
    planned = change_planned(root, spec, a_id, b_id)
    flags = look_light_flags(shift, planned=planned, where=where or f"between {a_id} and {b_id}", at=at,
                             checks=load_config(root).checks, hint=f"match it free in the cut: {tone_line(b_id)}",
                             between=f"{a_id}/{b_id}")
    return Comparison(shift, planned, flags)


def compare_takes(root, spec: dict, a_id: str, a_clip, b_id: str, b_clip, *, at: "float | None" = None,
                  where: str = "") -> Comparison:
    """compare() on the last second of `a_clip` and the first second of `b_clip`. Raises ProjectError when ffmpeg or a
    frame fails."""
    import numpy as np

    first = max(media.film_frames(a_clip) - WINDOW_FRAMES, 0)
    a = list(read_small(a_clip, first))
    b = list(read_small(b_clip, 0, WINDOW_FRAMES))
    if not a or not b:
        raise ProjectError(f"could not read a frame of {Path(a_clip if not a else b_clip).name}")
    return compare(root, spec, a_id, b_id, np.stack(a), np.stack(b), at=at, where=where)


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
        remakes = ("these frames were made without it: remake them with `frames --only {items} --force` after fixing "
                   "the prompts")
        opens = "ends" if role == "end" else "opens"
        mood = merged(self.spec, sid).get("mood")
        if isinstance(mood, str) and KEY_NAME.fullmatch(mood):
            key = re.sub(r"\s+", " ", key_text(self.root, mood))
            if key and key not in text:
                fix = f'write {{{mood_variable(mood)}}} after the locked style' + (' (an edit job sets "use_style": true)' if edit else "")
                first, every = (f"{remake}; {fix}", f"{remakes}; {fix}") if made else (fix, fix)
                base = f"the take {opens} on this frame, so it {opens} in the base grade"
                shared = f'the image job leaves out the paragraph of its shot\'s mood "{mood}"; {base}: {every}'
                out.append(Finding(f'{sid} has mood "{mood}" but this image job leaves out the key\'s paragraph; {base}: '
                                   f"{first}", "L4", shared=shared))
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
                state = f'{"starts" if role == "start" else "ends"} in'
                what, whose = f"the light state it {state}", f"the light state the shot {state}"
            else:
                wanted = uses, texts
                what = whose = "one of the shot's light states"
            if all(wanted[1]) and not any(t in text for t in wanted[1]):
                names = [n for folder, heading in wanted[0] for n in state_variables(self.refs, folder, [heading])]
                shown = ", ".join(f'"{h}"' for _f, h in wanted[0])
                fix = ("write " + " or ".join(f"{{{n}}}" for n in names)) if names else \
                    "no variable in refs.json points at it yet: ask the art designer to add one"
                first, every = (f"{remake}; {fix}", f"{remakes}; {fix}") if made else (fix, fix)
                other = f"the take {opens} on this frame, so it {opens} in another light"
                out.append(Finding(f"{sid}'s image job leaves out {what} ({shown}); {other}: {first}", "L5",
                                   shared=f"the image job leaves out {whose} ({shown}); {other}: {every}"))
        return out
