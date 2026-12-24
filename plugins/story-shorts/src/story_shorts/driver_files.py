"""A driver shot's folder and approval: 03_blender/shots/<shot>/driver/, the textured render of stand-ins that a video
model edits into footage.

`driver.json` describes `<shot>_driver.mp4`: {"schema": 1, "shot", "fps", "frames", "duration_s", "size": [w, h],
"light_state", "camera": {...}, "movers": [mask names of everything that moves], "locked_props": [mask names],
"people": [...], "first_pose", "last_pose", "sha256"}, "sources" (the files it was rendered from), and after the user's
yes "approved_hash", "inputs" and, when they confirmed it, "face_free". The states are clay.py's, over the mp4.

What a paid job is sent is kept in `sent/<digest>/` (keep_sent), and the take's row names the digest, so the take is
compared with that driver even after the shot is rendered again."""
import hashlib
import importlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from story_shorts import characters, clay, records
from story_shorts.approvals import _rel, _sha256, character_keys, record_inputs, render_state
from story_shorts.project import ProjectError

# What an approval adds to driver.json; a new render keeps these, and each holds only while its sha256 matches.
APPROVAL_KEYS = ("approved_hash", "inputs", "check_override", "face_free")


@dataclass(frozen=True)
class DriverPaths:
    dir: Path
    mp4: Path
    json: Path
    sheet: Path
    beauty: Path      # beauty/f_0001.png, ... (1-based, one per frame)
    masks: Path       # masks/<name>/f_0001.png (white = visible pixels)
    props_rgba: Path
    preview_top: Path
    preview_side: Path
    progress: Path
    measure: Path


def driver_paths(root, sid: str) -> DriverPaths:
    d = clay.clay_paths(root, sid).blend.parent / "driver"  # clay_paths also refuses what is not a shot id
    return _paths_in(d, sid)


def _paths_in(d: Path, sid: str) -> DriverPaths:
    return DriverPaths(d, d / f"{sid}_driver.mp4", d / "driver.json", d / f"{sid}_driver_sheet.png", d / "beauty",
                       d / "masks", d / "props_rgba", d / "preview_top.png", d / "preview_side.png",
                       d / "progress.json", d / "measure.json")


def load(root, sid: str) -> "dict | None":
    """driver.json, or None when there is none; one that is not valid JSON is a ProjectError."""
    return clay._load(root, driver_paths(root, sid))


def seconds(root, sid: str) -> "float | None":
    """The length of the shot's driver render ("duration_s"), or None when it cannot be read."""
    try:
        return float(load(root, sid)["duration_s"])
    except (ProjectError, OSError, KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------- what a paid job was sent

_SENT_NOTE = re.compile(r"\bdriver sha ([0-9a-f]{12})\b")


def sent_note(digest: str) -> str:
    """How a take's row names the driver it was made from."""
    return f"driver sha {digest}"


def sent_digest(notes: str) -> "str | None":
    """The driver a take's row names, or None."""
    m = _SENT_NOTE.search(notes or "")
    return m.group(1) if m else None


def _kept_paths(root, sid: str, digest: str) -> DriverPaths:
    return _paths_in(driver_paths(root, sid).dir / "sent" / digest, sid)


def keep_sent(root, sid: str, blob: bytes) -> str:
    """Keep the driver a paid job is about to be sent (`blob`, the approved mp4's bytes) with its driver.json and masks,
    and return its digest."""
    digest = hashlib.sha256(blob).hexdigest()[:12]
    p, kept = driver_paths(root, sid), _kept_paths(root, sid, digest)
    with records.locked(kept.json):  # two takes of one driver may be starting
        if not kept.json.is_file():
            shutil.rmtree(kept.dir, ignore_errors=True)
            kept.dir.mkdir(parents=True)
            kept.mp4.write_bytes(blob)
            if p.masks.is_dir():
                shutil.copytree(p.masks, kept.masks)
            records.write_json(kept.json, load(root, sid))  # last: a folder that has it is whole
    return digest


def sent_paths(root, sid: str, digest: "str | None") -> "DriverPaths | None":
    """The files of the driver `digest`: the copy kept when it was sent, else the shot's render while it is still that
    one; None when the film holds it no longer."""
    if not digest:
        return None
    kept = _kept_paths(root, sid, digest)
    if kept.mp4.is_file() and kept.json.is_file():
        return kept
    now = driver_paths(root, sid)
    return now if (_sha256(now.mp4) or "").startswith(digest) else None


def read(root, paths: DriverPaths) -> "dict | None":
    """The driver.json of `paths` (the shot's render, or a kept copy), as `load` reads it."""
    return clay._load(root, paths)


def record_render(root, sid: str, data: dict, sources=()) -> dict:
    """Write driver.json for a fresh render, the mp4 already in place: `data` holds the render's own keys; "schema",
    "shot" and the mp4's "sha256" are filled in, and `sources` (the files the render was made from, such as the library
    .blend, as paths in the film or absolute) are kept as "sources", relative to the film. An earlier approval is kept: it reads approved again only when the
    new mp4 is the approved one. Returns what was written."""
    p = driver_paths(root, sid)
    digest = _sha256(p.mp4)
    if digest is None:
        raise ProjectError(f"{p.mp4.name} is missing, so there is no driver render to record")
    new = {**{k: v for k, v in data.items() if k not in APPROVAL_KEYS}, "schema": 1, "shot": sid, "sha256": digest,
           "sources": [_rel(root, Path(root) / str(s).replace("\\", "/")) for s in sources]}
    return clay._update(root, p, lambda old: {**new, **{k: old[k] for k in APPROVAL_KEYS if k in old}})


def driver_state(root, sid: str) -> str:
    """"missing" (no driver render yet), "unapproved", "stale" (the mp4 changed since approval), "review" (the mp4 is
    the approved one, but a rule or file it was built from changed since) or "approved"."""
    data = load(root, sid)
    return render_state(root, data, driver_paths(root, sid).mp4, (data or {}).get("inputs"))


def _inputs(root, sid: str, data: dict) -> dict:
    """What the driver is built from, with sha256s: the rule sections and stand-in of each of the shot's characters,
    and the files the render listed."""
    dirs = [Path(root) / characters.CHARACTERS / n for n in clay._shot_character_names(root, sid)]
    return record_inputs(root, character_keys(root, dirs, standins=True) + list(data.get("sources") or []))


def _gate(root, sid: str, override: "str | None"):
    """motion_check.gate's verdict (an object with refuse, message, warnings and overridden, like
    clay_check.GateResult), or None where the motion checks are not installed."""
    try:
        motion_check = importlib.import_module("story_shorts.motion_check")
    except ModuleNotFoundError as e:
        if e.name != "story_shorts.motion_check":  # its own missing dependency must not pass for "no checks"
            raise
        return None
    return motion_check.gate(root, sid, override)


def approve_driver(root, sid: str, override: "str | None" = None, face_free: bool = False) -> str:
    """Record the sha256 of the driver mp4 as approved. Must-fix motion flags refuse unless `override` (the user's
    reason) accepts them. `face_free` records that the USER confirmed no real face and no private text is visible in
    it: a driver take may put the file on a public URL. Without it an earlier confirmation is dropped."""
    from story_shorts import clay_check  # lazily: it pulls in numpy

    p = driver_paths(root, sid)
    data = load(root, sid)
    digest = _sha256(p.mp4)
    if data is None or digest is None:
        raise ProjectError(f"{sid} has no driver render yet; run story-shorts driver {sid}")
    if data.get("sha256") and digest != data["sha256"]:
        raise ProjectError(f"{p.mp4.name} changed after the driver render, so driver.json no longer describes it; "
                           f"run story-shorts driver {sid} again")
    result = _gate(root, sid, override)
    if result is not None:
        if result.refuse:
            raise ProjectError(result.message)
        for line in result.warnings:
            print(f"warn  {line}")
    inputs = _inputs(root, sid, data)
    dropped = []

    def approve(cur: dict) -> None:
        cur["approved_hash"] = digest
        cur["inputs"] = inputs
        if override and result is not None and result.overridden:
            cur["check_override"] = clay_check.override_record(result, override)
        else:
            cur.pop("check_override", None)
        if face_free:
            cur["face_free"] = {"by": "user", "sha256": digest}
        elif (cur.pop("face_free", None) or {}).get("sha256") == digest:
            dropped.append(True)

    clay._update(root, p, approve)
    note = " (face-free)" if face_free else ""
    if dropped:
        note = (" (the face-free confirmation is dropped, so no driver take is sent; to give it again: "
                f"story-shorts approve {sid}:driver --face-free)")
    return f"approved {sid}:driver: {p.mp4.relative_to(root).as_posix()}{note}"


def is_face_free(root, sid: str) -> bool:
    """True while the user's face-free confirmation is for the driver mp4 that is on disk now."""
    record = (load(root, sid) or {}).get("face_free")
    digest = _sha256(driver_paths(root, sid).mp4)
    return bool(digest) and isinstance(record, dict) and record.get("by") == "user" and record.get("sha256") == digest
