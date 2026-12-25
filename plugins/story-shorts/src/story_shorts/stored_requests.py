"""The requests Google keeps: deleted once their video is safe, and `story-shorts delete-requests` for older ones.

Google's Interactions API keeps each request, its pictures and clips included, and gives no list of them, so the ids
come only from the film's own records. A request is what `shot --recover` fetches a video by, so it is deleted only
when that video is on disk and reads from start to end, after the call's spend line is written. Google answers a DELETE with 200 whether or not it
had the request, so for an older one a GET asks first (404: deleted, expired or another key's).
`.story-shorts/deleted_requests.jsonl` holds only the ids of requests that were there and are now deleted. OpenRouter's
job ids are never sent to Google."""
import dataclasses
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from story_shorts import folders, media, model_table, records, shotfile, spend, video_models
from story_shorts.backends import video_backend_for
from story_shorts.backends.omni_api import SHAPE_EDIT, SHAPE_GENERATE
from story_shorts.paid_results import INTERACTION, ITEM, ITEM_COMMANDS, is_no_video
from story_shorts.project import ProjectError, find_root, load_config

LOG = Path(folders.STATE) / "deleted_requests.jsonl"
GOOGLE = "gemini-omni"  # the backend id whose requests can be deleted
PROBES = 8  # videos looked at at once
ONLY_COPY = f"The video in {folders.GENERATIONS}/ is then the only copy: Google's cannot be fetched again."
_ROW_ID = re.compile(r"(?:, id |recovered from )([^\s,;|]+)")
_RECOVERED = re.compile(r"^recovered from ([^\s,;|]+)")
# what says a record's id is Google's, or another provider's: the model named, else the request shape of its backend
_OTHER_SHAPES = ("frame_images", "input_references", "video_url", "driver edit")
_GOOGLE_MARKS = ("gemini-omni", SHAPE_EDIT, SHAPE_GENERATE, "clay restyle")


def _done(root) -> set:
    return {e["id"] for e in records.read_jsonl(Path(root) / LOG) if "id" in e}


def was_deleted(root, interaction_id: str) -> bool:
    """True when story-shorts deleted this request, which was there to delete."""
    return interaction_id in _done(root)


def refuse_deleted(root, label: str, interaction_id: str) -> None:
    """Why `--recover` of `interaction_id` cannot work, when its request was deleted."""
    if was_deleted(root, interaction_id):
        raise ProjectError(f"{label}: the request {interaction_id} was deleted from Google once its video was saved, so "
                           f"it cannot be fetched again. The video in {folders.GENERATIONS}/ is the only copy.")


def _delete(root, api, interaction_id: str) -> str:
    """Delete a request that is there and remember it: "deleted" or why it failed."""
    from story_shorts import edit  # edit imports this module

    how = api.delete_request(interaction_id)
    if how == "deleted":
        edit.drop_record(root, interaction_id)  # nothing is left for --recover to use it on
        records.append_jsonl(Path(root) / LOG, {"id": interaction_id})
    return how


def spend_extra(video) -> dict:
    """What a spend line adds for `video`'s last call: its request's id, so the film still knows it when the delete fails,
    the video is refused or the take's row is removed. Its own key, which nothing counts or matches money by."""
    iid = getattr(video, "last_id", None)
    return {"request_id": iid} if iid else {}


def _fetch_again(path: Path, interaction_id: str) -> str:
    """The command that fetches the video at `path` again, when its name says which shot or group it is of."""
    m = ITEM.match(path.stem)
    if not (m and re.fullmatch(f"{shotfile.SHOT_ID}|{shotfile.GROUP_ID}", m.group(1))):
        return ""
    return f"story-shorts shot {m.group(1)} --recover {interaction_id} --res {m.group(3)}"


def forget(root, cfg, video, interaction_id: "str | None" = None) -> bool:
    """Delete the request behind `video`'s last call (or `interaction_id`), unless the film keeps requests, and only
    when the file the backend wrote (`video.last_file`) reads from start to end here and now: nothing else shows the
    video is safe. So call it after the spend line, while the file is still where the backend put it. A failed delete
    is silent (`delete-requests` can try again), and no GET comes first: the call was just made or fetched with this
    key, so the request is there.

    False when the video could not be shown whole, which is said: the request is then what it can be fetched again
    by, and the caller keeps what `--recover` needs."""
    iid = interaction_id or getattr(video, "last_id", None)
    if not iid or not hasattr(video, "delete_request"):
        return True
    path = getattr(video, "last_file", None)
    if path is None or not Path(path).is_file():
        return False
    path = Path(path)
    try:
        fault = media.video_fault(path)
    except ProjectError:
        print(f"note: {path.name} was not checked (ffmpeg is not on PATH), so Google's request {iid} is kept; with "
              "ffmpeg installed, story-shorts delete-requests deletes it")
        return False
    if fault:
        again = _fetch_again(path, iid)
        print(f"WARNING: {path.name} is incomplete or damaged ({fault}). Google's request {iid} is kept"
              + (f": fetch the video again, with no new spend: {again}" if again else ""))
        return False
    if not cfg.keep_requests:
        try:
            _delete(root, video, iid)
        except (OSError, ProjectError):
            pass
    return True


# ---------------------------------------------------------------- the ids a film's records hold

@dataclasses.dataclass
class Request:
    """One id of the film's records: what made it, where its video would be, and whose it is."""
    items: list = dataclasses.field(default_factory=list)  # <shot or group>_<take or run>_<res>
    files: list = dataclasses.field(default_factory=list)  # paths that would hold its video
    google: bool = False
    other: bool = False
    lost_at: str = ""  # the item of a billed call that gave no video

    def has_video(self) -> bool:
        """True when one of its videos reads from start to end: a file that is only there may not be the video."""
        return any(not media.video_fault(f) for f in self.files if f.is_file())


def _whose(text: str, req: Request) -> None:
    other = [n for n, r in model_table.VIDEO_MODELS.items() if r.backend != GOOGLE]
    ours = [n for n, r in model_table.VIDEO_MODELS.items() if r.backend == GOOGLE]
    if any(re.search(rf"{re.escape(m)}(?![\w-])", text) for m in other) or any(m in text for m in _OTHER_SHAPES):
        req.other = True
    elif any(m in text for m in ours + list(_GOOGLE_MARKS)):
        req.google = True


def _videos(root: Path, item: str) -> list:
    """Where the video of `item` is kept as it was downloaded: its untrimmed or refused original when there is one,
    else a group's whole video or the take. A take trimmed from a cut-short original reads fine and says nothing."""
    head, number, res = ITEM.match(item).group(1, 2, 3)
    gen = root / folders.GENERATIONS
    kept = shotfile.group_clip(root, head, number, res) if re.fullmatch(shotfile.GROUP_ID, head) else gen / f"{item}.mp4"
    raw = gen / shotfile.RAW / f"{item}.mp4"
    return [raw if raw.is_file() else kept]


def _row(root: Path, found: dict, rows: dict, item: str, video_item: str, notes: str) -> None:
    rows[item] = None  # the file of this item is this row's clip, which is no call's unless an id says so
    recovered = _RECOVERED.match(notes)
    if recovered:
        iid = recovered.group(1)
    else:  # the id note follows the cost: words quoted from an edit's instruction come before it
        ids = _ROW_ID.findall(notes[max(notes.rfind("US$"), 0):])
        if not ids:
            return
        iid = ids[-1]
    rows[item] = iid
    req = found.setdefault(iid, Request())
    req.items.append(item)
    req.files += _videos(root, video_item)
    if re.match(r"(recovered from \S+, )?edit of ", notes):
        req.google = True  # an edit of a take runs on the restyle model
    _whose(notes, req)


def _collect(root: Path) -> dict:
    """{interaction id: Request} of every id the Takes rows, the group runs and the spend log hold."""
    found: dict = {}
    rows: dict = {}  # item with a Takes or Runs row -> the id of the call its row names, if any
    for path in sorted((root / folders.PROMPTS).glob("*.md")):
        name = path.stem
        if re.fullmatch(shotfile.SHOT_ID, name):
            for t in shotfile.takes(root, name):
                item = f"{name}_{t.take}_{t.res}"
                video = f"{t.group.group}_{shotfile.canon_run(t.group.run)}_{t.res}" if t.group else item
                _row(root, found, rows, item, video, t.notes)
        elif re.fullmatch(shotfile.GROUP_ID, name):
            for r in shotfile.group_runs(root, name):
                item = f"{name}_{shotfile.canon_run(r.run)}_{r.res}"
                _row(root, found, rows, item, item, r.notes)
    log = spend.entries(root)
    # a take number can be used again once its row and file are gone: the file is the last call's of that item
    last = {str(e.get("item")): n for n, e in enumerate(log)
            if e.get("command") in ITEM_COMMANDS and not is_no_video(e)}
    for n, entry in enumerate(log):
        item, detail = str(entry.get("item")), str(entry.get("detail", ""))
        ids = INTERACTION.findall(detail) or re.findall(r", id ([^\s,;]+)", detail)
        job, asked = entry.get("job_id"), entry.get("request_id")
        for iid in {*ids, *(str(x) for x in (job, asked) if x)}:
            req = found.setdefault(iid, Request())
            if is_no_video(entry):
                req.lost_at = item
            elif ITEM.match(item) and last.get(item, n) == n and rows.get(item, iid) == iid:
                req.files += _videos(root, item)
            req.items.append(item)
            name = str(entry.get("model") or "")
            model = model_table.VIDEO_MODELS.get(name)
            if job or "/" in name:  # OpenRouter names its models vendor/name
                req.other = True
            elif model or entry.get("command") == "edit":
                req.google = True
            _whose(detail, req)
    return found


def _where(req: Request) -> str:
    return ", ".join(dict.fromkeys(req.items))


def _why_left(iid: str, req: Request) -> str:
    """Why a request stays whose video is not on disk."""
    m = ITEM.match(req.lost_at)
    if m:
        return (f"{_where(req)}: billed and never fetched, so this request is the only way to get the video; recover it "
                f"first (story-shorts shot {m.group(1)} --recover {iid} --res {m.group(3)})")
    if req.lost_at:
        return f"{_where(req)}: billed, no video"
    there = next((x for x in req.files if x.is_file()), None)
    if there is None:
        return f"{_where(req)}: no video of it on disk"
    again = _fetch_again(there, iid)
    return (f"{_where(req)}: the video of it on disk is incomplete or damaged"
            + (f"; fetch it again, with no new spend: {again}" if again else ""))


def _api(root: Path, cfg):
    """The backend that can delete, on the film's Gemini key."""
    return video_backend_for(video_models.restyle_cfg(dataclasses.replace(cfg, backend="api")), root)


def run_delete(root, *, dry_run: bool = False) -> int:
    """Delete the stored requests of the film whose video is on disk; 1 when one could not be asked for or deleted.
    Free."""
    root = Path(root)
    cfg = load_config(root)
    found, done = _collect(root), _done(root)
    if not found:
        print("no stored request is recorded in this film")
        return 0
    others = [i for i, r in found.items() if r.other]
    ours = {i: r for i, r in found.items() if not r.other and i not in done}
    if ours and not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise ProjectError("each video is checked with ffprobe before its request is deleted, and ffmpeg or ffprobe is "
                           "not on PATH: nothing was deleted. Install them and run the command again")
    with ThreadPoolExecutor(PROBES) as pool:
        have = dict(zip(ours, pool.map(Request.has_video, ours.values())))
    api = _api(root, cfg) if any(have.values()) and not dry_run else None
    failed = deletable = 0
    for iid, req in ours.items():
        if not have[iid]:
            print(f"left  {iid}  {_why_left(iid, req)}")
            continue
        where = _where(req)
        if dry_run:
            deletable += 1
            print(f"would delete  {iid}  ({where}), if Google still has it" if req.google else
                  f"would ask Google about  {iid}  ({where}): no record says whose it is, and a real run deletes it "
                  "if Google has it for this key")
            continue
        how = api.find_request(iid)
        if how == "gone":  # not remembered: with another key it may be there
            print(f"already gone, or another key's  {iid}  ({where})" if req.google else
                  f"left  {iid}  ({where}): no record says whose it is, and Google has none for this key")
            continue
        if how == "found":
            how = _delete(root, api, iid)
        if how == "deleted":
            deletable += 1
            print(f"deleted  {iid}  ({where})")
        else:
            failed += 1
            print(f"left  {iid}  ({where}): {how}; run the command again")
    if others:
        print(f"left  {len(others)} OpenRouter job id(s): story-shorts cannot delete what OpenRouter keeps")
    if earlier := sum(i in done for i, r in found.items() if not r.other):
        print(f"{earlier} deleted earlier")
    if deletable:
        print(ONLY_COPY)
    if dry_run:
        print("dry run: nothing sent")
    return 1 if failed else 0


def register(sub) -> None:
    p = sub.add_parser("delete-requests",
                       help="Delete the requests Google still keeps for this film's takes, pictures and clips included "
                            "(free). Only those whose video is on disk and whole, which is then the only copy.")
    p.add_argument("--dry-run", action="store_true", help="list what would be deleted and left, and send nothing")


def run(args) -> int:
    return run_delete(find_root(), dry_run=args.dry_run)
