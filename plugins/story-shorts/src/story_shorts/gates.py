"""The film-level gates the user approves: `pilot` (the takes of a few shots, before the rest are paid for) and
`animatic` (the whole film cut from free pictures, before the paid takes).

05_prompts/gates.json holds, for each, the files it covers with their sha256 ({"files": {path: sha256}, "ts": ...})
and, once approved, the "approved_hash" over those. A gate is stale as soon as one of its files is not the approved one.
`register` says which files a gate covers (the animatic command calls it; `approve pilot --shots` does it for takes),
`approve_gate` records the user's yes."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from story_shorts import film_facts, folders, records, shot_fields, shotfile
from story_shorts.approvals import ABSENT, _read_json, _sha256
from story_shorts.project import ProjectError

NAMES = ("pilot", "animatic")
FILE = f"{folders.PROMPTS}/gates.json"
HOW = {"pilot": "story-shorts approve pilot --shots <the pilot's shots>", "animatic": "story-shorts animatic"}
# The pilot's command approves as well as registers, so every hint at it waits for the user's yes.
BEFORE = {"pilot": "look at the pilot takes and, after the user's yes, ", "animatic": ""}


def _digest(files: dict) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()


def entry(root, name: str) -> "dict | None":
    """Gate `name`'s record in gates.json, or None when nothing is registered. An unknown name or a gates.json that is
    not valid JSON is a ProjectError."""
    if name not in NAMES:
        raise ProjectError(f"{name!r} is not a gate; the gates are {', '.join(NAMES)}")
    data = _read_json(Path(root) / FILE)
    found = data.get(name) if isinstance(data, dict) else None
    return found if isinstance(found, dict) and isinstance(found.get("files"), dict) and found["files"] else None


def _now(root, paths) -> dict:
    return {p: _sha256(Path(root) / p) or ABSENT for p in paths}


def _rel(root: Path, path) -> str:
    full = Path(path) if Path(path).is_absolute() else root / path
    if not full.is_file():
        raise ProjectError(f"{path} does not exist, so no gate can cover it")
    try:
        return full.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        raise ProjectError(f"{path} is outside the film folder") from None


def _write(root, name: str, change) -> None:
    """Apply `change(old entry)` to gate `name` as gates.json is on disk now, under its lock."""
    path = Path(root) / FILE
    _read_json(path)  # a gates.json that is not valid JSON is named, never replaced

    def apply(data):
        old = data.get(name)
        data[name] = change(old if isinstance(old, dict) else {})

    try:
        records.update_json(path, apply, default={}, kind=dict)
    except OSError as e:
        raise ProjectError(f"could not write {FILE} ({e})") from None


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def register(root, name: str, files) -> dict:
    """Say which `files` (paths in the film, or absolute paths inside it) gate `name` covers, as they are now; returns
    the record. An earlier approval stays, so registering the same files with the same bytes keeps the gate approved
    and anything else (another file name too) reads stale."""
    root = Path(root)
    entry(root, name)  # refuses an unknown name
    covered = _now(root, [_rel(root, f) for f in files])
    if not covered:
        raise ProjectError(f"the {name} gate needs at least one file")
    out = {}
    _write(root, name, lambda old: out.update(old, files=covered, ts=_stamp()) or out)
    return out


def gate_state(root, name: str) -> str:
    """"missing" (nothing registered), "unapproved", "stale" (a file is gone or changed since the approval, or other
    files were registered) or "approved"."""
    record = entry(root, name)
    if record is None:
        return "missing"
    if not record.get("approved_hash"):
        return "unapproved"
    return "approved" if _digest(_now(root, record["files"])) == record["approved_hash"] else "stale"


def approve_gate(root, name: str) -> str:
    """Record the user's yes to gate `name`'s registered files as they are on disk now."""
    record = entry(root, name)
    if record is None:
        how = BEFORE[name] or "make it with "
        raise ProjectError(f"the {name} gate has nothing registered; {how}`{HOW[name]}`")
    covered = _now(root, record["files"])
    gone = [p for p, h in covered.items() if h == ABSENT]
    if gone:
        raise ProjectError(f"the {name} gate cannot be approved: {', '.join(gone)} is missing; "
                           f"register it again ({BEFORE[name]}`{HOW[name]}`)")
    _write(root, name, lambda old: {**old, "files": covered, "approved_hash": _digest(covered), "ts": _stamp()})
    return f"approved {name}: {', '.join(covered)}"


def pilot_files(root, sids) -> list:
    """The clip of each shot in `sids` that the pilot covers: its kept take, else its newest; for an edit-only shot
    that of the shot it is made from, or the take its "from" names."""
    out = []
    for sid in sids:
        source, take = shot_fields.take_source(root, sid)  # an edit-only shot is seen in another shot's take
        clip = shotfile.named_take(root, source, take)[0]
        if clip is None and take is None:
            clip = shotfile.newest_take(root, source)[0]
        if clip is None:
            raise ProjectError(f"{sid} has no take, so it cannot be part of the pilot")
        out.append(clip)
    return out


def gate_needed(root) -> bool:
    """Whether the film should pass the gates before its paid takes: it has a driver shot, or is photoreal, mixed or has
    real people."""
    return film_facts.needs_route_reason(root) or shot_fields.has_driver_shot(root)


def lines(root) -> list[str]:
    """What `status` prints about the gates: one line for each that is registered, or missing on a film that needs
    them. Never raises."""
    out = []
    try:
        needed = gate_needed(root)
        for name in NAMES:
            state = gate_state(root, name)
            if state == "missing" and not needed:
                continue
            what = {"approved": "",
                    "unapproved": f" (look at it and, after the user's yes, story-shorts approve {name})",
                    "stale": (" (a file changed since the approval; look at it and, after the user's yes, "
                              f"story-shorts approve {name})"),
                    "missing": f" (not registered yet: {BEFORE[name]}{HOW[name]})"}[state]
            if name == "animatic" and state != "missing":
                from story_shorts import animatic  # lazily: animatic imports this module, and the image libraries

                try:
                    animatic.check_current(root)  # what `approve animatic` refuses is not offered for approval
                except ProjectError as e:  # also a changed shots.json, which the hashes of the files cannot say
                    state, what = "stale", f" ({e})"
            out.append(f"{name.capitalize()} gate: {state}{what}")
    except (ProjectError, OSError, ValueError, TypeError, AttributeError) as e:
        out.append(f"warn  gates: {e}")
    return out
