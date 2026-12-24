"""The optional keys of a shot in 05_prompts/shots.json beyond the prompt fields: what each may hold, and the readers
every command shares, so no two of them read a key differently. `prompts` validates them all (`check_shot`).

`route_reason` and `eyeline` are text; `to_camera` is true or a list of character ids (a deliberate look into the lens);
`state_in` and `state_out` are state objects (`parse_state`); `state_reason` (on the later shot) is text or
{key: text}; `beats` is {name: seconds}; `motion_checks` is an object that motion_check reads; `edit` is what the cut
does with the shot (see edit_ops), and one with "from" makes the shot edit-only."""
import copy
from pathlib import Path

from story_shorts.project import ProjectError

STATE_KEYS = ("room", "light", "doors", "entities")
ENTITY_KEYS = ("at", "screen", "facing", "motion")
ENTITY_WORDS = {"screen": ("left", "centre", "right"), "facing": ("left", "right", "away", "camera"),
                "motion": ("rest", "moving")}
DOOR_WORDS = ("open", "closed", "ajar")


def _either(words) -> str:
    return ", ".join(f'"{w}"' for w in words[:-1]) + f' or "{words[-1]}"'


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _object(raw, where: str, keys: "tuple | None" = None) -> dict:
    """`raw` when it is an object holding only `keys` (any keys when None); else a ProjectError."""
    if not isinstance(raw, dict):
        raise ProjectError(f"{where} must be an object")
    unknown = [k for k in raw if keys is not None and k not in keys]
    if unknown:
        raise ProjectError(f"{where} has unknown key(s) {', '.join(map(repr, unknown))}; the known keys are "
                           f"{', '.join(keys)}")
    return raw


def parse_state(raw, where: str) -> dict:
    """A shot's `state_in` or `state_out`, checked and copied; {} when `raw` is None. Every part is optional and only
    what is declared is returned: {"room": text, "light": text, "doors": {door: "open"|"closed"|"ajar"}, "entities":
    {id: {"at": "in"|"out"|"held:<id>"|a place, "screen": "left"|"centre"|"right", "facing":
    "left"|"right"|"away"|"camera", "motion": "rest"|"moving"}}}. `where` starts the ProjectError of a bad shape."""
    if raw is None:
        return {}
    _object(raw, where, STATE_KEYS)
    for key in ("room", "light"):
        if key in raw and not _text(raw[key]):
            raise ProjectError(f"{where}.{key} must be text")
    for door, word in _object(raw.get("doors", {}), f"{where}.doors").items():
        if word not in DOOR_WORDS:
            raise ProjectError(f"{where}.doors.{door} is {word!r}; expected {_either(DOOR_WORDS)}")
    for who, entity in _object(raw.get("entities", {}), f"{where}.entities").items():
        at = f"{where}.entities.{who}"
        _object(entity, at, ENTITY_KEYS)
        if "at" in entity and (not _text(entity["at"]) or entity["at"].strip() == "held:"):
            raise ProjectError(f'{at}.at is {entity["at"]!r}; expected "in", "out", "held:<id>" or a place')
        for key, words in ENTITY_WORDS.items():
            if key in entity and entity[key] not in words:
                raise ProjectError(f"{at}.{key} is {entity[key]!r}; expected {_either(words)}")
    return copy.deepcopy(raw)


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < float("inf")


def check_shot(shot: dict, where: str) -> None:
    """Refuse a malformed optional key of one shot (with the defaults merged); `where` starts the message. `route` and
    `edit` are checked by their own commands (prompts, cut)."""
    for key in ("route_reason", "eyeline"):
        if key in shot and not _text(shot[key]):
            raise ProjectError(f'{where}: "{key}" must be text')
    look = shot.get("to_camera", False)
    if not (isinstance(look, bool) or (isinstance(look, list) and all(_text(n) for n in look))):
        raise ProjectError(f'{where}: "to_camera" must be true or a list of character ids')
    for key in ("state_in", "state_out"):
        parse_state(shot.get(key), f'{where}: "{key}"')
    reason = shot.get("state_reason")
    if "state_reason" in shot and not (_text(reason) or (isinstance(reason, dict) and reason
                                                         and all(_text(v) for v in reason.values()))):
        raise ProjectError(f'{where}: "state_reason" must be text, or an object of texts such as '
                           '{"<id>": "why it changed"}')
    named = shot.get("beats", {})
    if not (isinstance(named, dict) and all(_number(v) for v in named.values())):
        raise ProjectError(f'{where}: "beats" must be an object of seconds into the shot, such as {{"door": 2.5}}')
    if not isinstance(shot.get("motion_checks", {}), dict):
        raise ProjectError(f'{where}: "motion_checks" must be an object')


def is_edit_only(raw_shot: dict) -> bool:
    """True for a shot made from another shot's take (its `edit` has a "from"; null is unset): it has no action, prompt,
    clay or take of its own to generate."""
    edit = raw_shot.get("edit")
    return isinstance(edit, dict) and edit.get("from") is not None


def take_source(root, sid: str) -> tuple:
    """(shot, take) whose take shot `sid` is seen in: for an edit-only shot, the ones its "from" names (take None: the
    kept one); else (sid, None). An edit-only shot has no take of its own."""
    entry = shot_entry(root, sid)
    source = entry["edit"]["from"] if is_edit_only(entry) else None
    if isinstance(source, dict) and _text(source.get("shot")):
        return source["shot"], source.get("take")
    return sid, None


def refuse_edit_only(root, sid: str) -> None:
    """Refuse a command that works on a shot's own take, prompt or clay for a shot made from another shot's take, and
    name that shot."""
    source, take = take_source(root, sid)
    if source != sid:
        shown = f"{source}'s {take or 'kept'} take"
        raise ProjectError(f'{sid} is made from {shown} (its "edit" has "from"), so it has no take, prompt file or '
                           f"clay of its own: run this on {source}")


def shot_ranges(ids: list, order: list) -> str:
    """The shots `ids`, listed short: in the film's `order`, three or more neighbours read "S01-S10", and the count
    follows when any are folded."""
    at = {sid: n for n, sid in enumerate(order)}
    runs = []
    for sid in sorted(ids, key=at.__getitem__):
        if runs and at[sid] == at[runs[-1][-1]] + 1:
            runs[-1].append(sid)
        else:
            runs.append([sid])
    text = ", ".join(f"{r[0]}-{r[-1]}" if len(r) > 2 else ", ".join(r) for r in runs)
    return f"{text} ({len(ids)} shots)" if any(len(r) > 2 for r in runs) else text


def to_camera_ids(raw_shot: dict) -> "bool | set":
    """Who is meant to look into the lens: True (anyone), a set of character ids, or False when the key is unset.
    A list item that is no id (`prompts` refuses it) is left out, so a command that skips that check still runs."""
    look = raw_shot.get("to_camera")
    return {n for n in look if _text(n)} if isinstance(look, list) else look is True


def beats(raw_shot: dict) -> dict:
    """The shot's named action beats as {name: seconds}; {} when it has none."""
    named = raw_shot.get("beats")
    return {k: float(v) for k, v in named.items() if _number(v)} if isinstance(named, dict) else {}


def has_driver_shot(root: Path) -> bool:
    """True when a generated shot of shots.json is on the "driver" route (an edit-only one is not generated)."""
    from story_shorts import look_light  # lazily: it pulls in the image libraries

    spec = look_light.read_spec(root)
    shots = (look_light.merged(spec, sid) for sid in look_light.order(spec))
    return any(s.get("route") == "driver" and not is_edit_only(s) for s in shots)


def shot_entry(root: Path, sid: str) -> dict:
    """Shot `sid`'s row of shots.json over the file's "defaults"; {} when the file or the shot cannot be read."""
    from story_shorts import look_light  # lazily: it pulls in the image libraries

    return look_light.merged(look_light.read_spec(root), sid)
