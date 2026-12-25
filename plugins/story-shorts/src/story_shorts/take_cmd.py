"""`story-shorts take`: register a take made outside `shot`, say what became of each paid one, answer check-clip's high
flags and write down why a shot keeps failing. Free: nothing is sent to any model (see outcomes.py)."""
import contextlib
import hashlib
import math
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from story_shorts import (conformance, edit_compare, folders, media, outcomes, paid_results, records, shot_fields,
                          shotfile, spend)
from story_shorts.check_clip import planned_length
from story_shorts.known_flaws import take_report
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.shot import held_take, next_free_take
from story_shorts.shotfile import SHOT_ID


def _ids(sid: str, take: "str | None" = None) -> None:
    if not re.fullmatch(SHOT_ID, sid):
        raise ProjectError(f"{sid!r} is not a shot id like S04")
    if take is not None and not re.fullmatch(r"T\d+", take):
        raise ProjectError(f"{take!r} is not a take like T02")


def _write_take_file(src: Path, target: Path) -> str:
    """`src` as the take's mp4, with its picture untouched; a clip with no sound gets a silent track. Returns a word
    for the row when one was added."""
    sound = media.has_audio(src)
    if sound and src.suffix.lower() == ".mp4":
        shutil.copyfile(src, target)
        return ""
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src)]
    if not sound:
        cmd += ["-f", "lavfi", "-i", f"anullsrc=r={media.SR}:cl=stereo"]
    cmd += ["-map", "0:v:0", "-map", "0:a:0" if sound else "1:a", "-c:v", "copy", "-c:a", "aac",
            *([] if sound else ["-shortest"]), str(target)]
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
    if r.returncode != 0:
        target.unlink(missing_ok=True)
        raise ProjectError(f"could not put {src.name} into an mp4 (convert it to H.264 mp4 first): "
                           f"{r.stderr.decode('utf-8', errors='replace').strip()[-300:]}")
    return "" if sound else ", silent sound added"


def _plain_note(text: str) -> str:
    """Free text for a Takes row: nothing in it is read as a cut point, a recovered video or a group's piece."""
    return re.sub(r"\b(recovered|group)\b(?= )", r"\1:", shotfile.without_cut_points(text), flags=re.I)


def _refuse_logged(root: Path, sid: str, src: Path, digest: str) -> None:
    """Refuse to log the money for one video twice: the same file added again, or a clip of 06_generations/ whose
    own call is in the spend log."""
    ours = src.resolve().is_relative_to((root / folders.GENERATIONS).resolve())
    for e in spend.entries(root):
        item = str(e.get("item"))
        again = e.get("command") == "take" and item.startswith(f"{sid}_") and e.get("src_sha256") == digest
        if again or (ours and item == src.stem and not paid_results.is_no_video(e)):
            raise ProjectError(f"{src.name} is already in the spend log as {item} (US${e.get('usd')}); nothing was "
                               "added. To add it as a take with no new spend, give --cost 0")


@contextlib.contextmanager
def new_take(root, sid: str):
    """The id of a take made here with no call of `shot` (`take add`, `patch`), this run's until the block ends: keep it
    open until the video is on disk and the row written (shot.held_take). It is past the ids of calls that gave no
    video."""
    with contextlib.ExitStack() as run:
        with records.locked(shotfile.shot_path(root, sid)):  # two runs at once get two ids
            tid = run.enter_context(held_take(root, sid, _free_id(root, sid)))
        yield tid


def _take_clip(root: Path, sid: str, tid: str, row) -> Path:
    """The clip of take `tid`, whose Takes row is `row`; refused when there is no such row or the file is gone."""
    if row is None:
        raise ProjectError(f"{sid} has no take {tid} in {folders.PROMPTS}/{sid}.md")
    clip = root / folders.GENERATIONS / f"{sid}_{tid}_{row.res}.mp4"
    if not clip.is_file():
        raise ProjectError(f"the clip for {sid} {tid} is missing: expected {folders.GENERATIONS}/{clip.name}")
    return clip


def _free_id(root: Path, sid: str) -> str:
    """The next take id that no row, file or spend line holds: a call that gave no video leaves only its line."""
    used = {m.group(1) for e in spend.entries(root) if (m := re.match(rf"{sid}_(T\d+)_", str(e.get("item"))))}
    tid = next_free_take(root, sid)
    while tid in used:
        tid = f"T{int(tid[1:]) + 1:02d}"
    return tid


def add_take(root, sid: str, clip, *, note: str, cost: float, keep: bool = False, res: "str | None" = None,
             parent: "str | None" = None) -> str:
    """Register `clip`, made outside `shot` (a local fix, another tool, a paid call by hand), as the next take of
    `sid`: the checks `shot` makes on a result, the spend line when `cost` is over 0, and the Takes row. With
    `parent`, the take the clip was made from, check-clip compares the two as it does an edit (edit_compare). The
    source file is never changed. Returns the take id."""
    root = Path(root)
    _ids(sid)
    shot_fields.refuse_edit_only(root, sid)
    cfg = load_config(root)
    shot = shotfile.parse_shot(root, sid)
    src = Path(clip) if Path(clip).is_file() else root / clip
    if not src.is_file():
        raise ProjectError(f"no clip {clip}")
    if not (math.isfinite(cost) and cost >= 0):
        raise ProjectError("--cost is what the take cost in US$: 0 or more")
    if not note.strip():
        raise ProjectError("say how the take was made: --note \"...\"")
    if res is not None and not re.fullmatch(r"\d+p", res):
        raise ProjectError(f"--res is like 720p, not {res!r}")
    source = None
    if parent is not None:
        _ids(sid, parent)
        row = next((t for t in shotfile.takes(root, sid) if t.take == parent), None)
        source = _take_clip(root, sid, parent, row)
    media.require_ffmpeg()
    result = conformance.check_video(src, cfg.aspect, planned_length(root, shot, None)[0])
    if result.refused:
        raise ProjectError(f"{sid}: {src.name} is {result.refused}, not the film's {cfg.aspect}; nothing was added "
                           "and nothing was logged")
    res = res or f"{min(media.clip_size(src))}p"
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    gen = root / folders.GENERATIONS
    gen.mkdir(parents=True, exist_ok=True)
    draft = gen / f"_adding_{uuid.uuid4().hex[:8]}.mp4"  # no take's name, so no other run reads half of it
    try:
        sound = _write_take_file(src, draft)
        with new_take(root, sid) as tid:
            item = f"{sid}_{tid}_{res}"
            target = gen / f"{item}.mp4"
            with spend.locked(root):  # two identical commands at once must not both find the cost unlogged
                if cost > 0:
                    _refuse_logged(root, sid, src, digest)
                os.replace(draft, target)
                if cost > 0:  # money first: the spend line is written before the take row
                    spend.record(root, "take", item, cost, result.detail(f"added take, {src.name}"),
                                 extra={"src_sha256": digest})
            shotfile.append_take(root, sid, tid, res,
                                 _plain_note(f"{paid_results.ADDED}{src.name}, US${cost:.3f}{sound}: {note}"))
    finally:
        draft.unlink(missing_ok=True)
    print(f"saved  {target.relative_to(root).as_posix()}  (US${cost:.3f}{sound})")
    for name in result.off:
        label = conformance.PROPS[name].label if name in conformance.PROPS else name
        print(f"note: {sid} {tid}: {label} is not as planned: asked {result.asked}, got {result.got}")
    if source is not None:
        edit_compare.record(root, sid, tid, target, source, parent, note.strip())
    if keep:
        keep_take(root, sid, tid)
    compared = f" (it compares it with {parent})" if source is not None else ""
    print(f"next: story-shorts check-clip {sid} --take {tid}{compared}")
    return tid


def keep_take(root, sid: str, tid: str) -> None:
    """Tick the take's row and untick the others. Refused while its check-clip report has a high flag nobody
    answered."""
    root = Path(root)
    _ids(sid, tid)
    shot_fields.refuse_edit_only(root, sid)
    with records.locked(shotfile.shot_path(root, sid)):  # one run at a time reads the ticks and records what changed
        _keep(root, sid, tid)


def _check_report_lost(root: Path, sid: str, tid: str, row) -> None:
    """A clone has the take's row and the answers, not the report (git leaves qc/clips/ out): with no report, "no
    unanswered flag" says nothing, so the row's count of high flags is held against the answers."""
    from story_shorts.check_clip import QC_PHRASE  # lazy: a heavy module

    said = QC_PHRASE.search(row.notes) if row else None
    if not said or outcomes.take_report(root, sid, tid) is not None:
        return
    if int(said[1]) > len(outcomes.answers(root, sid, tid)):
        raise ProjectError(f"{sid} {tid} cannot be marked kept: its row records {said[1]} high check-clip flag(s), and "
                           f"the report that lists them, qc/clips/{sid}_{tid}.json, is not here. Copy it from the "
                           f"machine that made it, or run `story-shorts check-clip {sid} --take {tid}` again (paid), "
                           "then answer each flag")


def _keep(root: Path, sid: str, tid: str) -> None:
    book = outcomes.Book(root)
    row = book.takes(sid).get(tid)
    _take_clip(root, sid, tid, row)
    open_flags = outcomes.unanswered(root, sid, tid)
    if open_flags:
        listed = "; ".join(outcomes.flag_line(n, f) for n, f in open_flags)
        raise ProjectError(f"{sid} {tid} cannot be marked kept: {len(open_flags)} high check-clip flag(s) with no "
                           f"answer: {listed}. Look at the frames, then answer each one: story-shorts take answer {sid} "
                           f'{tid} --flag N --dismissed --seen "<times you looked at>" (or --image, or --confirmed)')
    _check_report_lost(root, sid, tid, row)
    others = [t for t in book.takes(sid).values() if t.kept and t.take != tid]
    shotfile.tick_take(root, sid, tid)
    item = f"{sid}_{tid}_{row.res}"
    if item in book.latest and book.latest[item]["outcome"] != "used":
        outcomes.record_outcome(root, item, "used")
    for other in others:  # a take that was kept and is replaced was paid for and is not used
        old = f"{sid}_{other.take}_{other.res}"
        if book.latest.get(old, {}).get("outcome") in (None, "used") and book.paid(old):
            outcomes.record_outcome(root, old, "superseded", reason=f"replaced by {tid}")
    print(f"{sid} {tid} is kept" + (f" (was {', '.join(t.take for t in others)})" if others else ""))


def reject_take(root, sid: str, tid: str, kind: str, reason: str, *, test: bool = False) -> None:
    """Record a take as rejected, with the kind of flaw and what was wrong; a kept row is unticked. With `test` it is
    recorded as a trial that was never meant to be kept: it needs no kind, and counts neither against the shot nor in
    the hit rate. A rejected take cannot be made a test afterwards: `take cause` is what closes a rejection."""
    root = Path(root)
    _ids(sid, tid)
    kind = outcomes.normal_kind(kind)
    if test and not reason.strip():
        raise ProjectError("say what the test was for: --reason \"...\"")
    if not test and not (kind and reason.strip()):
        raise ProjectError("say what kind of flaw it is and what is wrong: --kind KIND --reason \"...\"")
    with records.locked(shotfile.shot_path(root, sid)):
        _reject(root, sid, tid, "test" if test else "rejected", kind, reason.strip())


def _reject(root: Path, sid: str, tid: str, outcome: str, kind: str, reason: str) -> None:
    book = outcomes.Book(root)
    item = book.resolve(sid, tid)
    if outcome == "test" and book.latest.get(item, {}).get("outcome") == "rejected":
        raise ProjectError(f"{item} is recorded as a rejected attempt, and stays one. It stops counting against {sid} "
                           f'once the cause is recorded: story-shorts take cause {sid} --cause "<why>" --change ...')
    outcomes.record_outcome(root, item, outcome, kind, reason)
    print(f"{outcome} {item}{f' ({kind})' if kind else ''}: {reason}")
    row = book.takes(sid).get(tid)
    if row is not None and row.kept:
        shotfile.tick_take(root, sid, tid, kept=False)
        print(f"{sid} {tid} is no longer marked kept")
    book = outcomes.Book(root)
    for line in outcomes.history(book, sid):
        print(line)
    if stop := outcomes.stop_text(book, sid):
        print(f"warn  {stop}")
    for line in outcomes.kind_warnings(book, [sid]):
        print(line)


def add_cause(root, sid: str, cause: str, change: str) -> None:
    root = Path(root)
    _ids(sid)
    if not shotfile.shot_path(root, sid).is_file():
        raise ProjectError(f"no prompt file for {sid}: expected {folders.PROMPTS}/{sid}.md")
    outcomes.record_cause(root, sid, cause, change)
    print(f"{sid}: cause recorded (change: {change}). Rejections before it no longer count against another paid call.")


def _times(text: "str | None") -> list:
    """"3.5, 4.0s" -> [3.5, 4.0]."""
    out = []
    for part in re.split(r"[,\s]+", (text or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d+(?:\.\d+)?)s?", part)
        if not m:
            raise ProjectError(f"--seen is a list of frame times in seconds like \"3.5,4.0\", not {text!r}")
        out.append(float(m.group(1)))
    return out


def register(sub) -> None:
    p = sub.add_parser("take", help="Add a take made outside shot, keep or reject a take, answer a high flag, record "
                                    "why a shot keeps failing. Free.")
    t = p.add_subparsers(dest="take_command", metavar="<add|keep|reject|answer|cause|table>")
    a = t.add_parser("add", help="Register a clip made elsewhere as the next take of a shot.")
    a.add_argument("shot")
    a.add_argument("clip", help="the video file; it is copied, never changed")
    a.add_argument("--note", required=True, help="how it was made")
    a.add_argument("--cost", required=True, type=float, help="what it cost in US$ (0 for a free fix)")
    a.add_argument("--from", dest="parent", metavar="TAKE",
                   help="the take of this shot the clip was made from, e.g. T02: check-clip then compares the two")
    a.add_argument("--keep", action="store_true", help="also tick it as the kept take")
    a.add_argument("--res", help="its resolution label, e.g. 720p (default: from the clip's size)")
    k = t.add_parser("keep", help="Tick a take's row and untick the others.")
    k.add_argument("shot")
    k.add_argument("take")
    r = t.add_parser("reject", help="Record a paid take as rejected, with the flaw, or as a test.")
    r.add_argument("shot")
    r.add_argument("take")
    r.add_argument("--kind", default="", help="the kind of flaw, one short word the same for every shot with it "
                                              "(e.g. identity, anatomy, object_permanence, lens_look, motion); "
                                              "needed without --test")
    r.add_argument("--reason", required=True, help="what is wrong, with its time; with --test, what was tried")
    r.add_argument("--test", action="store_true", help="a paid trial that was never meant to be kept: it counts "
                                                       "neither against the shot nor in the hit rate")
    n = t.add_parser("answer", help="Confirm or dismiss a high check-clip flag of a take; without --flag, list them.")
    n.add_argument("shot")
    n.add_argument("take")
    n.add_argument("--flag", type=int, metavar="N", help="the Nth HIGH flag of the take's check-clip report")
    verdict = n.add_mutually_exclusive_group()
    verdict.add_argument("--confirmed", action="store_true")
    verdict.add_argument("--dismissed", action="store_true", help="needs --seen or --image")
    n.add_argument("--seen", metavar="TIMES", help="the frame times looked at, in seconds: \"3.5,4.0\"")
    n.add_argument("--image", metavar="PATH", help="the still or sheet looked at")
    c = t.add_parser("cause", help="Write down why a shot keeps failing and what changes; allows another paid call.")
    c.add_argument("shot")
    c.add_argument("--cause", required=True)
    c.add_argument("--change", required=True, choices=outcomes.CHANGES)
    b = t.add_parser("table", help="Item, cost, outcome and reason of paid results (after a paid batch).")
    b.add_argument("items", nargs="*", help="takes or spend-log items, e.g. S01_T02 G01_R01_360p (default: all)")


def run(args) -> int:
    if not args.take_command:
        raise ProjectError("usage: story-shorts take <add|keep|reject|answer|cause|table>")
    root = find_root()
    if args.take_command == "add":
        add_take(root, args.shot, args.clip, note=args.note, cost=args.cost, keep=args.keep, res=args.res,
                 parent=args.parent)
    elif args.take_command == "keep":
        keep_take(root, args.shot, args.take)
    elif args.take_command == "reject":
        reject_take(root, args.shot, args.take, args.kind, args.reason, test=args.test)
    elif args.take_command == "cause":
        add_cause(root, args.shot, args.cause, args.change)
    elif args.take_command == "table":
        outcomes.batch_table(root, args.items or None)
    else:
        _answer(root, args)
    return 0


def _answer(root, args) -> None:
    _ids(args.shot, args.take)
    if args.flag is None:
        if args.confirmed or args.dismissed or args.seen is not None or args.image is not None:
            raise ProjectError("say which flag with --flag N (without it, take answer only lists them); nothing was "
                               "recorded")
        flags = outcomes.high_flags(root, args.shot, args.take)
        done = outcomes.answers(root, args.shot, args.take)
        for n, flag in enumerate(flags, 1):
            answer = done.get((flag["category"], flag["at"], flag["text"]))
            print(f"  {outcomes.flag_line(n, flag)} [{answer['verdict'] if answer else 'open'}]")
        if not flags:
            if take_report(root, args.shot, args.take) is None:
                raise ProjectError(f"{args.shot} {args.take} has no check-clip report: run story-shorts check-clip "
                                   f"{args.shot} --take {args.take}")
            print(f"{args.shot} {args.take} has no high flag")
        return
    verdict = "confirmed" if args.confirmed else "dismissed" if args.dismissed else ""
    entry = outcomes.answer_flag(root, args.shot, args.take, args.flag, verdict, _times(args.seen), args.image)
    print(f"{args.shot} {args.take} flag #{args.flag} {entry['verdict']}")
    if verdict == "confirmed":
        print(f'a confirmed flaw stays known if the take is used: story-shorts flaw {args.shot} {args.take} "<what, '
              'with its time>"')
