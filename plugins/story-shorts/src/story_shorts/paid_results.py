"""One read-only list of every paid video a film holds, for `story-shorts status`.

The spend log is the one ledger of what was paid for. Videos are kept in several places by different code: takes
and recovered takes in 06_generations/, a restyle before its trim and a refused (wrong-shape or unreadable) video in
06_generations/_raw/, a group's whole video in 06_generations/_groups/, and a call that was billed but gave no video
only as a spend line. `ledger` reads the log, the video files and the Takes and Runs tables and gives each one a
state, so "what did I pay for, and where is it" has one answer. It is free, and never raises: it is advice.

A new kept-video folder or state joins by one row: a folder under 06_generations is read through `FOLDER_STATE`, and
every state is a row of `STATES`, which says how it is counted and, for a state that needs the user, the line that
says what to do. A video in a folder with no row is still listed (state "other folder")."""
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from story_shorts import folders, shotfile, spend
from story_shorts.shotfile import GROUP_ID, GROUPS_DIR, SHOT_ID

RAW = "_raw"  # shot.RAW and shot.keep_wrong_shape: a test pins that they agree (this module cannot import shot)
OLD = "_old"  # versions.py: the folder a replaced paid result moves to

# A paid video's spend item and its file name: <shot or group>_<T or R number>_<resolution>.
ITEM = re.compile(rf"^({SHOT_ID}|{GROUP_ID})_([TR]\d+)_(\S+)$")
ITEM_COMMANDS = ("shot", "edit", "take")  # the commands whose spend lines are videos (others: checks, narration, doctor)
ADDED = "added from "  # how the notes of a row made by `take add` start
PATCHED = "patch of "  # ... and of one made by `patch`
RECOVERED = re.compile(r"recovered from (\S+?)(?=[,\s|]|$)")
INTERACTION = re.compile(r"interaction (?!id\b)([^\s,;]+)")  # "no interaction id" holds none
_NO_VIDEO = re.compile(r"; (?:interaction |no interaction id)")  # shot.record_billed_failure's detail, for a line written before it marked itself
_STAMP = re.compile(r"^(.*)-\d{8}-\d{6}(?:-\d+)?(\.[^.]*)?$")  # versions.stamped


@dataclass
class PaidVideo:
    item: str  # <shot or group>_<take or run>_<res>, as the spend log writes it
    state: str  # a key of STATES
    usd: float
    path: "str | None"  # relative to the film, "/" separated; None for a billed call with no video
    note: str = ""  # the interaction id of a billed call, or what is known about a missing file
    recoverable: bool = True  # a billed call the backend said no command can recover is False
    driver: bool = False  # a driver take, which no flag reruns


@dataclass
class Ledger:
    videos: list
    old: dict  # folder holding an _old/ -> (earlier versions kept, files they are versions of)
    usd: float  # everything the spend log paid for videos


def is_no_video(entry: dict) -> bool:
    """True for the spend line of a call that was billed and gave no video."""
    detail = entry.get("detail")
    return bool(entry.get("no_video") or (isinstance(detail, str) and _NO_VIDEO.search(detail)))


def over_jobs(entries: list) -> set:
    """The interaction ids the spend log `entries` say have nothing left to recover. A later line says so of a job an
    earlier one still calls recoverable (driver_take, when the job it fetches turns out to have failed)."""
    return {m.group(1) for e in entries
            if e.get("recoverable") is False and (m := INTERACTION.search(str(e.get("detail", ""))))}


def settled(entries: list) -> list:
    """The spend lines with each later correction of a job's cost ("corrects": its interaction id, written by a recovery
    that learned what the provider charged) added into the job's own line, so that one call reads as one line at what
    it cost."""
    fixes: dict = {}
    for e in entries:
        if e.get("corrects"):
            fixes[e["corrects"]] = fixes.get(e["corrects"], 0.0) + e["usd"]
    out = []
    for e in entries:
        if fixes and e.get("command") in ITEM_COMMANDS:
            found = INTERACTION.search(str(e.get("detail", "")))
            job = e.get("job_id") or (found.group(1) if found else None)
            if job in fixes:
                e = {**e, "usd": e["usd"] + fixes.pop(job)}
        out.append(e)
    return out


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _res_of(item: str) -> str:
    return item.rsplit("_", 1)[-1]


def _recover_command(v: PaidVideo) -> str:
    return f"story-shorts shot {v.item.split('_')[0]} --recover {v.note} --res {_res_of(v.item)}"


def _usd(v: PaidVideo) -> str:
    return f" (US${v.usd:.3f})" if v.usd else ""


def _refused(v):
    after = ("Look at it; a driver take is never sent again on its own." if v.driver else
             "Look at it, and see story-shorts shot --help for a rerun.")
    return (f"{v.path}{_usd(v)}: a video the check refused (wrong shape, or unreadable), kept as paid for; no take "
            f"was logged for it. Do not delete it. {after}")


def _billed(v):
    if not v.note:
        return f"{v.item}{_usd(v)}: billed, no video, and no interaction id was recorded, so it cannot be recovered."
    if not v.recoverable:
        return f"{v.item}{_usd(v)}: billed, no video, and the backend said it cannot be recovered (interaction {v.note})."
    return f"{v.item}{_usd(v)}: billed, no video. Recover it, with no new spend: {_recover_command(v)}"


def _unsplit(v):
    gid, run = v.item.split("_")[:2]
    return (f"{v.path}{_usd(v)}: a group video kept as paid for and not split into takes. Split it, with no new "
            f"spend: story-shorts shot {gid} --recover {run} --res {_res_of(v.item)}")


def _no_row(v):
    return (f"{v.path}{_usd(v)}: a video with a spend line and no Takes row, so no cut or check uses it. If it is "
            "wanted, its shot file needs the row.")


def _unlogged(v):
    return f"{v.path}: a video with no spend line and no Takes row. It was not made by a story-shorts call."


def _missing(v):
    return f"{v.item}{_usd(v)}: paid for, and the video is not in {folders.GENERATIONS}. If it was deleted, it is gone."


def _other(v):
    return f"{v.path}{_usd(v)}: a video in a folder this story-shorts does not know; nothing reads it."


@dataclass(frozen=True)
class State:
    one: str  # how the summary line counts it
    many: str
    line: "Callable | None"  # the line that says what to do; None for a state that needs nothing


STATES: dict = {
    "take": State("take", "takes", None),
    "recovered": State("recovered take", "recovered takes", None),
    "untrimmed": State("untrimmed restyle", f"untrimmed restyles in {folders.GENERATIONS}/{RAW}", None),
    "group run": State("group run", f"group runs in {folders.GENERATIONS}/{GROUPS_DIR}", None),
    "unsplit group run": State("group run not split into takes", "group runs not split into takes", _unsplit),
    "refused": State("refused video", "refused videos", _refused),
    "billed, no video": State("billed call with no video", "billed calls with no video", _billed),
    "no row": State("video with no Takes row", "videos with no Takes row", _no_row),
    "missing": State("paid video that is missing", "paid videos that are missing", _missing),
    "unlogged": State("video with no spend line", "videos with no spend line", _unlogged),
    "other folder": State("video in an unknown folder", "videos in unknown folders", _other),
}

# What a video file in a folder of 06_generations is, before the tables are read ("" is the folder itself).
FOLDER_STATE = {"": "take", RAW: "untrimmed", GROUPS_DIR: "group run"}


def _rel(root: Path, p: Path) -> str:
    return p.relative_to(root).as_posix()


def _float(x) -> float:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else 0.0


def _prompt_text(root: Path) -> str:
    out = []
    for p in sorted((root / folders.PROMPTS).glob("*.md")):
        try:
            out.append(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
    return "\n".join(out)


def _tables(root: Path, stem: str):
    """(Takes rows of a shot, or Runs rows of a group) as {id: row}; empty when the file is missing or unreadable."""
    m = ITEM.match(stem)
    try:
        if m and re.fullmatch(GROUP_ID, m.group(1)):
            return {shotfile.canon_run(r.run): r for r in shotfile.group_runs(root, m.group(1))}
        if m:
            return {t.take: t for t in shotfile.takes(root, m.group(1))}
    except (OSError, UnicodeDecodeError, ValueError):
        pass
    return {}


def _classify(root: Path, path: Path, folder: str, row, has_spend: bool) -> str:
    base = FOLDER_STATE.get(folder)
    if base is None:
        return "other folder"
    if base == "take":
        if row is not None:
            return "recovered" if RECOVERED.search(row.notes) else "take"
        return "no row" if has_spend else "unlogged"
    if base == "untrimmed":
        return "untrimmed" if row is not None else "refused"
    pieces = getattr(row, "pieces", None)
    return "group run" if pieces else "unsplit group run"


def ledger(root) -> Ledger:
    root = Path(root)
    spent: dict = {}  # item -> usd, for the calls that gave a video
    billed: list = []
    drivers: set = set()  # items a driver take paid for (an edit of one of its takes is not one)
    log = settled(spend.entries(root))
    over = over_jobs(log)
    for e in log:
        item, detail = e.get("item"), e.get("detail")
        if e.get("command") not in ITEM_COMMANDS or not isinstance(item, str) or not ITEM.match(item):
            continue
        usd = _float(e.get("usd"))
        if usd <= 0:
            continue
        if e.get("route") == "driver":
            drivers.add(item)
        if is_no_video(e):
            m = INTERACTION.search(detail) if isinstance(detail, str) else None
            iid = m.group(1) if m else ""
            billed.append((item, usd, iid, e.get("recoverable") is not False and iid not in over))
        else:
            spent[item] = spent.get(item, 0.0) + usd
    text = _prompt_text(root)
    recovered_ids = set(RECOVERED.findall(text))
    gen = root / folders.GENERATIONS
    videos: list = []
    seen: set = set()
    tables: dict = {}
    if gen.is_dir():
        for path in sorted(gen.rglob("*.mp4")):
            try:
                folder = path.parent.relative_to(gen).as_posix()
                folder = "" if folder == "." else folder
                stem = path.stem
                m = ITEM.match(stem)
                if not m:
                    continue  # not a take or a run: a clip of another kind
                if m.group(1) not in tables:
                    tables[m.group(1)] = _tables(root, stem)
                row = tables[m.group(1)].get(m.group(2))
                if stem not in spent and str(getattr(row, "notes", "")).startswith((ADDED, PATCHED)):
                    continue  # `take add --cost 0` or `patch`: a free local fix, not a paid video
                first = stem not in seen
                seen.add(stem)
                state = _classify(root, path, folder, row, stem in spent)
                videos.append(PaidVideo(stem, state, spent.get(stem, 0.0) if first else 0.0, _rel(root, path),
                                        driver=stem in drivers))
            except (OSError, ValueError):
                continue
    for item, usd in spent.items():
        if item not in seen:
            videos.append(PaidVideo(item, "missing", usd, None))
    for item, usd, iid, recoverable in billed:
        if iid not in recovered_ids or not iid:
            videos.append(PaidVideo(item, "billed, no video", usd, None, iid, recoverable))
    return Ledger(videos, _old_folders(root), sum(spent.values()) + sum(b[1] for b in billed))


def _old_folders(root: Path) -> dict:
    out: dict = {}
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            if Path(dirpath).name != OLD:
                continue
            originals = set()
            for name in filenames:
                m = _STAMP.match(name)
                originals.add((m.group(1) + (m.group(2) or "")) if m else name)
            parent = _rel(root, Path(dirpath).parent) if Path(dirpath).parent != root else "."
            out[parent] = (len(filenames), len(originals))
    except OSError:
        pass
    return out


def format_ledger(led: Ledger) -> list:
    """The lines `status` prints: one summary line, one line per paid video that needs the user, and one line for
    the earlier versions kept in _old/ folders. Nothing for a film that paid for no video and replaced nothing."""
    lines: list = []
    if led.videos:
        counts = [(s, sum(v.state == k for v in led.videos)) for k, s in STATES.items()]
        parts = [_plural(n, s.one, s.many) for s, n in counts if n]
        lines.append(f"Paid videos: {', '.join(parts)}; US${led.usd:.2f} in all")
        for v in led.videos:
            line = STATES[v.state].line
            if line:
                lines.append(f"  {line(v)}")
    if led.old:
        kept = ", ".join(f"{folder} {n}" + ("" if n == files else f" (of {_plural(files, 'file', 'files')})")
                         for folder, (n, files) in sorted(led.old.items()))
        lines.append(f"Earlier versions kept in _old/: {kept} (story-shorts restore <file> puts one back)")
    return lines


def lines(root) -> list:
    """`format_ledger(ledger(root))`, or nothing on any trouble: advice only, it must never fail `status`."""
    try:
        return format_ledger(ledger(root))
    except Exception:
        return []
