"""Who and what is where across each join: one shot's `state_out` against the next shot's `state_in`.

Shots are written one at a time, so a prop that slides out of one shot and is at rest elsewhere in the next, a door
that is open for no reason or a character back in an earlier place is seen only once the film is cut together. Each
declared state says what a shot starts and ends with (see shot_fields.parse_state), and `differences` lists where two
neighbours disagree. Only what both sides declare is compared, except that an entity on one side that is absent or
"out" on the other counts. The later shot's "state_reason" says a change is planned.

A second rule needs no difference: in one unchanged camera setup, something that leaves by one side of the screen and
enters from the other reads as having jumped, even when the two states agree with the plan.

`prompts` prints `warnings`; `animatic` and `check-cuts` put the same states beside the pictures."""
import re
from typing import NamedTuple

from story_shorts import shot_fields
from story_shorts.project import ProjectError

_VARIABLE = re.compile(r"\{\w+\}")


class Difference(NamedTuple):
    key: str    # "room", "light", a door or an entity id: what a "state_reason" object names
    group: str  # the state key it is under: "room", "light", "doors" or "entities"
    text: str   # in words


class Join(NamedTuple):
    before: str      # the earlier shot's id
    after: str       # the later shot's id
    state_out: dict  # of the earlier shot, {} when it declares none
    state_in: dict   # of the later shot
    unexplained: list  # of Difference: what no "state_reason" covers
    explained: list    # of Difference: what one covers
    reason: object     # the later shot's "state_reason" (text, {key: text} or None)


def _present(entity) -> bool:
    return entity is not None and entity.get("at") != "out"


def _same_place(a: str, b: str) -> bool:
    """Two values of "at". "in" only says the thing is in the picture, so it agrees with any place but "out"."""
    a, b = a.strip().lower(), b.strip().lower()
    return a == b or ("in" in (a, b) and "out" not in (a, b))


def _place(at: str) -> str:
    """An entity's "at" in words, for every reader: the join warnings and sheets, the animatic's table and what the
    take review is told."""
    if at.startswith("held:"):
        return f"held by {at[5:]}"
    return {"in": "in the picture", "out": "out of the picture"}.get(at, f"at {at}")


def _where(entity, out: str) -> str:
    """Where `entity` is, in words; `out` for one that is out of the picture or not listed."""
    if not _present(entity):
        return out
    said = _place(entity.get("at", "in"))
    return f"{said}, at rest" if entity.get("motion") == "rest" else said


def _entity_differences(who: str, a, b) -> list:
    if not (_present(a) and _present(b)):
        if _present(a) == _present(b):  # out or unlisted on both sides
            return []
        text = f"{who} is {_where(a, 'out of the picture')} at the end and {_where(b, 'not there')} at the start"
        return [Difference(who, "entities", text)]
    out = []
    if "at" in a and "at" in b and not _same_place(a["at"], b["at"]):
        was, now = (_place(e["at"]).removeprefix("at ") for e in (a, b))
        out.append(f"{who} moved from {was} to {now}")
    for key in shot_fields.ENTITY_WORDS:
        if key in a and key in b and a[key] != b[key]:
            out.append(f"{who} {key} {a[key]} -> {b[key]}")
    return [Difference(who, "entities", text) for text in out]


def differences(prev: dict, cur: dict) -> list:
    """Where the parsed state `prev` (a shot's state_out) and `cur` (the next shot's state_in) disagree. A change of
    room is reported alone: the doors, light and entities of another place are not comparable."""
    a_room, b_room = prev.get("room"), cur.get("room")
    if a_room and b_room and a_room.strip().lower() != b_room.strip().lower():
        return [Difference("room", "room", f"room {a_room} -> {b_room}")]
    out = []
    if prev.get("light") and cur.get("light") and prev["light"].strip().lower() != cur["light"].strip().lower():
        out.append(Difference("light", "light", f"light {prev['light']} -> {cur['light']}"))
    a_doors, b_doors = prev.get("doors", {}), cur.get("doors", {})
    out += [Difference(door, "doors", f"door {door} {a_doors[door]} -> {b_doors[door]}")
            for door in a_doors if door in b_doors and a_doors[door] != b_doors[door]]
    if "entities" in prev and "entities" in cur:
        a_all, b_all = prev["entities"], cur["entities"]
        for who in dict.fromkeys([*a_all, *b_all]):
            out += _entity_differences(who, a_all.get(who), b_all.get(who))
    return out


def crossings(prev: dict, cur: dict) -> list:
    """What leaves by one side of the screen at the end of `prev` and enters from the other in `cur` ("out" or moving on
    both sides of the cut). Only a jump when the camera has not changed, which the caller knows (see `same_setup`)."""
    out = []
    a_all, b_all = prev.get("entities", {}), cur.get("entities", {})
    for who, a in a_all.items():
        b = b_all.get(who)
        if b is None or {a.get("screen"), b.get("screen")} != {"left", "right"}:
            continue
        if all(e.get("at") == "out" or e.get("motion") == "moving" for e in (a, b)):
            out.append(Difference(who, "entities", f"{who} leaves screen {a['screen']} and comes in from screen "
                                                   f"{b['screen']} in the same camera setup, which reads as a jump"))
    return out


def _framing(shot: dict) -> str:
    """The first sentence of the camera field without its variables: the size and angle the shot is framed at."""
    camera = shot.get("camera")
    if not isinstance(camera, str):
        return ""
    first = re.split(r"(?<=[.!?])\s+", _VARIABLE.sub(" ", camera).strip(), maxsplit=1)[0]
    return re.sub(r"[^a-z0-9]+", " ", first.lower()).strip()


def same_setup(a: dict, b: dict) -> bool:
    """Whether shot `b` is filmed from where shot `a` was: it is chained to it, or both are in one "scene" and their
    camera fields open with the same framing sentence."""
    if b.get("chain"):
        return True
    scene = str(a.get("scene") or "").strip().lower()
    return scene == str(b.get("scene") or "").strip().lower() and bool(_framing(a)) and _framing(a) == _framing(b)


def explains(reason, difference: Difference) -> bool:
    """Whether a "state_reason" covers `difference`: text covers all, an object the keys (or state keys) it names."""
    if isinstance(reason, str):
        return True
    return isinstance(reason, dict) and (difference.key in reason or difference.group in reason)


def state_of(shot: dict, key: str) -> dict:
    """The shot's "state_in" or "state_out", parsed; {} when it has none or it is malformed (`prompts` names that)."""
    try:
        return shot_fields.parse_state(shot.get(key), key)
    except ProjectError:
        return {}


def joins(spec: dict) -> list:
    """Every join of `spec` (shots.json as read: "shots" and "defaults") in film order."""
    defaults = spec.get("defaults") if isinstance(spec.get("defaults"), dict) else {}
    shots = [{**defaults, **s} for s in spec.get("shots", []) if isinstance(s, dict) and s.get("id")]
    return [join(a, b) for a, b in zip(shots, shots[1:])]


def join(a: dict, b: dict) -> Join:
    """The join of shot `a` to shot `b` (their rows with the defaults merged)."""
    state_out, state_in = state_of(a, "state_out"), state_of(b, "state_in")
    found = differences(state_out, state_in)
    if same_setup(a, b):
        found += crossings(state_out, state_in)
    reason = b.get("state_reason")
    return Join(a.get("id"), b.get("id"), state_out, state_in, [d for d in found if not explains(reason, d)],
                [d for d in found if explains(reason, d)], reason)


def warnings(spec: dict) -> list:
    """One `warn  <later shot>: ...` line per join with a difference no "state_reason" covers."""
    return [f"warn  {j.after}: join {j.before}>{j.after}: {'; '.join(d.text for d in j.unexplained)}; say how in "
            f'"state_reason" on {j.after}, or put the states right' for j in joins(spec) if j.unexplained]


def describe(state: dict) -> list:
    """A state as short lines: the set first, then one per entity."""
    if not state:
        return ["no state declared"]
    head = [f"{key} {state[key]}" for key in ("room", "light") if key in state]
    head += [f"door {door} {word}" for door, word in state.get("doors", {}).items()]
    lines = [", ".join(head)] if head else []
    for who, e in state.get("entities", {}).items():
        said = [_place(e["at"])] if "at" in e else []
        said += [f"{key} {e[key]}" for key in ("screen", "facing") if key in e]
        said += [{"rest": "at rest", "moving": "moving"}[e["motion"]]] if "motion" in e else []
        lines.append(f"{who}: {', '.join(said) or 'present'}")
    return lines
