"""Approvals: record that the user said yes to a frame, with the sha256 of its image.

`approve` marks a frame in 04_frames/frames.json approved. A frame counts as approved only while its
image is still the one that was approved (`is_approved`). `<shot>:clay` approves a shot's clay instead
(clay.approve_clay records the sha256 of its mp4), `<shot>:driver` its driver render (driver_files.approve_driver),
`pilot` or `animatic` a film-level gate (gates.py), and a path under 02_references/ a real person's reference image
(face_refs.py).

An approval also records what the item was built from (`inputs`: a sha256 for each rule section of its
characters' `character.md`, and for a clay its stand-ins, the shot's `.blend` and the scripts in the shot's folder
(not the two shared scripts), for a frame its reference images). When one of them changes the item "needs review": its own file is the one that was approved, but it was made under a
rule or an input that has since changed. An approval with no record (made by an older story-shorts) is left alone.
"""
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from story_shorts import folders, records
from story_shorts.project import ProjectError

FRAMES = f"{folders.FRAMES}/frames.json"
# the character.md sections a clay or a frame is built from, each hashed on its own so a report can name it
SECTIONS = ("Locked description", "Proportions", "Moving", "Cannot", "User notes", "Never changes")
ABSENT = "absent"  # recorded for a section or file that does not exist


def _sha256(path: Path) -> str | None:
    """sha256 of the file's bytes, or None when the file is missing."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def _read_json(path: Path) -> dict | None:
    """The raw JSON (no variable resolution), or None when the file is missing."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        raise ProjectError(f"{path.name} is not valid JSON: {e}") from None


def _write_json(path: Path, data: dict) -> None:
    """Atomic write: UTF-8, LF, indent 2, non-ASCII kept as is (see records)."""
    try:
        records.write_json(path, data)
    except OSError as e:
        raise ProjectError(f"could not write {path.name} ({e}); the new version is in {path.name}.part") from None


# ---------------------------------------------------------------- inputs: what an approved item was built from

def _rel(root: Path, path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def section_hash(md: Path, heading: str) -> str:
    """sha256 of the text under `## <heading>` in a markdown file (to the next heading of level 1 or 2), with
    whitespace normalised so re-wrapping a line is no change; ABSENT when the file or the heading is missing."""
    try:
        lines = Path(md).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return ABSENT
    body, inside = [], False
    for line in lines:
        if re.match(r"#{1,2}\s", line):
            if inside:
                break
            inside = line.lstrip("#").strip().lower() == heading.lower()
        elif inside:
            body.append(line)
    if not inside:
        return ABSENT
    return hashlib.sha256(" ".join(" ".join(body).split()).encode("utf-8")).hexdigest()


def _split_key(key: str) -> tuple[str, str]:
    """(file, section) of a recorded key. It is `<file>#<Section>` only when the part before the last `#` ends in
    `.md` and the part after it is one of SECTIONS; anything else is a file (whose name may hold a `#`)."""
    path, sep, heading = key.rpartition("#")
    if sep and path.lower().endswith(".md") and heading in SECTIONS:
        return path, heading
    return key, ""


def _input_hash(root: Path, key: str) -> str:
    """The current hash of one recorded input: `<file>#<Section>` is a section of a markdown file, else a file."""
    path, heading = _split_key(key)
    if heading:
        return section_hash(Path(root) / path, heading)
    return _sha256(Path(root) / path) or ABSENT


def record_inputs(root: Path, keys) -> dict:
    """{key: sha256} for the inputs `keys`, as they are now."""
    return {k: _input_hash(root, k) for k in keys}


def character_keys(root: Path, dirs, *, standins: bool = False) -> list[str]:
    """The inputs that come from characters: each rule section of `<folder>/character.md` and, with `standins`,
    the stand-in (or the user's own model) of each."""
    keys = []
    for d in dirs:
        md = _rel(root, Path(d) / "character.md")
        keys += [f"{md}#{s}" for s in SECTIONS]
        if standins:
            from story_shorts import standin  # lazy: it pulls in numpy and PIL

            try:
                blend = standin._blend_for(Path(root), Path(d).name)[0]
            except ProjectError:  # none yet: record the place a stand-in would go, as absent
                blend = Path(root) / standin.STANDINS / f"{Path(d).name}.blend"
            keys.append(_rel(root, blend))
    return keys


def _describe(*keys: str) -> str:
    """How a reason names the recorded `keys` of one file."""
    path = _split_key(keys[0])[0]
    named = [heading for _path, heading in map(_split_key, keys) if heading]
    if not named:
        return path
    listed = f"{', '.join(named[:-1])} and {named[-1]}" if len(named) > 1 else named[0]
    return f"{listed} in {path}"


def route(approve_id: str) -> str:
    """What clears a changed rule or reference: the reviewer looks, then the item is approved again."""
    return ("have the reviewer check it against the change, then, after the user's yes, approve it again "
            f"(story-shorts approve {approve_id})")


def review_reasons(root: Path, record, overrides: dict | None = None, approve_id: str | None = None) -> list[str]:
    """What changed since `record` (an item's `inputs`), as "Moving in <file> changed since the approval", the
    changed sections of one file in one reason ("Moving and Cannot in <file> ..."). With
    `approve_id` (what `story-shorts approve` takes for the item) each reason ends with the route that clears it
    (`route`). `overrides` maps an input's key to the text that replaces its reason (an input whose fix is not
    "have it reviewed"). A missing or malformed record (an approval from before inputs were recorded) is
    unchanged: no reasons."""
    if not isinstance(record, dict):
        return []
    overrides = overrides or {}
    tail = f"; {route(approve_id)}" if approve_id else ""
    changed: dict = {}  # a file (or an input with a reason of its own) -> its changed keys, in recorded order
    for k, h in record.items():
        if isinstance(k, str) and _input_hash(root, k) != h:
            changed.setdefault(k if k in overrides else _split_key(k)[0], []).append(k)
    return [overrides.get(keys[0]) or f"{_describe(*keys)} changed since the approval{tail}"
            for keys in changed.values()]


def frame_inputs(root: Path, job: dict) -> dict:
    """What a frame job is built from: the rule sections of each character its prompt names, and each reference
    image it lists. The characters are found as the frame command's reference check finds them."""
    from story_shorts import characters, jobs

    root = Path(root)
    prompt = str(job.get("prompt", ""))
    try:
        data = _read_json(root / FRAMES) or {}
        prompt = jobs.expand(prompt, jobs.resolve_spec(root, data, read_style=False)["variables"])
    except ProjectError:  # an unresolvable {VARIABLE}: the words as written still name the characters
        pass
    keys = character_keys(root, characters.named_characters(root, prompt))
    try:  # the images it is built from: its refs, or the source of a crop or compose job
        sources = jobs._sources(job)
    except ProjectError:  # not listed as paths: `frames` says so
        sources = []
    keys += [r.replace("\\", "/") for r in sources]
    return record_inputs(root, keys)


# ---------------------------------------------------------------- state

def render_state(root: Path, data: "dict | None", video: Path, inputs) -> str:
    """The approval state of a rendered video (a clay, a driver) from its record `data` and recorded `inputs`:
    "missing" (no record or no video), "unapproved", "stale" (the video is not the approved one), "review" (it is, but
    an input changed since) or "approved"."""
    digest = _sha256(video)
    if data is None or digest is None:
        return "missing"
    if not data.get("approved_hash"):
        return "unapproved"
    if digest != data["approved_hash"]:
        return "stale"
    return "review" if review_reasons(root, inputs) else "approved"


def is_approved(job: dict, root: Path) -> bool:
    """Approved, and its image is still the one that was approved."""
    return (job.get("status") == "approved" and bool(job.get("approved_hash"))
            and _sha256(Path(root) / job["out"]) == job["approved_hash"])


def _frame_state(job: dict, root: Path) -> str | None:
    """"ok", "review" (approved, but an input changed since), "unapproved" or "changed" for a frame job whose
    image exists; None when there is no image yet."""
    if _sha256(Path(root) / job["out"]) is None:
        return None
    if is_approved(job, root):
        return "review" if review_reasons(root, job.get("inputs")) else "ok"
    return "changed" if job.get("status") == "approved" and job.get("approved_hash") else "unapproved"


def _frame_jobs(root: Path) -> list[dict]:
    data = _read_json(Path(root) / FRAMES)
    return [j for j in (data or {}).get("jobs", []) if isinstance(j, dict) and "id" in j and "out" in j]


def frame_problems(root: Path, paths) -> list[tuple]:
    """What is wrong with the frame images a shot would send, as (job id, path, problem) in the order of `paths`.
    Only an image that is the `out` of a job in 04_frames/frames.json is judged, as "not approved" or "changed
    after it was approved" (is_approved): nothing records where any other image came from."""
    root = Path(root)
    by_out = {(root / j["out"]).resolve(): j for j in _frame_jobs(root)}
    found = []
    for p in paths:
        job = by_out.get(Path(p).resolve())
        state = _frame_state(job, root) if job else None
        if state in ("unapproved", "changed", "review"):
            if state == "review":
                why = "built from inputs that changed (" + "; ".join(review_reasons(root, job["inputs"])) + ")"
            else:
                why = "not approved" if state == "unapproved" else "changed after it was approved"
            found.append((job["id"], job["out"].replace("\\", "/"), why))
    return found


def frame_states(root: Path) -> tuple:
    """(unapproved, changed) frame job ids, for `status`: frames that have an image but no approval, and frames
    whose image changed after their approval."""
    states = [(j["id"], _frame_state(j, root)) for j in _frame_jobs(root)]
    return [i for i, s in states if s == "unapproved"], [i for i, s in states if s == "changed"]


def frame_review(root: Path) -> list[str]:
    """For `status`: why each approved frame needs review, one line per reason ("S02_start frame: Moving in ...
    changed since the approval; have the reviewer check it ..., then, after the user's yes, approve it again
    (story-shorts approve S02_start)"). Not `frame_states`' changed frames: here the image is still the approved one."""
    return [f"{j['id']} frame: {r}" for j in _frame_jobs(root) if _frame_state(j, root) == "review"
            for r in review_reasons(root, j["inputs"], approve_id=j["id"])]


# ---------------------------------------------------------------- what an approval now says about a file

@dataclass(frozen=True)
class FileState:
    """What the approval of one file says now. `kind` is the sort of item ("frame", "clay", ...), `id` what `story-shorts
    approve` takes for it, `state` one of STATES, `reasons` why an approved item needs review, `command` what the
    user's next step runs, `approved_hash` the sha256 of the version that was approved (None when none was)."""
    kind: str
    id: str
    state: str
    command: str
    reasons: tuple = field(default_factory=tuple)
    approved_hash: str | None = None


# "ok": the file is the approved one. "review": it is, but an input changed since. "changed": it is not the approved
# one. "rerender": not the approved one, and its record no longer describes it, so it cannot be approved as it is.
# "unapproved": no approval yet. Every state has a sentence in `describe`.
STATES = ("ok", "review", "changed", "rerender", "unapproved")


def _frame_file_state(root: Path, rel: str) -> "FileState | None":
    target = (Path(root) / rel).resolve()
    job = next((j for j in _frame_jobs(root) if (Path(root) / j["out"]).resolve() == target), None)
    state = _frame_state(job, root) if job else None
    if state is None:
        return None
    reasons = tuple(review_reasons(root, job.get("inputs"))) if state == "review" else ()
    return FileState("frame", job["id"], state, f"story-shorts approve {job['id']}", reasons,
                     job.get("approved_hash") or None)


def _render_shot(rel: str, folder: str) -> "str | None":
    """The shot id when `rel` is 03_blender/shots/<shot>/<folder>/<shot>_<folder>.mp4, else None."""
    parts = rel.replace("\\", "/").split("/")
    shots = folders.BLENDER_SHOTS.split("/")
    n = len(shots)
    if len(parts) != n + 3 or parts[:n] != shots or parts[n + 1] != folder or parts[n + 2] != f"{parts[n]}_{folder}.mp4":
        return None
    return parts[n]


def _render_file_state(root: Path, kind: str, sid: str, state: str, data: dict, video: Path, inputs,
                       rerender: str) -> "FileState | None":
    """The FileState of a clay or driver video from its `render_state`; `rerender` is the command that renders it."""
    if state == "missing":
        return None
    item, approve_cmd = f"{sid}:{kind}", f"story-shorts approve {sid}:{kind}"
    approved = data.get("approved_hash")
    if state == "approved":
        return FileState(kind, item, "ok", approve_cmd, (), approved)
    if state == "review":
        return FileState(kind, item, "review", approve_cmd, tuple(review_reasons(root, inputs)), approved)
    if state == "stale":
        if data.get("sha256") and _sha256(video) != data["sha256"]:  # approving it is refused
            return FileState(kind, item, "rerender", rerender, (), approved)
        return FileState(kind, item, "changed", approve_cmd, (), approved)
    return FileState(kind, item, "unapproved", approve_cmd)


def _clay_file_state(root: Path, rel: str) -> "FileState | None":
    from story_shorts import clay  # clay imports this module

    sid = _render_shot(rel, "clay")
    if sid is None:
        return None
    p = clay.clay_paths(root, sid)
    data = clay._load(root, p) or {}
    return _render_file_state(root, "clay", sid, clay.clay_state(root, sid), data, p.mp4, clay._inputs_of(data),
                              f"story-shorts clay {sid}")


def _driver_file_state(root: Path, rel: str) -> "FileState | None":
    from story_shorts import driver_files  # it imports this module

    sid = _render_shot(rel, "driver")
    if sid is None:
        return None
    data = driver_files.load(root, sid) or {}
    return _render_file_state(root, "driver", sid, driver_files.driver_state(root, sid), data,
                              driver_files.driver_paths(root, sid).mp4, data.get("inputs"), f"story-shorts driver {sid}")


def _gate_file_state(name: str) -> Callable:
    """The resolver of gate `name`: judged per file, so a restored version can be traced to the approved one."""
    def resolve(root: Path, rel: str) -> "FileState | None":
        from story_shorts import gates  # it imports this module

        rel = rel.replace("\\", "/")
        record = gates.entry(root, name)
        digest = _sha256(Path(root) / rel)
        if record is None or rel not in record["files"] or digest is None:
            return None
        command = f"story-shorts approve {name}"
        if not record.get("approved_hash"):
            return FileState(name, name, "unapproved", command)
        approved = record["files"][rel]
        return FileState(name, name, "ok" if digest == approved else "changed", command, (), approved)

    return resolve


@dataclass(frozen=True)
class Approvable:
    """One kind of approvable item: `resolve` says what its approval now says about a file, `owns` says whether an
    id given to `story-shorts approve` is one of this kind, `approve` marks it approved."""
    kind: str
    resolve: Callable
    owns: Callable
    approve: Callable


def _approve_clay_item(root: Path, item_id: str, override: str | None) -> str:
    from story_shorts.clay import approve_clay  # clay imports this module

    return approve_clay(root, item_id[: -len(":clay")], override)


def _approve_driver_item(root: Path, item_id: str, override: str | None, face_free: bool = False) -> str:
    from story_shorts.driver_files import approve_driver  # it imports this module

    return approve_driver(root, item_id[: -len(":driver")], override, face_free)


def _no_override(override: str | None) -> None:
    if override is not None:
        raise ProjectError("--override applies only to <shot>:clay, <shot>:driver and a real person's reference image")


def _approve_frame_item(root: Path, item_id: str, override: str | None) -> str:
    from story_shorts import face_hooks  # lazy: it imports this module

    _no_override(override)
    said = _approve_frame(root, item_id)
    face_hooks.approval_warnings(root, item_id)
    return said


def _approve_pilot(root: Path, item_id: str, override: str | None, shots: list | None = None) -> str:
    from story_shorts import gates  # it imports this module

    _no_override(override)
    if shots is not None:
        gates.register(root, "pilot", gates.pilot_files(root, shots))
    return gates.approve_gate(root, "pilot")


def _approve_animatic(root: Path, item_id: str, override: str | None) -> str:
    from story_shorts import animatic, gates  # they import this module

    _no_override(override)
    animatic.check_current(root)
    return gates.approve_gate(root, "animatic")


def _is_reference_id(item_id: str) -> bool:
    """A path through the references folder, however it is typed (absolute, "./", backslashes): no frame id is one."""
    return folders.REFERENCES in item_id.replace("\\", "/").split("/")[:-1]


def _reference_file_state(root: Path, rel: str) -> "FileState | None":
    from story_shorts import face_refs  # it imports this module

    return face_refs.file_state(root, rel)


def _approve_reference_item(root: Path, item_id: str, override: str | None) -> str:
    from story_shorts import face_refs  # it imports this module

    return face_refs.approve(root, item_id, override)


# Every kind of approvable item, once: `approve` takes the first kind that owns the id (the frame kind owns the
# rest), and `file_state` asks each kind's resolver. A new kind joins this tuple and so is both approved and
# described by `restore`; a test fails when a kind's states have no sentence in `describe` or it has no resolver.
APPROVABLE = (
    Approvable("clay", _clay_file_state, lambda i: i.endswith(":clay"), _approve_clay_item),
    Approvable("driver", _driver_file_state, lambda i: i.endswith(":driver"), _approve_driver_item),
    Approvable("pilot", _gate_file_state("pilot"), lambda i: i == "pilot", _approve_pilot),
    Approvable("animatic", _gate_file_state("animatic"), lambda i: i == "animatic", _approve_animatic),
    Approvable("reference", _reference_file_state, _is_reference_id, _approve_reference_item),
    Approvable("frame", _frame_file_state, lambda i: True, _approve_frame_item),
)


def file_state(root: Path, rel: str) -> "FileState | None":
    """What the approval of the file at `rel` (inside the film) now says, or None when the file is not an approvable
    item or its records cannot be read. Never approves anything."""
    for kind in APPROVABLE:
        try:
            found = kind.resolve(Path(root), rel)
        except (ProjectError, OSError, KeyError, TypeError, ValueError):
            found = None
        if found:
            return found
    return None


def describe(fs: FileState) -> str:
    """One sentence on what the approval of a file now says and what the user does next. It only says: approving
    stays the user's decision."""
    if fs.state == "ok":
        return f"{fs.id} is approved again: this is the version that was approved"
    if fs.state == "review":
        return (f"{fs.id} is the approved version, but its inputs changed since the approval: " + "; ".join(fs.reasons)
                + f". Have the reviewer check it, then, after the user's yes, run {fs.command}")
    if fs.state == "rerender":
        return (f"{fs.id} is not the approved version, and its record no longer describes this file, so it cannot be "
                f"approved as it is: run {fs.command} again")
    if fs.state == "changed":
        return (f"{fs.id} is not the approved version, so it reads as changed. Look at it and, after the user's yes, "
                f"run {fs.command}")
    return f"{fs.id} has no approval yet. Look at it and, after the user's yes, run {fs.command}"


def approve(root: Path, item_id: str, override: str | None = None, *, face_free: bool = False,
            shots: list | None = None) -> str:
    """Mark a frame (frames.json) approved, with the sha256 of its image; `<shot>:clay` and `<shot>:driver` approve the
    shot's clay or driver render, `pilot` and `animatic` the gate, a path a real person's reference image.
    `override` is the user's reason for accepting must-fix checks (clay and driver) or a reference under the
    likeness line; `face_free` the user's word that a driver shows no real face or private
    text; `shots` the shot ids whose takes the pilot covers."""
    root = Path(root)
    if override is not None:
        override = override.strip()
        if not override:
            raise ProjectError("--override needs a reason: the user's words for accepting the must-fix flags")
    kind = next(k for k in APPROVABLE if k.owns(item_id))
    extra = {}
    if face_free:
        if kind.kind != "driver":
            raise ProjectError("--face-free applies only to <shot>:driver")
        extra["face_free"] = True
    if shots is not None:
        if kind.kind != "pilot":
            raise ProjectError("--shots applies only to approve pilot")
        extra["shots"] = shots
    return kind.approve(root, item_id, override, **extra)


def _approve_frame(root: Path, item_id: str) -> str:
    if _read_json(root / FRAMES) is None:
        raise ProjectError(f"unknown id {item_id!r}; known ids: none")
    out = []

    def mark(data):  # applied to the file as it is on disk just now
        jobs = (data or {}).get("jobs", [])
        job = next((j for j in jobs if j.get("id") == item_id), None)
        if job is None:
            raise ProjectError(f"unknown id {item_id!r}; known ids: {', '.join(j.get('id') for j in jobs) or 'none'}")
        digest = _sha256(root / job["out"])
        if digest is None:
            raise ProjectError(f"{item_id} has no image yet ({job['out']}); make it before approving")
        job.update(status="approved", approved_hash=digest, inputs=frame_inputs(root, job))
        out.append(job["out"])

    try:
        records.update_json(root / FRAMES, mark, default={}, kind=dict)
    except OSError as e:
        raise ProjectError(f"could not write {FRAMES} ({e})") from None
    return f"approved {item_id}: {out[0]}"
