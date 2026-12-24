"""`story-shorts prompts`: build the Flow prompt for every shot, 05_prompts/S01.md, S02.md, ...

Each shot in shots.json becomes the eight labelled fields of its prompt (05_prompts/prompt-template.md
is a guide for the camera; no command reads it). "{NAME}" is replaced
from the variables file (default 02_references/refs.json) plus shots.json's own "variables", and
"@file.md#Heading" reads the quoted (> ...) lines under that heading. Anything under a file's
"## Takes" heading (the take log) is kept when the file is rebuilt.

A shot's "route" is "blender" (the default: Omni restyles the shot's approved clay, so it needs no "mode"),
"driver" (a video model edits the shot's textured driver render, so no "mode" either) or "frames" (start frames or
ingredients, with a "mode"). The other optional keys are in shot_fields; "eyeline" becomes the EYELINES: line.
An edit-only shot (made in the cut from another shot's take) gets no prompt file.

A shot may name its colour-script key in "mood" (see look_light.py): a key name such as "warm-attic". The prompt file
shows it as a **Mood:** line; the key's grade reaches the prompt through its variable in the shot's "style".
"""
import json
import re
from pathlib import Path

from story_shorts import (attachments, clay, clay_check, continuity, driver_files, film_facts, folders,
                          frame_sentence, grouping, look_light, motion_check, prompt_checks, records, sfx, shot_fields,
                          video_models)
from story_shorts.characters import NOT_TEXT_KEYS, character_dirs
from story_shorts.jobs import load_spec, resolve_spec
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.prompt_check_types import said_once
from story_shorts.props import described_in, named_props, prop_locked
from story_shorts.shotfile import CLAY_MODE, DRIVER_MODE, GROUP_ID, RUNS_HEADER, SHOT_ID, TAKES_HEADER
from story_shorts.variables import expand

SHOTS_FILE = f"{folders.PROMPTS}/shots.json"
DEFAULT_VARIABLES_FROM = f"{folders.REFERENCES}/refs.json"
FIELDS = [
    ("camera", "SHOT & CAMERA"),
    ("style", "STYLE"),
    ("lighting", "LIGHTING"),
    ("location", "LOCATION"),
    ("action", "ACTION"),
    ("voice", "VOICE"),
    ("sound", "SOUND"),
    ("text", "ON-SCREEN TEXT"),
]
# Every field a prompt may hold, in prompt order: FIELDS, which each shot needs, and the optional "eyeline". Whatever
# reads a shot's prompt (the build, a group's prompt, the prompt checks) goes through this, not FIELDS.
PROMPT_FIELDS = FIELDS + [("eyeline", "EYELINES")]
MODES = {
    "T2V": "Text→Video",
    "F2V": "Frames→Video",
    "ING": "Ingredients→Video",
    "EXT": "Extend",
    "V2V": "Video→Video",
}
ROUTES = ("blender", "frames", "driver")
DEFAULT_ROUTE = "blender"
# The first line of a driver shot's prompt: the video model edits a video it is sent, beside reference images.
DRIVER_EDIT = "EDIT: Turn the input video into the footage described below. Keep its camera, framing, timing and movements."
DRIVER_REFS = " Take the look of each character and prop from the reference images."
SHOT_LIST = f"{folders.STORY}/shot-list.md"
RULE_SECTIONS = ("Locked description", "Moving", "Cannot")  # a character's rules, which prompts pull in by variable
PASTE_MIN = 40  # a verbatim run this long, from one of those sections, was pasted rather than pulled in


def _load(root: Path, shots_path: Path) -> dict:
    path = shots_path if shots_path.is_absolute() else root / shots_path
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProjectError(f"shots file not found: {path}") from None
    except json.JSONDecodeError as e:
        raise ProjectError(f"{path.name} is not valid JSON: {e}") from None
    _check(spec, _shown(root, path), _restyle_family(root))
    ref = spec.setdefault("variables_from", DEFAULT_VARIABLES_FROM)
    if not (root / ref).exists():
        print(f"warn  {ref} not found: building with no shared variables")
        del spec["variables_from"]
    return resolve_spec(root, spec, read_style=False)


def _shown(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return path.name


def _restyle_family(root: Path) -> str:
    """The family of the model that restyles the film's clay, for the route messages ("the restyle model" when the film's
    models cannot be read: the check says so elsewhere)."""
    try:
        return video_models.restyle_record(load_config(root)).family
    except ProjectError:
        return "the restyle model"


def _check(spec, name: str, family: str = "the restyle model") -> None:
    """Check every shot before any file is written, so a bad shot never leaves a half-built set of prompts."""
    if not isinstance(spec, dict):
        raise ProjectError(f'{name}: expected a JSON object with a "shots" list')
    shots, defaults = spec.get("shots"), spec.get("defaults", {})
    if not isinstance(shots, list) or not all(isinstance(s, dict) for s in shots):
        raise ProjectError(f'{name}: "shots" must be a list of shot objects')
    if not isinstance(defaults, dict):
        raise ProjectError(f'{name}: "defaults" must be an object')
    _check_groups(spec.get("groups"), name)
    for index, raw in enumerate(shots):
        sid = raw.get("id")
        if not isinstance(sid, str) or not re.fullmatch(SHOT_ID, sid):
            raise ProjectError(f'{name}: shot {index + 1} has "id" {sid!r}; expected a shot id like S01 or S10a')
        shot = {**defaults, **raw}
        dur, edit_only = shot.get("dur"), shot_fields.is_edit_only(raw)  # an edit-only shot's length is its range
        if (dur is not None or not edit_only) and not (isinstance(dur, str) and re.fullmatch(r"\d+s", dur)):
            raise ProjectError(f'{name}: {sid} has "dur" {dur!r}; expected whole seconds such as "6s"')
        route = shot.get("route", DEFAULT_ROUTE)
        if route not in ROUTES:
            raise ProjectError(f'{name}: {sid} has "route" {route!r}; expected "blender", "frames" or "driver"')
        if "mood" in shot and not (isinstance(shot["mood"], str) and look_light.KEY_NAME.fullmatch(shot["mood"])):
            raise ProjectError(f'{name}: {sid} has "mood" {shot["mood"]!r}; expected a colour-script key such as '
                               '"warm-attic"')
        if "group" in shot and not (isinstance(shot["group"], str) and re.fullmatch(GROUP_ID, shot["group"])):
            raise ProjectError(f'{name}: {sid} has "group" {shot["group"]!r}; expected a group id like G01')
        if "solo" in shot and not isinstance(shot["solo"], bool):
            raise ProjectError(f'{name}: {sid} has "solo" {shot["solo"]!r}; expected true or false')
        shot_fields.check_shot(shot, f"{name}: {sid}")
        if "motion_checks" in shot:  # check-motion and approve read it: a bad one is said here, with the shot
            motion_check.parse_limits(shot["motion_checks"], f"{name}: {sid}")
        if edit_only:
            if dropped := [k for k in ("group", "chain", "frames") if raw.get(k)]:
                raise ProjectError(f"{name}: {sid} is edit-only (made from another shot's take), so it takes no "
                                   + " or ".join(f'"{k}"' for k in dropped))
            continue
        chain = bool(shot.get("chain"))
        if route == "driver":
            if chain or shot.get("frames") or shot.get("group"):
                raise ProjectError(f'{name}: {sid} is a driver shot: a video model edits its driver render, so it takes '
                                   'no "frames", "chain" or "group"')
        elif route == "blender":  # anything that would be sent on the Frames route must not be silently dropped
            if chain or shot.get("frames"):
                raise ProjectError(f'{name}: {sid} is a Blender shot (the default route): {family} restyles its clay, so '
                                   'it takes no "frames" or "chain"; give it "route": "frames" to start from frames')
        elif not chain and not shot.get("mode"):
            raise ProjectError(f'{name}: {sid} has no "mode" ({", ".join(MODES)}); only a chained shot can leave it out')
        for key, _label in FIELDS:
            if key not in shot:
                raise ProjectError(f"{name}: {sid}: no '{key}' field (set it on the shot or in defaults)")
        if chain and index == 0:
            raise ProjectError(f"{name}: {sid} is chained, but it is the first shot")
        if chain and shot_fields.is_edit_only(shots[index - 1]):
            raise ProjectError(f"{name}: {sid} is chained to {shots[index - 1]['id']}, an edit-only shot, which has no "
                               "take of its own")
        if "clay_checks" in raw:  # a malformed block fails here, before any file is written
            clay_check.parse_intents(raw["clay_checks"], f"{name}: {sid}")


def _check_groups(groups, name: str) -> None:
    """The top-level "groups" object: each group has an optional "map" and "setup" (text) and "attach" (a list of names)."""
    if groups is None:
        return
    if not isinstance(groups, dict) or not all(isinstance(g, dict) for g in groups.values()):
        raise ProjectError(f'{name}: "groups" must be an object of objects, one per group, such as {{"G01": {{"map": "..."}}}}')
    for gid, group in groups.items():
        if not re.fullmatch(GROUP_ID, gid):
            raise ProjectError(f'{name}: groups has the key {gid!r}; expected a group id like G01')
        for key in ("map", "setup"):
            if key in group and not isinstance(group[key], str):
                raise ProjectError(f'{name}: groups.{gid}.{key} must be text')
        attach = group.get("attach", [])
        if not isinstance(attach, list) or not all(isinstance(n, str) for n in attach):
            raise ProjectError(f'{name}: groups.{gid}.attach must be a list of reference names')


def _cells(line: str) -> list[str]:
    return [c.strip().strip("`*").strip() for c in line.strip().strip("|").split("|")]


def _shot_list_rows(root: Path) -> list[dict]:
    """The rows of the shot list's table, each as {lowercase column name: cell}. [] when the file is missing,
    unreadable or has no table: the shot list is the director's working notes, so it is never an error."""
    try:
        text = (Path(root) / SHOT_LIST).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    head, rows = None, []
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            head = None
            continue
        cells = _cells(line)
        if cells[0].lower() == "shot":
            head = [c.lower() for c in cells]
        elif head and re.fullmatch(SHOT_ID, cells[0]):
            rows.append(dict(zip(head, cells)))
    return rows


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _shot_list_warnings(root: Path, spec: dict) -> list[str]:
    """Where the shot list's table and shots.json disagree on what both hold: shot ids, their order, length,
    route and location (shots.json's "scene"). shots.json is the source, so each line says where it differs."""
    rows = _shot_list_rows(root)
    defaults = spec.get("defaults", {})
    shots = {x["id"]: {**defaults, **x} for x in spec["shots"]}
    if not rows or not shots:
        return []
    listed = {r["shot"]: r for r in rows}
    out = [f"warn  shot list: {sid} is in the shot list but not in shots.json" for sid in listed if sid not in shots]
    out += [f"warn  shot list: {sid} is in shots.json but not in the shot list" for sid in shots if sid not in listed]
    both_listed = [sid for sid in listed if sid in shots]
    both_json = [sid for sid in shots if sid in listed]
    if both_listed != both_json:
        out.append(f"warn  shot list: the order differs: {SHOT_LIST} has {', '.join(both_listed)}; "
                   f"shots.json has {', '.join(both_json)}")
    for sid in both_json:
        row, shot = listed[sid], shots[sid]
        m = re.search(r"\d+", row.get("dur", ""))
        if m and shot.get("dur") and f"{int(m.group())}s" != shot["dur"]:
            out.append(f'warn  shot list: {sid} has length {int(m.group())} s in the shot list but "dur" '
                       f'{shot["dur"]} in shots.json')
        route, want = row.get("route", "").lower(), shot.get("route", DEFAULT_ROUTE)
        if route in ROUTES and route != want and not shot_fields.is_edit_only(shot):
            out.append(f'warn  shot list: {sid} has route {route} in the shot list but "route" {want} in shots.json')
        if any("group" in r for r in rows):
            listed_group = row.get("group", "")
            listed_group = None if listed_group.lower() in ("", "-", "—", "none", "n/a") else listed_group
            if listed_group != shot.get("group"):
                out.append(f'warn  shot list: {sid} has group {listed_group or "none"} in the shot list but "group" '
                           f'{shot.get("group") or "none"} in shots.json')
        place, scene = row.get("location", ""), shot.get("scene")
        if place and isinstance(scene, str) and not (_norm(place) in _norm(scene) or _norm(scene) in _norm(place)):
            out.append(f'warn  shot list: {sid} has location {place} in the shot list but "scene" {scene} in shots.json')
    return out


def _generated(spec: dict) -> list[dict]:
    """The shots that get a prompt: all but the edit-only ones."""
    return [s for s in spec["shots"] if not shot_fields.is_edit_only(s)]


def _feasibility_warnings(root: Path, spec: dict) -> list[str]:
    """The stage-5 size warnings (true heights against a `sizes` ask). Advice only."""
    defaults = spec.get("defaults", {})
    blender = [s for s in _generated(spec) if {**defaults, **s}.get("route", DEFAULT_ROUTE) == "blender"]
    return clay_check.feasibility_warnings(root, {**spec, "shots": blender})


def _frame_job_warnings(root: Path) -> list[str]:
    """The image-prompt advice for the jobs of 04_frames/frames.json so a camera sees it before
    `story-shorts frames` (the wording rules skip a job whose image exists; the mood key and light state rules do not).
    Nothing when the file is missing or cannot be read: this is advice, never an error."""
    from story_shorts.frames_cmd import JOBS_FILE

    try:
        spec = load_spec(root, Path(JOBS_FILE))
        default_model = spec.get("model") or load_config(root).models["image"]
        return prompt_checks.image_warnings(root, spec, spec.get("jobs", []), default_model, command="frames")
    except (ProjectError, OSError, ValueError):  # ValueError covers a file that is not UTF-8
        return []


def _clay_checks_warnings(root: Path, spec: dict) -> list[str]:
    """A shot's `clay_checks` that cannot work: on a "frames" or "driver" route shot (it has no clay), or naming a character
    that is not one of the shot's characters. Advice only."""
    import contextlib
    import io

    out = []
    for raw in _generated(spec):
        if not isinstance(raw.get("clay_checks"), dict):
            continue
        sid = raw["id"]
        route = {**spec.get("defaults", {}), **raw}.get("route", DEFAULT_ROUTE)
        if route != "blender":
            out.append(f"warn  {sid}: clay_checks ignored: {route} route (only a Blender shot has a clay)")
            continue
        try:
            intents = clay_check.parse_intents(raw["clay_checks"], sid)
            with contextlib.redirect_stdout(io.StringIO()):  # shot_characters prints its own notes
                cast = {n.lower() for n in clay._shot_character_names(root, sid)}
        except ProjectError:
            continue
        for n in clay_check.intent_character_names(intents):
            # a bare entry may be one exact contact part, which is named "<character>_<part>"
            if n.lower() not in cast and not any(n.lower().startswith(c + "_") for c in cast):
                out.append(f"warn  {sid}: clay_checks names {n}, which is not one of the shot's characters "
                           f"({', '.join(sorted(cast)) or 'none found'}); the check cannot run")
    return out


def _section_units(md: str, heading: str) -> list[str]:
    """The quoted (>) paragraphs and bullet lines under `## heading` of a character.md, one per line (the quoted
    lines of a paragraph are joined), with whitespace squeezed. A line that still has a <placeholder> is left out."""
    units, quote, inside = [], [], False
    for line in md.splitlines() + ["#"]:
        if line.startswith("#"):
            if inside and quote:
                units.append(" ".join(quote))
            quote = []
            inside = line.lstrip("#").strip().lower() == heading.lower()
        elif inside and line.startswith(">"):
            quote.append(line[1:].strip())
        elif inside and re.match(r"\s*[-*] ", line):
            units.append(re.sub(r"^\s*[-*] ", "", line).replace("**", ""))
    squeezed = (re.sub(r"\s+", " ", u).strip() for u in units)
    return [u for u in squeezed if len(u) >= PASTE_MIN and not re.search(r"<[^>]+>", u)]


def _pasted_rule_warnings(root: Path, spec: dict) -> list[str]:
    """A shot whose own text (unexpanded) holds a run of PASTE_MIN characters or more of a character's locked
    description, Moving or Cannot section. Pasted copies are missed when the rule changes; a variable is not."""
    rules = {}
    for d in character_dirs(root):
        try:
            md = (d / "character.md").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        rules[d.name] = {sec: _section_units(md, sec) for sec in RULE_SECTIONS}
    if not rules:
        return []
    defaults = spec.get("defaults", {})
    out = []
    for raw in _generated(spec):
        shot = {**defaults, **raw}
        fields = {k: re.sub(r"\s+", " ", v) for k, v in shot.items() if k not in NOT_TEXT_KEYS and isinstance(v, str)}
        for name, sections in rules.items():
            for sec, units in sections.items():
                hit = next(((k, u[i:i + PASTE_MIN]) for k, text in fields.items() for u in units
                            for i in range(len(u) - PASTE_MIN + 1) if u[i:i + PASTE_MIN] in text), None)
                if hit:
                    out.append(f"warn  {raw['id']}: {hit[0]} pastes a run of {name}'s {sec} section; "
                               + _variable_advice(spec, hit[1], name, sec))
    return out


def _variable_advice(spec: dict, run: str, folder: str, section: str) -> str:
    var = next((k for k, v in spec["variables"].items()
                if isinstance(v, str) and run in re.sub(r"\s+", " ", v)), None)
    if var:
        return f"write {{{var}}} instead, so a correction reaches every shot"
    name = f"{folder}_{section.split()[0]}".upper()
    return (f'define a variable ("{name}": "@{folders.CHARACTERS}/{folder}/character.md#{section}", '
            f"the rule as a quoted > paragraph) in refs.json and write {{{name}}} instead")


def _unpasted_prop_warnings(root: Path, spec: dict) -> list[str]:
    """A shot whose expanded action names a prop that has a filled `## Locked description`, while that description
    is nowhere in the shot's expanded prompt. Omni then draws the prop from its name alone. Advice only."""
    variables, defaults = spec["variables"], spec.get("defaults", {})
    out = []
    for raw in _generated(spec):
        shot = {**defaults, **raw}
        action = shot.get("action")
        if not isinstance(action, str):
            continue
        whole = " ".join(expand(shot[k], variables) for k, _l in PROMPT_FIELDS if isinstance(shot.get(k), str))
        for folder in named_props(root, expand(action, variables)):
            if described_in(root, folder, whole):
                continue
            locked = prop_locked(root, folder)
            if not locked:  # no description yet, or a placeholder: nothing to paste
                continue
            var = next((k for k, v in variables.items()
                        if isinstance(v, str) and locked[:40] in re.sub(r"\s+", " ", v)), None)
            new_var = re.sub(r"\W+", "_", folder.name).strip("_").upper()
            fix = (f"write {{{var}}} in the action" if var else
                   f'define "{new_var}": '
                   f'"@{folders.PROPS}/{folder.name}/prop.md#Locked description" in refs.json and write '
                   f"{{{new_var}}} in the action")
            out.append(f"warn  {raw['id']}: action names the {folder.name} but its ## Locked description is not in "
                       f"the prompt; {fix}")
    return out


def _film_aspect(root: Path) -> str:
    """The film's aspect, or "" for a bare project with no readable story-shorts.toml (no frame sentence then)."""
    try:
        return load_config(root).aspect
    except ProjectError:
        return ""


def _group_file(root: Path, spec: dict, gid: str, windows: list, prompt: str, order: list) -> str:
    """The text of 05_prompts/<gid>.md above its ## Runs table (see grouping.py)."""
    members = grouping.members_of(spec, gid)
    first, frame_group = members[0], grouping._starts_from_frame(members)
    total = windows[-1].end
    mode = MODES["F2V"] if frame_group else MODES["ING"]
    head = [f"# {gid} · {total}s · {mode} (group of {len(windows)}: {', '.join(w.id for w in windows)})", "",
            "**Group:** " + " · ".join(f"{w.id} {w.start}-{w.end}s" for w in windows)]
    files = []
    if frame_group:  # a group sends frames or references, never both
        end = grouping._end_frame(members)
        tail = f" · end `{folders.FRAMES}/{end}.png`" if end else ""
        if first.get("chain"):
            head.append(f"**Frames:** start = the last frame of the kept {order[order.index(first['id']) - 1]} take (chained){tail}")
        else:
            head.append(f"**Frames:** start `{folders.FRAMES}/{first['frames'][0]}.png`{tail}")
        files = [f"{folders.FRAMES}/{n}.png" for n in ([] if first.get("chain") else first["frames"][:1])
                 + ([end] if end else [])]
    else:
        files = [f"{folders.REFERENCES}/{n}.png" for n in grouping.group_attach(spec, gid)]
        if files:
            head.append("**Attach:** " + " · ".join(f"`{f}`" for f in files))
    for f in files:
        if not (root / f).exists():
            print(f"warn  {gid}: missing {f}")
    if first.get("notes"):
        head.append(f"**Check:** {first['notes']}")
    head += ["", f"## Prompt ({len(prompt.split())} words)", "", "```", prompt, "```", ""]
    return "\n".join(head) + "\n"


def _build(root: Path, shots_path: Path | None, only: str | None) -> tuple[list[Path], int, int]:
    """(the files written, the errors that stopped it, the blocking findings on what it built)."""
    root = Path(root)
    spec = _load(root, Path(shots_path or SHOTS_FILE))
    if refusal := film_facts.route_refusal(root, spec):  # not in _load: other commands read the shots through it
        raise ProjectError(refusal)
    sfx.check_files(root, spec["shots"], _shown(root, root / (shots_path or SHOTS_FILE)))  # here for the same reason
    variables = spec["variables"]
    defaults = spec.get("defaults", {})
    errors = []
    gids = grouping.group_ids(spec)
    group_lines, group_prompts, windows = [], {}, {}
    if gids or spec.get("groups"):  # a grouped take needs a model that can cut within a take
        caps = video_models.video_model_for(load_config(root), "frames")
        grouping.check_structure(spec, caps)  # raises before anything is written, like _check
        group_lines = grouping.soft_warnings(root, spec, caps)
        for gid in gids:
            windows[gid] = grouping.plan(spec, gid)
            try:
                group_prompts[gid] = grouping.build_prompt(root, spec, gid)
            except ProjectError as e:
                errors.append(f"error {e}")
        group_lines += prompt_checks.group_warnings(root, spec, group_prompts)
    findings = (_shot_list_warnings(root, spec) + _pasted_rule_warnings(root, spec)
                + _unpasted_prop_warnings(root, spec) + _clay_checks_warnings(root, spec)
                + _feasibility_warnings(root, spec) + prompt_checks.warnings(root, spec) + group_lines
                + prompt_checks.instruction_warnings(root, spec) + _frame_job_warnings(root)
                + continuity.warnings(spec) + attachments.report(root, spec))
    blocks = [line for line in findings if line.startswith("block ")]  # said last, with the errors: what stops the film
    blocked = [line.split()[1].rstrip(":") for line in blocks]
    advice = [line for line in findings if line.startswith("warn ")]
    for line in [x for x in findings if x not in blocks and x not in advice] + said_once(advice):
        print(line)
    out_dir = root / spec.get("out_dir", folders.PROMPTS)
    out_dir.mkdir(parents=True, exist_ok=True)
    order = [x["id"] for x in spec["shots"]]
    built, pending = [], []
    aspect = _film_aspect(root)

    for index, shot in enumerate(spec["shots"]):
        sid = shot["id"]
        if only and only not in sid:
            continue
        if shot_fields.is_edit_only(shot):
            print(f"skip  {sid}: edit-only shot (its \"edit\" has \"from\"): no prompt file")
            continue
        shot = {**defaults, **shot}
        route = shot.get("route", DEFAULT_ROUTE)
        blender, driver = route == "blender", route == "driver"
        chain = bool(shot.get("chain"))  # never on a Blender or driver shot: _check saw to it
        driver_mp4 = driver_files.driver_paths(root, sid).mp4.relative_to(root).as_posix() if driver else None
        clay_mp4 = clay.clay_paths(root, sid).mp4.relative_to(root).as_posix() if blender else None
        files = [f"{folders.REFERENCES}/{p}.png" for p in shot.get("attach", [])]
        files += [f"{folders.FRAMES}/{p}.png" for p in shot.get("frames", [])[1 if chain else 0:]]
        files += [clay_mp4] if blender else []
        files += [driver_mp4] if driver else []
        for f in files:
            if not (root / f).exists():
                print(f"warn  {sid}: missing {f}")

        lines = [DRIVER_EDIT + (DRIVER_REFS if shot.get("attach") else "")] if driver else []
        for key, label in PROMPT_FIELDS:
            if key not in shot:  # only "eyeline": _check saw to the others
                continue
            text = re.sub(r"\s+", " ", expand(shot[key], variables)).strip()
            if key == "camera" and blender:  # a 9:16 restyle: the output frame, in words (#40)
                text = frame_sentence.add_to_camera(text, aspect)
            left = re.findall(r"\{[A-Z_]+\}", text)
            if left:
                errors.append(f"error {sid}: unknown variable(s) {' '.join(left)} in {key}")
            lines.append(f"{label}: {text}")
        prompt = "\n".join(lines)

        if blender:
            mode = CLAY_MODE
        elif driver:
            mode = DRIVER_MODE
        else:
            mode = "Frames→Video (chained)" if chain else MODES.get(shot["mode"], shot["mode"])
        head = [f"# {sid} · {shot['dur']} · {mode}", ""]
        if blender:  # what Omni restyles; `story-shorts shot` sends it only once it is approved
            head.append(f"**Clay:** `{clay_mp4}`")
        elif driver:  # what the video model edits
            head.append(f"**Driver:** `{driver_mp4}`")
        elif chain:
            prev = order[index - 1]  # never the first shot: _check saw to it
            end = f" · end `{folders.FRAMES}/{shot['frames'][1]}.png`" if shot.get("frames") else ""
            head.append(f"**Frames:** start = the last frame of the kept {prev} take (chained){end}")
        elif shot.get("frames"):
            start, *end = shot["frames"]  # a start frame alone lets Omni animate freely to the end
            head.append(f"**Frames:** start `{folders.FRAMES}/{start}.png`"
                        + (f" · end `{folders.FRAMES}/{end[0]}.png`" if end else ""))
        if shot.get("attach"):  # sent with the clay, or after the frames of a Frames shot, on the Gemini API
            head.append("**Attach:** " + " · ".join(f"`{folders.REFERENCES}/{p}.png`" for p in shot["attach"]))
        if shot.get("group") and shot["group"] in windows:
            members = windows[shot["group"]]
            at = next(i for i, m in enumerate(members) if m.id == sid)
            head.append(f"**Group:** {shot['group']} · shot {at + 1} of {len(members)} · "
                        f"{members[at].start}-{members[at].end}s")
        if shot.get("state"):
            head.append(f"**Continuity:** {shot['state']}")
        if shot.get("mood"):
            head.append(f"**Mood:** {shot['mood']}")
        if shot.get("notes"):
            head.append(f"**Check:** {shot['notes']}")
        words = len(prompt.split())
        head += ["", f"## Prompt ({words} words)", "", "```", prompt, "```", ""]

        pending.append((out_dir / f"{sid}.md", "\n".join(head) + "\n", words, "## Takes", TAKES_HEADER))
    for gid, prompt in group_prompts.items():
        names = [m.id for m in windows[gid]]
        if only and only not in gid and not any(only in n for n in names):
            continue
        pending.append((out_dir / f"{gid}.md", _group_file(root, spec, gid, windows[gid], prompt, order),
                        len(prompt.split()), "## Runs", RUNS_HEADER))
    if errors:  # a {VARIABLE} left in a prompt would reach Omni as written: write nothing
        for line in said_once(blocks) + errors:
            print(line)
        print(f"nothing written: fix the {len(errors)} error(s) above, then run `story-shorts prompts` again")
        return [], len(errors), len(blocked)
    for out, text, words, marker, header in pending:
        with records.locked(out):  # the old table is read and the file written under one lock
            takes = header
            if out.exists():
                old = out.read_text(encoding="utf-8")
                if marker in old:
                    takes = old[old.index(marker):]
            out.write_text(text + takes, encoding="utf-8", newline="\n")
        print(f"built  {out.relative_to(root).as_posix()} ({words} words)")
        built.append(out)
    for line in said_once(blocks):
        print(line)
    shown = {p.stem for p in built}  # with --only, what was built: a member brings its group's file along
    return built, 0, sum(1 for item in blocked if not only or item in shown)


def build_prompts(root, shots_path: Path | None = None, only: str | None = None) -> list[Path]:
    return _build(root, shots_path, only)[0]


def register(sub) -> None:
    p = sub.add_parser("prompts", help=f"Build {folders.PROMPTS}/Sxx.md from {SHOTS_FILE}.")
    p.add_argument("--only", help="only build shots whose id contains this text")
    p.add_argument("--allow-prompt-warnings", action="store_true",
                   help="exit 0 with blocking findings (the files are written either way)")


def run(args) -> int:
    _, problems, blocked = _build(find_root(), None, args.only)
    if blocked and not args.allow_prompt_warnings:
        print(f"{blocked} blocking finding(s) above: paid `story-shorts shot` refuses them. Fix the text and run again, "
              "or pass --allow-prompt-warnings to both")
        return 1
    return 1 if problems else 0
