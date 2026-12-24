"""One record on disk for each paid job's output, so no job is ever paid for twice.

`.story-shorts/claims/<shot>_<res>.json` is `{label, out, state, job_id, ts, pid, estimate_usd}`. It is made before
anything is uploaded, and only one run can make it. Its state says how far the money got:

    claimed    nothing has been sent; a claim left by a run that died here is free to take
    sent       the request went out and no job id came back yet: a job may exist
    submitted  the job id is known and its video is not in the film yet: `--recover` fetches it
    done       the job is over; the next run of the shot takes the record again

The claim is released (deleted) when nothing was sent, or OpenRouter refused the request with a clear 4xx. Anything
else keeps it, and no new job is sent while it is there. It is a file and not a lock: a lock drops when its process
dies, and a submitted job does not."""
import json
import os
import time
from pathlib import Path

from story_shorts import progress, records
from story_shorts.project import ProjectError

DIR = Path(".story-shorts") / "claims"
ACTIVITY = "https://openrouter.ai/activity"


def path(root, label: str) -> Path:
    return Path(root) / DIR / f"{label}.json"


def read(root, label: str) -> "dict | None":
    """The record of `label`; None when there is none. One that cannot be read is a ProjectError: it may stand for a
    paid job, so it is never passed over."""
    p = path(root, label)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "state" not in data:
            raise ValueError("not a claim record")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise ProjectError(f"{DIR.as_posix()}/{p.name} cannot be read ({e}); nothing was sent. Check {ACTIVITY} for a "
                           "job of this shot, then delete the file") from None
    return data


def running(record: dict) -> bool:
    """Whether another process that made or uses the record is still running."""
    pid = record.get("pid")
    return pid != os.getpid() and progress._alive(pid)


def refusal(label: str, record: dict) -> str:
    """Why no new job is sent for `label` while `record` stands, and what to do."""
    sid, res = label.rsplit("_", 1)
    where = f"{DIR.as_posix()}/{label}.json"
    live = f" A story-shorts command (process {record.get('pid')}) is still on it: wait for it." if running(record) else ""
    if record["state"] == "submitted":
        return (f"{sid} at {res}: job {record.get('job_id')} was already submitted and its video is not in the film yet. "
                f"Nothing was sent.{live} Fetch it, with no new spend: story-shorts shot {sid} --recover --res {res} "
                f"(if that job cannot be fetched any more, delete {where})")
    if record["state"] == "sent":
        return (f"{sid} at {res}: a request was sent and no job id is recorded, so a job may exist and be billed. "
                f"Nothing was sent now.{live} Check {ACTIVITY}: if the job is there, story-shorts shot {sid} --recover "
                f"<job id> --res {res}; only if it is not, delete {where} and run the shot again")
    return f"{sid} at {res}: another run is preparing this take (process {record.get('pid')}). Nothing was sent."


class Claim:
    """A claim this run holds (or recovers). `sent` and `submitted` are what the backend calls as the job goes out."""

    def __init__(self, root, label: str, record: dict):
        self.path = path(root, label)
        self.record = record

    @property
    def state(self) -> str:
        return self.record["state"]

    def _save(self, **changes) -> None:
        self.record.update(changes, ts=time.time(), pid=os.getpid())
        records.write_json(self.path, self.record)

    def sent(self) -> None:
        self._save(state="sent")  # raises when it cannot be written, so nothing is sent unrecorded

    def submitted(self, job_id: str) -> None:
        try:
            self._save(state="submitted", job_id=job_id)
        except OSError as e:  # the job exists: go on to fetch it, and say the id where the user can see it
            print(f"warning: could not write the job id {job_id} to {self.path.name} ({e}); keep this id")

    def done(self) -> None:
        self._save(state="done")

    def release(self) -> None:
        self.path.unlink(missing_ok=True)


def acquire(root, label: str, out: str, estimate_usd: float) -> Claim:
    """Claim `label` for a new paid job writing `out` (a path in the film). Raises a ProjectError, with what to do,
    while an earlier job of the label is unfinished."""
    p = path(root, label)
    record = {"label": label, "out": out, "state": "claimed", "job_id": None, "ts": time.time(), "pid": os.getpid(),
              "estimate_usd": estimate_usd}
    with records.locked(p):
        old = read(root, label)
        if old is not None:
            stale = old["state"] == "claimed" and not progress._alive(old.get("pid"))
            if old["state"] != "done" and not stale:
                raise ProjectError(refusal(label, old))
            p.unlink()
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise ProjectError(f"{label}: another run claimed this take just now. Nothing was sent.") from None
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(record, f, indent=2)
    return Claim(root, label, record)
