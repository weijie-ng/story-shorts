"""What became of every paid result, and what has to happen before the next one is paid for.

`.story-shorts/outcomes.jsonl` sits beside spend.jsonl and is only appended to. It holds two kinds of line:

    {"ts", "item", "outcome": "used" | "rejected" | "superseded" | "test", "kind", "reason"}
    {"ts", "shot", "cause", "change"}

`item` is the spend log's: <shot>_<take>_<res>, or <group>_<run>_<res> for a group's one call. The latest line of an
item wins, and a kept take with no line is used. A call that was billed and gave no video has no line of its own (its
take id can be given out again): it reads as the takes recovered from it, else open while it can be recovered. A cause line closes what was rejected before it: with STOP_AFTER
rejected paid results on a shot and no cause recorded since, the next paid `shot` or `edit` of it is refused (`guard`).

qc/flag-answers.jsonl holds the answers to check-clip's high flags: confirmed, or dismissed with the frame times or
the image that were looked at. A take with an unanswered high flag is not marked kept, and the answers are the record
check-clip is calibrated against.

`status_lines` is what `status` says of all this, and of the renders and paid jobs that did not finish."""
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from story_shorts import conformance, folders, paid_results, progress, records, shotfile, spend
from story_shorts.flaw_fixes import FREE_FIXES, FREE_TEXT, route_of
from story_shorts.known_flaws import CLIP_NAME, _group_reject, take_report
from story_shorts.project import ProjectError
from story_shorts.shotfile import SHOT_ID

LOG = Path(folders.STATE) / "outcomes.jsonl"
ANSWERS = "qc/flag-answers.jsonl"
OUTCOMES = ("used", "rejected", "superseded", "test")
CHANGES = ("route", "reference", "blocking", "model", "prompt", "trim")
STOP_AFTER = 2  # rejected paid results on a shot, with no cause recorded since, before another call is refused
NO_KIND = ("", "other")  # kinds that say nothing about a flaw two shots could share
_JOB_DIRS = ("claims", "jobs", "hw_claims")  # .story-shorts/ folders whose .json files are job records


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_outcome(root, item: str, outcome: str, kind: str = "", reason: str = "") -> None:
    if outcome not in OUTCOMES:
        raise ProjectError(f"{outcome!r} is not an outcome; use {', '.join(OUTCOMES)}")
    records.append_jsonl(Path(root) / LOG, {"ts": _now(), "item": item, "outcome": outcome, "kind": kind,
                                            "reason": reason})


def record_cause(root, sid: str, cause: str, change: str) -> None:
    if change not in CHANGES:
        raise ProjectError(f"--change must be one of {', '.join(CHANGES)}, not {change!r}")
    if not cause.strip():
        raise ProjectError("say why the shot keeps failing: --cause \"...\"")
    records.append_jsonl(Path(root) / LOG, {"ts": _now(), "shot": sid, "cause": cause.strip(), "change": change})


def normal_kind(text: str) -> str:
    """A flaw kind as it is stored, so that two spellings count as one: "Lens look" -> "lens_look"."""
    return "_".join(str(text).lower().replace("-", " ").replace("_", " ").split())


# ---------------------------------------------------------------- paid calls and their outcomes

@dataclass
class Call:
    """One paid line of the spend log that bought a video."""
    command: str
    item: str
    shots: tuple  # the shots it made pictures of: one, or a group's members
    usd: float
    model: str
    outcome: str  # one of OUTCOMES, or "open": nobody has said
    lost: bool = False  # billed, and no video came of it


def _is_video(entry: dict) -> bool:
    item, usd = entry.get("item"), entry.get("usd")
    return (entry.get("command") in paid_results.ITEM_COMMANDS and isinstance(item, str)
            and bool(paid_results.ITEM.match(item)) and isinstance(usd, (int, float)) and not isinstance(usd, bool))


def _combined(got: list) -> str:
    """The outcome of one call that made several takes (a group, or a lost video recovered as takes)."""
    if "used" in got:
        return "used"
    if got and all(got):
        return "rejected" if "rejected" in got else got[0]
    return "open"


class Book:
    """The spend log, the outcome lines and the Takes tables of one film, read once."""

    def __init__(self, root):
        self.root = Path(root)
        self.lines = records.read_jsonl(self.root / LOG)
        self.latest = {x["item"]: x for x in self.lines
                       if isinstance(x.get("item"), str) and x.get("outcome") in OUTCOMES}
        log = spend.entries(self.root)
        self.over = paid_results.over_jobs(log)  # calls with nothing left to recover
        self.entries = [e for e in log if _is_video(e)]
        self._takes: dict = {}

    def takes(self, sid: str) -> dict:
        """{take id: row} of a shot's Takes table; empty when there is none or it cannot be read."""
        if sid not in self._takes:
            try:
                rows = shotfile.takes(self.root, sid)
            except (OSError, UnicodeDecodeError, ValueError):
                rows = []
            self._takes[sid] = {t.take: t for t in rows}
        return self._takes[sid]

    def row(self, item: str):
        """The Takes row of an item; None when there is none, or the row of that number has another resolution."""
        m = paid_results.ITEM.match(item)
        row = self.takes(m.group(1)).get(m.group(2)) if m else None
        return row if row is not None and row.res == m.group(3) else None

    def members(self, entry: dict) -> tuple:
        head = paid_results.ITEM.match(entry["item"]).group(1)
        if not re.fullmatch(shotfile.GROUP_ID, head):
            return (head,)
        shots = entry.get("shots")
        if isinstance(shots, list):
            return tuple(map(str, shots))
        try:  # a billed group call that gave no video records no members
            return tuple(m.id for m in shotfile.parse_group(self.root, head).members)
        except (ProjectError, OSError, ValueError):
            return ()

    def of_item(self, item: str) -> "str | None":
        """The latest outcome recorded for a take, else "used" for a kept one, else None."""
        if item in self.latest:
            return self.latest[item]["outcome"]
        row = self.row(item)
        return "used" if row is not None and row.kept else None

    def of_call(self, entry: dict) -> str:
        item = entry["item"]
        lost = paid_results.is_no_video(entry)
        if item in self.latest and not lost:
            return self.latest[item]["outcome"]
        head, number = paid_results.ITEM.match(item).group(1, 2)
        rows = [(sid, t) for sid in self.members(entry) for t in self.takes(sid).values()]
        if lost:
            found = paid_results.INTERACTION.search(str(entry.get("detail", "")))
            iid = found.group(1) if found else None
            back = [self.of_item(f"{sid}_{t.take}_{t.res}") for sid, t in rows
                    if iid in paid_results.RECOVERED.findall(t.notes)]
            if back:
                return _combined(back)
            return "open" if iid and iid not in self.over and entry.get("recoverable") is not False else "rejected"
        off = entry.get("off")
        if isinstance(off, list) and any(k == "unreadable" or (k in conformance.PROPS and conformance.PROPS[k].refuse)
                                         for k in off):
            return "rejected"  # refused by the check: no take was logged
        if re.fullmatch(shotfile.GROUP_ID, head):
            return _combined([self.of_item(f"{sid}_{t.take}_{t.res}") for sid, t in rows
                              if t.group and (t.group.group, t.group.run) == (head, number)])
        return self.of_item(item) or "open"

    def calls(self) -> list:
        return [Call(e["command"], e["item"], self.members(e), float(e["usd"]),
                     str(e.get("model") or ("external" if e["command"] == "take" else "unknown model")),
                     self.of_call(e), paid_results.is_no_video(e)) for e in self.entries]

    def paid(self, item: str) -> bool:
        """True for a take that money was spent on: its own spend line, a group's call, or a recovered video."""
        if any(e["item"] == item and not paid_results.is_no_video(e) for e in self.entries):
            return True
        row = self.row(item)
        return row is not None and (row.group is not None or bool(paid_results.RECOVERED.search(row.notes)))

    def open_rejections(self, sid: str) -> list:
        """The outcome lines of `sid`'s rejected paid results that no cause recorded since has closed."""
        since: dict = {}  # item -> (the line that started its rejection, the line in force)
        cause_at = -1
        for i, line in enumerate(self.lines):
            if line.get("shot") == sid and "cause" in line:
                cause_at = i
            item = line.get("item")
            m = paid_results.ITEM.match(item) if isinstance(item, str) else None
            if not m or m.group(1) != sid or line.get("outcome") not in OUTCOMES:
                continue
            if line["outcome"] == "rejected":
                since[item] = (since[item][0] if item in since else i, line)
            else:
                since.pop(item, None)
        return [line for item, (at, line) in since.items() if at > cause_at and self.paid(item)]

    def resolve(self, sid: str, take: str) -> str:
        """The item of take `take` of shot `sid`: from its row, else from the spend log (a refused video has no row).
        A call that gave no video is no take."""
        row = self.takes(sid).get(take)
        if row is not None:
            return f"{sid}_{take}_{row.res}"
        item = next((e["item"] for e in self.entries
                     if e["item"].startswith(f"{sid}_{take}_") and not paid_results.is_no_video(e)), None)
        if item is None:
            raise ProjectError(f"{sid} has no take {take}: no row in {folders.PROMPTS}/{sid}.md and no spend line for "
                               "a video of it")
        return item


# ---------------------------------------------------------------- before a paid call

def stop_text(book: Book, sid: str) -> "str | None":
    rejected = book.open_rejections(sid)
    if len(rejected) < STOP_AFTER:
        return None
    what = "; ".join(f"{x['item'].split('_')[1]} {x.get('kind') or 'no kind'}: {x.get('reason') or 'no reason'}"
                     for x in rejected)
    return (f"{sid} has {len(rejected)} rejected paid results with no cause recorded since ({what}). Stop: another "
            "call on the same footing is a patch loop. Write down why it keeps failing and what changes, then quote "
            f'again: story-shorts take cause {sid} --cause "<why>" --change {"|".join(CHANGES)}.')


def kind_warnings(book: Book, sids=None) -> list:
    """One line per flaw kind rejected on two shots or more since their causes; with `sids`, only those kinds that
    touch one of these shots."""
    shots = {m.group(1) for x in book.lines if x.get("outcome") == "rejected"
             and (m := paid_results.ITEM.match(str(x.get("item"))))}
    by_kind: dict = {}
    for sid in sorted(shots):
        for line in book.open_rejections(sid):
            if line.get("kind") not in NO_KIND:
                by_kind.setdefault(line.get("kind"), {}).setdefault(sid, line["item"].split("_")[1])
    out = []
    for kind, hit in by_kind.items():
        if len(hit) >= 2 and (sids is None or set(hit) & set(sids)):
            named = " and ".join(f"{sid} {take}" for sid, take in hit.items())
            out.append(f"warn  the same flaw kind, {kind}, was rejected on {named}: a pattern, not a bad roll. Find "
                       "what these shots share and change it for all of them before paying for any of them again "
                       '(story-shorts take cause <shot> --cause "<why>" --change ...).')
    return out


def _free_option(book: Book, sid: str) -> str:
    route = route_of(book.root, sid)
    options = ["trim the bad stretch off", "hide it with a hand fix in the cut"]
    if route == "blender":
        options.append("change the blocking and render the clay again")
    elif route == "driver":
        options.append("fix the motion or staging in the driver render")
    text = f"  Free first: {', '.join(options[:-1])} or {options[-1]}."
    for line in reversed(book.open_rejections(sid)):
        take = line["item"].split("_")[1]
        fix = (take_report(book.root, sid, take) or {}).get("suggested_fix")
        if FREE_FIXES.get(fix) == FREE_TEXT:  # not "blocking": the take made from that change is paid
            return f"{text} check-clip suggests a free fix for {take}: {fix}."
    return text


def history(book: Book, sid: str) -> list:
    """The paid attempts and spend of a shot so far, and the free option; nothing for a shot with none."""
    calls = [c for c in book.calls() if sid in c.shots]
    if not calls:
        return []
    line = (f"{sid}: {len(calls)} paid attempt{'' if len(calls) == 1 else 's'} so far, "
            f"US${sum(c.usd for c in calls):.2f}")
    shared = sum(len(c.shots) > 1 for c in calls)
    if shared:
        line += f" ({shared} of them group calls shared with other shots, counted whole)"
    rejected = len(book.open_rejections(sid))
    if rejected:
        line += f"; {rejected} rejected with no cause recorded since"
    return [line, _free_option(book, sid)]


def guard(root, sids, dry_run: bool) -> None:
    """Call before a paid `shot` or `edit` of `sids`: prints each shot's attempts, spend and free option, then
    refuses (a dry run only warns) when one of them has been rejected STOP_AFTER times with no cause recorded."""
    book = Book(root)
    stops = []
    for sid in sids:
        for line in history(book, sid):
            print(line)
        if stop := stop_text(book, sid):
            stops.append(stop)
    for line in kind_warnings(book, sids):
        print(line)
    if not stops:
        return
    if not dry_run:
        raise ProjectError(f"{' '.join(stops)} Nothing was sent.")
    for stop in stops:
        print(f"warn  {stop} A real run is refused until then.")


# ---------------------------------------------------------------- high flags and their answers

def _reports(held: dict, flag) -> bool:
    """Whether the report's flag `held` already is the review's `flag`: the same words (a withdrawn one ends with
    them), or one high flag for a look the local face check saw too."""
    from story_shorts.clip_review import same_look

    if (held.get("category"), held.get("at")) == (flag.category, flag.at) and str(held.get("text")).endswith(flag.text):
        return True
    return held.get("severity") == "high" and same_look(held, vars(flag))


def high_flags(root, sid: str, take: str) -> list:
    """The high flags of a take's check-clip report as {"category", "at", "text"}, in the report's order (flag N of
    `take answer` is the Nth of these). A free re-measure keeps a paid review's issues outside "flags", so those
    count too, except the ones its close-up check withdrew. A piece of a group take also has the high flags of the
    run's review that touch its shot; their times are the group video's, which "of" names."""
    report = take_report(root, sid, take) or {}
    from story_shorts.review import kept_issue_flags

    flags = [f for f in report.get("flags") or [] if isinstance(f, dict)]
    confirmation = report.get("confirmation") if isinstance(report.get("confirmation"), dict) else {}
    taken_back = [i for i in confirmation.get("issues") or [] if isinstance(i, dict) and i.get("confirmed") is False]
    # worded as kept_issue_flags words them, so that the two compare
    withdrawn = [(f.category, f.at, f.text) for f in kept_issue_flags({"review": {"issues": taken_back}})]
    held = list(flags)  # what the report itself lists: a full review's issues are among them, worded as below
    flags += [{"category": f.category, "severity": f.severity, "at": f.at, "text": f.text}
              for f in kept_issue_flags(report)
              if (f.category, f.at, f.text) not in withdrawn and not any(_reports(x, f) for x in held)]
    out = [{"category": f.get("category"), "at": f.get("at"), "text": f.get("text")}
           for f in flags if f.get("severity") == "high"]
    if group := _group_reject(root, sid, take, {}):
        out += [{"category": f.get("category"), "at": f.get("at"), "text": f.get("text"),
                 "of": f"{group['group']} {group['run']}"}
                for _, shots, f in group["flaws"] if f is not None and (shots is None or sid in shots)]
    return out


def _flag_key(flag: dict) -> tuple:
    return flag.get("category"), flag.get("at"), flag.get("text")


def answers(root, sid: str, take: str) -> dict:
    """{flag key: its latest answer} for one take."""
    return {_flag_key(a): a for a in records.read_jsonl(Path(root) / ANSWERS)
            if a.get("shot") == sid and a.get("take") == take}


def unanswered(root, sid: str, take: str) -> list:
    """(N, flag) for each high flag of the take that nobody has confirmed or dismissed."""
    done = answers(root, sid, take)
    return [(n, f) for n, f in enumerate(high_flags(root, sid, take), 1) if _flag_key(f) not in done]


def flag_line(n: int, flag: dict) -> str:
    at = flag.get("at")
    when = f" at {at:g}s" if isinstance(at, (int, float)) else ""
    if flag.get("of"):
        when += f" of {flag['of']}"
    return f"#{n} [{flag.get('category')}]{when}: {' '.join(str(flag.get('text')).split())[:160]}"


def answer_flag(root, sid: str, take: str, n: int, verdict: str, seen=(), image: "str | None" = None) -> dict:
    """Record what was found on looking at high flag `n` of a take. A dismissal needs the frame times that were
    looked at (`seen`) or an image of them (`image`, a file)."""
    root = Path(root)
    flags = high_flags(root, sid, take)
    if not flags:
        raise ProjectError(f"{sid} {take} has no high flag to answer (qc/clips/{sid}_{take}.json)")
    if not 1 <= n <= len(flags):
        raise ProjectError(f"{sid} {take} has {len(flags)} high flag(s); --flag is 1 to {len(flags)}")
    if verdict not in ("confirmed", "dismissed"):
        raise ProjectError("say --confirmed or --dismissed")
    if image is not None:
        path = Path(image) if Path(image).is_file() else root / image
        if not path.is_file():
            raise ProjectError(f"no image {image}")
        from PIL import Image

        try:
            with Image.open(path) as picture:
                picture.verify()
        except Exception:
            raise ProjectError(f"{image} is not an image that can be opened; give the still or sheet you looked "
                               "at") from None
        try:
            image = path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            image = path.name  # outside the film: the name only, never a path of this machine
    if verdict == "dismissed" and not seen and not image:
        raise ProjectError(f"a high flag is dismissed only after looking: give --seen \"<frame times in seconds>\" or "
                           f"--image <still>. {flag_line(n, flags[n - 1])}")
    entry = {"ts": _now(), "shot": sid, "take": take, "flag": n, **flags[n - 1], "verdict": verdict,
             "seen": list(seen), "image": image}
    records.append_jsonl(root / ANSWERS, entry)
    return entry


def open_flag_lines(root, rows=None) -> list:
    """For `status` and `cut`: the kept takes (of the whole film, or of an edit list's `rows`) that still have an
    unanswered high flag, as when a row was ticked by hand. Never raises."""
    try:
        root = Path(root)
        if rows is None:
            pairs = [(f.stem, t.take) for f in sorted((root / folders.PROMPTS).glob("S*.md"))
                     if re.fullmatch(SHOT_ID, f.stem) for t in shotfile.takes(root, f.stem) if t.kept]
        else:
            # once each: a shot made from another shot's take names the same clip
            pairs = list(dict.fromkeys(m.group(1, 2) for r in rows if (m := CLIP_NAME.match(Path(r["clip"]).stem))))
        lines = [f"  {sid} {take} {flag_line(n, f)}" for sid, take in pairs for n, f in unanswered(root, sid, take)]
    except Exception:  # advice only
        return []
    if not lines:
        return []
    return ["Kept takes with a high check-clip flag that nobody answered. Look at the frames at the time given, then: "
            'story-shorts take answer <shot> <take> --flag N --confirmed, or --dismissed --seen "<times>"'] + lines


# ---------------------------------------------------------------- reports

def _resolve_key(book: Book, key: str) -> str:
    """The item of a key that no spend line starts with: a take that was no call of its own (a group's piece)."""
    m = re.fullmatch(rf"({SHOT_ID})_(T\d+)(?:_\d+p)?", key)
    if not m:
        raise ProjectError(f"no paid result {key!r}: give a take (S01_T02) or a spend-log item (G01_R01_360p)")
    return book.resolve(*m.group(1, 2))


def _reason(line: "dict | None") -> str:
    return ": ".join(x for x in (line.get("kind"), line.get("reason")) if x) if line else ""


def batch_table(root, items=None) -> list:
    """Print, and return, one row per paid call: item, cost, outcome, reason. `items` are spend-log items
    (S01_T02_360p, G01_R01_360p) or takes and runs (S01_T02, "S01 T02"); without them every paid call."""
    book = Book(root)
    calls = book.calls()
    rows = [("item", "cost", "outcome", "reason")]
    for raw in items or list(dict.fromkeys(c.item for c in calls)):
        key = "_".join(str(raw).split())
        numbered = re.fullmatch(rf"({SHOT_ID}|{shotfile.GROUP_ID})_[TR]\d+", key)  # a bare shot id is no result
        mine = [c for c in calls if c.item == key or (numbered and c.item.startswith(key + "_"))]
        if mine:
            rows += [(c.item, f"US${c.usd:.2f}", c.outcome,
                      "billed, no video" if c.lost else _reason(book.latest.get(c.item))) for c in mine]
            continue
        item = _resolve_key(book, key)
        row = book.row(item)
        cost = f"in {row.group.group} {row.group.run}" if row is not None and row.group else "US$0.00"
        rows.append((item, cost, book.of_item(item) or "open", _reason(book.latest.get(item))))
    if len(rows) == 1:
        out = ["no paid result is logged"]
    else:
        widths = [max(len(r[i]) for r in rows) for i in range(3)]
        out = ["  ".join([*(c.ljust(w) for c, w in zip(r[:3], widths)), r[3]]).rstrip() for r in rows]
    print("\n".join(out))
    return out


def _money(calls: list) -> str:
    totals = {o: sum(c.usd for c in calls if c.outcome == o) for o in (*OUTCOMES, "open")}
    return ", ".join(f"{o} US${totals[o]:.2f}" for o in ("used", "rejected", "open", "superseded", "test")
                     if o in ("used", "rejected", "open") or any(c.outcome == o for c in calls))


def _money_lines(book: Book) -> list:
    calls = book.calls()
    if not calls:
        return []
    out = [f"Paid results: {_money(calls)}"]
    groups: dict = {}
    for c in calls:
        groups.setdefault((c.command, c.model), []).append(c)
    for (command, model), mine in sorted(groups.items()):
        judged = sum(c.outcome in ("used", "rejected", "superseded") for c in mine)
        used = sum(c.outcome == "used" for c in mine)
        rate = f"{used} of {judged} judged ({round(100 * used / judged)}%)" if judged else "nothing judged yet"
        out.append(f"  {command} on {model}: {_money(mine)}; hit rate {rate}")
    return out


def _stop_lines(book: Book) -> list:
    shots = sorted({m.group(1) for x in book.lines if (m := paid_results.ITEM.match(str(x.get("item"))))})
    return [f"Stopped: {stop}" for sid in shots if (stop := stop_text(book, sid))] + kind_warnings(book)


def _duration(seconds: float) -> str:
    return f"{round(seconds)} s" if seconds < 90 else f"{round(seconds / 60)} min"


def render_lines(root) -> list:
    """The clay and driver renders that are running, were cut off, or failed."""
    out = []
    for path in progress.find(root):
        data = progress.read(path)
        if not data or data.get("state") == "done":
            continue
        sid, kind = path.parent.parent.name, path.parent.name
        frames = f"{data.get('frames_done')} of {data.get('frames_total')} frames done"
        if data.get("state") == "running" and not progress.is_interrupted(data):
            eta = data.get("eta_s")
            left = f"about {_duration(eta)} left" if isinstance(eta, (int, float)) else "time left not known yet"
            out.append(f"Rendering: {sid} {kind}, {frames}, {left}")
        else:
            what = "Failed" if data.get("state") == "failed" else "Interrupted"
            flag = " --preview" if str(data.get("job")).endswith(" preview") else ""  # the driver's other render
            out.append(f"{what} render: {sid} {kind}, {frames}; story-shorts {kind} {sid}{flag} takes it up again, "
                       "keeping the finished frames while their inputs are unchanged")
    return out


def job_records(root) -> list:
    """The records of paid jobs under .story-shorts/: {"label", "state": claimed|sent|submitted|done, "job_id",
    "ts"}, from *.claim files, *.job.json files and the .json files of a claims or jobs folder."""
    base = Path(root) / folders.STATE
    out = []
    for path in sorted(base.rglob("*")) if base.is_dir() else []:
        name = path.name
        if not (name.endswith((".claim", ".job.json")) or (name.endswith(".json") and path.parent.name in _JOB_DIRS)):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # a record written as one line per state: the last line stands
            lines = records.read_jsonl(path)
            data = lines[-1] if lines else None
        if isinstance(data, dict) and data.get("state"):
            out.append({"label": path.stem, **data})
    return out


def job_lines(root) -> list:
    """The paid jobs that may have been billed and whose video is not in the film: those a process is still on, and
    those left behind. A label is <shot>_<res> or <shot>_<take>_<res>; any other is named with its job id only."""
    out = []
    for job in job_records(root):
        label, state, iid = job.get("label"), job.get("state"), job.get("job_id")
        if state not in ("sent", "submitted"):
            continue
        ts = job.get("ts")
        if isinstance(ts, (int, float)):
            ts = datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")
        since = f", since {ts}" if ts else ""
        pid = job.get("pid")
        if pid != os.getpid() and progress._alive(pid):
            out.append(f"Paid job running: {label} (job {iid or 'id not known yet'}{since}); process {pid} is still on "
                       "it. Do not submit it again")
            continue
        m = re.fullmatch(rf"({SHOT_ID})_(?:T\d+_)?(\d+p)", str(label))
        how = (f"story-shorts shot {m.group(1)} --recover {iid or '<job id>'} --res {m.group(2)}" if m
               else "fetch it with its job id")
        if not iid:
            out.append(f"Paid job may have started: {label} (sent, no job id{since}). Check the provider's activity "
                       f"page before anything is submitted again; if the job is there: {how}")
            continue
        out.append(f"Paid job submitted and not fetched: {label} (job {iid}{since}). Do not submit it again; {how}")
    return out


def status_lines(root) -> list:
    """What `status` prints: spend by outcome, stopped shots, unanswered flags, unfinished renders and jobs. A part
    that cannot be read is left out: `status` never fails over it."""
    out = []
    for part in (lambda: _money_lines(Book(root)), lambda: _stop_lines(Book(root)), lambda: open_flag_lines(root),
                 lambda: render_lines(root), lambda: job_lines(root)):
        try:
            out += part()
        except Exception:
            continue
    return out
