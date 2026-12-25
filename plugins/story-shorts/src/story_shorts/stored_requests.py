"""The requests Google keeps: deleted once their video is safe, and `story-shorts delete-requests` for older ones.

Google's Interactions API keeps each request, its pictures and clips included, and gives no list of them, so the ids
come only from the film's own records. A request is what `shot --recover` fetches a video by, so it is deleted only
when that video is on disk, after the call's spend line is written. `.story-shorts/deleted_requests.jsonl` says which
ids are done with: "deleted" here, or "gone" (Google had none, so it expired, was deleted by hand or belongs to
another key). OpenRouter's job ids are never sent to Google."""
import dataclasses
import re
from pathlib import Path

from story_shorts import folders, model_table, records, shotfile, spend, video_models
from story_shorts.backends import video_backend_for
from story_shorts.backends.omni_api import SHAPE_EDIT, SHAPE_GENERATE
from story_shorts.paid_results import INTERACTION, ITEM, is_no_video
from story_shorts.project import ProjectError, find_root, load_config

LOG = Path(folders.STATE) / "deleted_requests.jsonl"
GOOGLE = "gemini-omni"  # the backend id whose requests can be deleted
ONLY_COPY = f"The video in {folders.GENERATIONS}/ is then the only copy: Google's cannot be fetched again."
_ROW_ID = re.compile(r"(?:, id |recovered from )([^\s,;|]+)")
_RECOVERED = re.compile(r"^recovered from ([^\s,;|]+)")
# what says a record's id is Google's, or another provider's: the model named, else the request shape of its backend
_OTHER_SHAPES = ("frame_images", "input_references", "video_url", "driver edit")
_GOOGLE_MARKS = ("gemini-omni", SHAPE_EDIT, SHAPE_GENERATE, "clay restyle")


def _done(root) -> dict:
    return {e["id"]: e.get("how") for e in records.read_jsonl(Path(root) / LOG) if "id" in e}


def was_deleted(root, interaction_id: str) -> bool:
    """True when story-shorts deleted this request itself."""
    return _done(root).get(interaction_id) == "deleted"


def refuse_deleted(root, label: str, interaction_id: str) -> None:
    """Why `--recover` of `interaction_id` cannot work, when its request was deleted."""
    if was_deleted(root, interaction_id):
        raise ProjectError(f"{label}: the request {interaction_id} was deleted from Google once its video was saved, so "
                           f"it cannot be fetched again. The video in {folders.GENERATIONS}/ is the only copy.")


def _delete(root, api, interaction_id: str) -> str:
    """Ask for the delete and remember a request that is now gone: "deleted", "gone" or why it failed."""
    how = api.delete_request(interaction_id)
    if how in ("deleted", "gone"):
        records.append_jsonl(Path(root) / LOG, {"id": interaction_id, "how": how})
    return how


def forget(root, cfg, video, interaction_id: "str | None" = None, problem: "str | None" = None) -> None:
    """Delete the request behind `video`'s last call (or `interaction_id`), whose video is on disk and paid for, unless
    the film keeps requests. `problem` "unreadable" keeps it: the file may be a broken download. Best effort and
    silent: the take is safe whatever happens here, and `delete-requests` can try again."""
    iid = interaction_id or getattr(video, "last_id", None)
    if cfg.keep_requests or problem == "unreadable" or not iid or not hasattr(video, "delete_request"):
        return
    try:
        _delete(root, video, iid)
    except (OSError, ProjectError):
        pass


# ---------------------------------------------------------------- the ids a film's records hold

@dataclasses.dataclass
class Request:
    """One id of the film's records: what made it, where its video would be, and whose it is."""
    items: list = dataclasses.field(default_factory=list)  # <shot or group>_<take or run>_<res>
    files: list = dataclasses.field(default_factory=list)  # paths that would hold its video
    google: bool = False
    other: bool = False
    broken: bool = False  # the check could not read its video, so the file may be a broken download
    lost_at: str = ""  # the item of a billed call that gave no video

    @property
    def on_disk(self) -> bool:
        return not self.broken and any(f.is_file() for f in self.files)


def _whose(text: str, req: Request) -> None:
    other = [n for n, r in model_table.VIDEO_MODELS.items() if r.backend != GOOGLE]
    ours = [n for n, r in model_table.VIDEO_MODELS.items() if r.backend == GOOGLE]
    if any(re.search(rf"{re.escape(m)}(?![\w-])", text) for m in other) or any(m in text for m in _OTHER_SHAPES):
        req.other = True
    elif any(m in text for m in ours + list(_GOOGLE_MARKS)):
        req.google = True


def _videos(root: Path, item: str) -> list:
    """Where the video of `item` is kept: a group's whole video, else the take and its untrimmed or refused original."""
    head, number, res = ITEM.match(item).group(1, 2, 3)
    gen = root / folders.GENERATIONS
    kept = shotfile.group_clip(root, head, number, res) if re.fullmatch(shotfile.GROUP_ID, head) else gen / f"{item}.mp4"
    return [kept, gen / shotfile.RAW / f"{item}.mp4"]


def _row(root: Path, found: dict, item: str, video_item: str, notes: str) -> None:
    recovered = _RECOVERED.match(notes)
    if recovered:
        iid = recovered.group(1)
    else:  # the id note follows the cost: words quoted from an edit's instruction come before it
        ids = _ROW_ID.findall(notes[max(notes.rfind("US$"), 0):])
        if not ids:
            return
        iid = ids[-1]
    req = found.setdefault(iid, Request())
    req.items.append(item)
    req.files += _videos(root, video_item)
    if re.match(r"(recovered from \S+, )?edit of ", notes):
        req.google = True  # an edit of a take runs on the restyle model
    _whose(notes, req)


def _collect(root: Path) -> dict:
    """{interaction id: Request} of every id the Takes rows, the group runs and the spend log hold."""
    found: dict = {}
    for path in sorted((root / folders.PROMPTS).glob("*.md")):
        name = path.stem
        if re.fullmatch(shotfile.SHOT_ID, name):
            for t in shotfile.takes(root, name):
                item = f"{name}_{t.take}_{t.res}"
                video = f"{t.group.group}_{shotfile.canon_run(t.group.run)}_{t.res}" if t.group else item
                _row(root, found, item, video, t.notes)
        elif re.fullmatch(shotfile.GROUP_ID, name):
            for r in shotfile.group_runs(root, name):
                item = f"{name}_{shotfile.canon_run(r.run)}_{r.res}"
                _row(root, found, item, item, r.notes)
    for entry in spend.entries(root):
        item, detail = str(entry.get("item")), str(entry.get("detail", ""))
        ids = INTERACTION.findall(detail) or re.findall(r", id ([^\s,;]+)", detail)
        job = entry.get("job_id")
        for iid in {*ids, *([str(job)] if job else [])}:
            req = found.setdefault(iid, Request())
            if is_no_video(entry):
                req.lost_at = item
            elif ITEM.match(item):
                req.files += _videos(root, item)
            req.items.append(item)
            req.broken |= "unreadable" in (entry.get("off") or [])
            model = model_table.VIDEO_MODELS.get(str(entry.get("model")))
            if job or (model and model.backend != GOOGLE):
                req.other = True
            elif model or entry.get("command") == "edit":
                req.google = True
            _whose(detail, req)
    return found


def _why_left(iid: str, req: Request) -> str:
    where = ", ".join(dict.fromkeys(req.items))
    if not req.google:
        return f"{where}: no record says it is a Google request"
    m = ITEM.match(req.lost_at)
    if m:
        return (f"{where}: billed and never fetched, so this request is the only way to get the video; recover it "
                f"first (story-shorts shot {m.group(1)} --recover {iid} --res {m.group(3)})")
    return f"{where}: {'billed, no video' if req.lost_at else 'its video is not on disk'}"


def _api(root: Path, cfg):
    """The backend that can delete, on the film's Gemini key."""
    return video_backend_for(video_models.restyle_cfg(dataclasses.replace(cfg, backend="api")), root)


def run_delete(root, *, dry_run: bool = False) -> int:
    """Delete the stored requests of the film whose video is on disk; 1 when a delete failed. Free."""
    root = Path(root)
    cfg = load_config(root)
    found, done = _collect(root), _done(root)
    others = [i for i, r in found.items() if r.other]
    ours = {i: r for i, r in found.items() if not r.other and i not in done}
    ready = {i: r for i, r in ours.items() if r.google and r.on_disk}
    earlier = sum(i in done for i, r in found.items() if not r.other)
    if not found:
        print("no stored request is recorded in this film")
        return 0
    failed = 0
    api = _api(root, cfg) if ready and not dry_run else None
    for iid, req in ready.items():
        where = ", ".join(dict.fromkeys(req.items))
        if dry_run:
            print(f"would delete  {iid}  ({where})")
            continue
        how = _delete(root, api, iid)
        failed += how not in ("deleted", "gone")
        print(f"deleted  {iid}  ({where})" if how == "deleted" else
              f"already gone  {iid}  ({where}): Google has no such request for this key" if how == "gone" else
              f"not deleted  {iid}  ({where}): {how}; run the command again")
    for iid, req in ours.items():
        if iid not in ready:
            print(f"left  {iid}  {_why_left(iid, req)}")
    if others:
        print(f"left  {len(others)} OpenRouter job id(s): story-shorts cannot delete what OpenRouter keeps")
    if earlier:
        print(f"{earlier} deleted earlier or already gone")
    if ready:
        print(ONLY_COPY)
    if dry_run:
        print("dry run: nothing sent")
    return 1 if failed else 0


def register(sub) -> None:
    p = sub.add_parser("delete-requests",
                       help="Delete the requests Google still keeps for this film's takes, pictures and clips included "
                            "(free). Only those whose video is on disk, which is then the only copy.")
    p.add_argument("--dry-run", action="store_true", help="list what would be deleted and left, and send nothing")


def run(args) -> int:
    return run_delete(find_root(), dry_run=args.dry_run)
