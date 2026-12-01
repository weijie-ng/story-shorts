"""Approvals: record that the user said yes to a frame, with the sha256 of its image.

`approve` marks a frame in 03_frames/frames.json approved. A frame counts as approved only while its
image is still the one that was approved (`is_approved`). `<shot>:clay` approves a shot's clay instead
(clay.approve_clay records the sha256 of its mp4).
"""
import hashlib
import json
import os
import time
from pathlib import Path

from story_shorts.project import ProjectError

FRAMES = "03_frames/frames.json"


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
    """Atomic write: UTF-8, LF, indent 2, non-ASCII kept as is."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    for attempt in range(1, 6):  # Windows can briefly lock a file (editor, antivirus)
        try:
            os.replace(tmp, path)
            return
        except OSError as e:
            if attempt == 5:
                raise ProjectError(f"could not write {path.name} ({e}); the new version is in {tmp.name}") from None
            time.sleep(attempt)


def is_approved(job: dict, root: Path) -> bool:
    """Approved, and its image is still the one that was approved."""
    return (job.get("status") == "approved" and bool(job.get("approved_hash"))
            and _sha256(Path(root) / job["out"]) == job["approved_hash"])


def _frame_state(job: dict, root: Path) -> str | None:
    """"ok", "unapproved" or "changed" for a frame job whose image exists; None when there is no image yet."""
    if _sha256(Path(root) / job["out"]) is None:
        return None
    if is_approved(job, root):
        return "ok"
    return "changed" if job.get("status") == "approved" and job.get("approved_hash") else "unapproved"


def _frame_jobs(root: Path) -> list[dict]:
    data = _read_json(Path(root) / FRAMES)
    return [j for j in (data or {}).get("jobs", []) if isinstance(j, dict) and "id" in j and "out" in j]


def frame_problems(root: Path, paths) -> list[tuple]:
    """What is wrong with the frame images a shot would send, as (job id, path, problem) in the order of `paths`.
    Only an image that is the `out` of a job in 03_frames/frames.json is judged, as "not approved" or "changed
    after it was approved" (is_approved): nothing records where any other image came from."""
    root = Path(root)
    by_out = {(root / j["out"]).resolve(): j for j in _frame_jobs(root)}
    found = []
    for p in paths:
        job = by_out.get(Path(p).resolve())
        state = _frame_state(job, root) if job else None
        if state in ("unapproved", "changed"):
            found.append((job["id"], job["out"].replace("\\", "/"),
                          "not approved" if state == "unapproved" else "changed after it was approved"))
    return found


def frame_states(root: Path) -> tuple:
    """(unapproved, changed) frame job ids, for `status`: frames that have an image but no approval, and frames
    whose image changed after their approval."""
    states = [(j["id"], _frame_state(j, root)) for j in _frame_jobs(root)]
    return [i for i, s in states if s == "unapproved"], [i for i, s in states if s == "changed"]


def approve(root: Path, item_id: str) -> str:
    """Mark a frame (frames.json) approved, with the sha256 of its image; `<shot>:clay` approves the shot's clay."""
    root = Path(root)
    if item_id.endswith(":clay"):
        from story_shorts.clay import approve_clay  # clay imports this module

        return approve_clay(root, item_id[: -len(":clay")])
    data = _read_json(root / FRAMES)
    jobs = (data or {}).get("jobs", [])
    job = next((j for j in jobs if j.get("id") == item_id), None)
    if job is None:
        raise ProjectError(f"unknown id {item_id!r}; known ids: {', '.join(j.get('id') for j in jobs) or 'none'}")
    digest = _sha256(root / job["out"])
    if digest is None:
        raise ProjectError(f"{item_id} has no image yet ({job['out']}); make it before approving")
    job.update(status="approved", approved_hash=digest)
    _write_json(root / FRAMES, data)
    return f"approved {item_id}: {job['out']}"
