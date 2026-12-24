"""One record on disk for each paid job's output, so no job is ever paid for twice.

`.story-shorts/claims/<shot>_<res>.json` is `{label, out, state, job_id, ts, pid, estimate_usd}`. It is made before
anything is uploaded, and only one run can make it. Its state says how far the money got:

    claimed    nothing has been sent; a claim left by a run that died here is free to take
    sent       the request went out and no job id came back yet: a job may exist
    submitted  the job id is known and its video is not in the film yet: `--recover` fetches it
    done       the job is over; the next run of the shot takes the record again

The claim is released (deleted) when nothing was sent, or OpenRouter refused the request with a clear 4xx. Anything
else keeps it, and no new job is sent while it is there. The record is a file and not a lock: a lock drops when its
process dies, and a submitted job does not. A lock says the other thing, that a command is on the record right now
(`working`): only one sends or fetches a label's job at a time, so no job is fetched or counted twice."""
import contextlib
import json
import os
import re
import time
from pathlib import Path

from story_shorts import locks, records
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


@contextlib.contextmanager
def working(root, label: str):
    """Held by the one command that sends or fetches `label`'s job, from before the claim until its take is saved. A
    second command is refused at once. The system drops it when its process dies, so a record left in any state by a
    dead run is never taken for a live one."""
    sid, res = label.rsplit("_", 1)
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(locks.hold(Path(root) / locks.LOCK_DIR / f"claim-{label}.lock", timeout=0))
        except ProjectError:
            raise ProjectError(f"{sid} at {res}: another story-shorts command is sending or fetching this take. Nothing "
                               "was sent. Wait for it to end.") from None
        yield


def busy(root, label: str) -> bool:
    """Whether a command is on `label`'s record now (it holds `working`). The record's process number cannot say: the
    system gives the number of a dead run to another process."""
    try:
        with working(root, label):
            return False
    except ProjectError:
        return True


def refusal(label: str, record: dict) -> str:
    """Why no new job is sent for `label` while `record`, of a job that was sent, stands, and what to do."""
    sid, res = label.rsplit("_", 1)
    where = f"{DIR.as_posix()}/{label}.json"
    if record["state"] == "submitted":
        return (f"{sid} at {res}: job {record.get('job_id')} was already submitted and its video is not in the film yet. "
                f"Nothing was sent. Fetch it, with no new spend: story-shorts shot {sid} --recover --res {res} "
                f"(if that job cannot be fetched any more, delete {where})")
    return (f"{sid} at {res}: a request was sent and no job id is recorded, so a job may exist and be billed. "
            f"Nothing was sent now. Check {ACTIVITY}: if the job is there, story-shorts shot {sid} --recover <job id> "
            f"--res {res}; only if it is not, delete {where} and run the shot again")


def check(root, label: str) -> None:
    """Raise the refusal while an earlier job of `label` was sent and is not over."""
    old = read(root, label)
    if old is not None and old["state"] not in ("claimed", "done"):
        raise ProjectError(refusal(label, old))


def logged(entries: list, job_id) -> bool:
    """Whether the spend log `entries` already hold job `job_id`: a job is never counted twice."""
    if not job_id:
        return False
    mark = re.compile(rf"interaction {re.escape(job_id)}(?![\w-])")
    return any(e.get("job_id") == job_id or mark.search(str(e.get("detail", ""))) for e in entries)


def unlogged_usd(root, held: set, entries: list) -> float:
    """The estimates of the jobs that were sent, are not over and are in neither the spend log `entries` nor a running
    command's reservation (`held`: their items): they may be billed, so the budget cap still counts them."""
    usd = 0.0
    for p in sorted((Path(root) / DIR).glob("*.json")):
        try:
            record = read(root, p.stem)
        except ProjectError:
            continue  # its own shot refuses to run and says why; it must not stop every other paid call
        if (record and record["state"] in ("sent", "submitted") and Path(str(record.get("out"))).stem not in held
                and not logged(entries, record.get("job_id"))):
            usd += float(record.get("estimate_usd") or 0)
    return usd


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


def acquire(root, label: str, out: str, estimate_usd: float, **kept) -> Claim:
    """Claim `label` for a new paid job writing `out` (a path in the film); call it inside `working`. Raises a
    ProjectError, with what to do, while an earlier job of the label is unfinished. `kept` are further facts the record
    holds for a recovery."""
    p = path(root, label)
    record = {"label": label, "out": out, "state": "claimed", "job_id": None, "ts": time.time(), "pid": os.getpid(),
              "estimate_usd": estimate_usd, **kept}
    with records.locked(p):
        check(root, label)
        p.unlink(missing_ok=True)  # a finished job, or a run that died before it sent anything
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise ProjectError(f"{label}: another run claimed this take just now. Nothing was sent.") from None
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(record, f, indent=2)
    return Claim(root, label, record)
