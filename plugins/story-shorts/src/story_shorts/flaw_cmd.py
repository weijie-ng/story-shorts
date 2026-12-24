"""`story-shorts flaw`: log a known flaw of a kept take, and the user's answer to it. Free, no network.

Entries live in qc/flaws.json (a list). `cut`, `export` and `status` print them with the kept rejects."""
import json
import re
from pathlib import Path
from datetime import date

from story_shorts import records, shot_fields
from story_shorts.known_flaws import CLIP_NAME, FIX_TYPES, FLAWS_FILE, display_kind, entry_default_fix, latest_cut, next_step, normalize_fix, suggested_for_entry, take_report
from story_shorts.project import ProjectError, find_root
from story_shorts.shotfile import SHOT_ID

KIND_MUST_FIX = "must-fix"
KIND_EDIT = "hidden by an edit"


def _read(path) -> list:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise ProjectError(f"{FLAWS_FILE} could not be read ({e}); fix or remove it") from None
    if not isinstance(data, list):
        raise ProjectError(f"{FLAWS_FILE} is not a list; fix or remove it")
    return data


def _update(path, change) -> None:
    """Apply `change(entries)` to the flaws as they are on disk just now and save (see records)."""
    try:
        records.update_json(path, change, default=[], kind=list)
    except OSError as e:
        raise ProjectError(f"could not write {path.name} ({e})") from None


def format_entry(e: dict) -> str:
    state = f"answered: {e['answer']}" if e.get("answer") else "open"
    fix = normalize_fix(e.get("fix"))
    fix = f" (fix: {fix})" if fix else ""
    return f"  #{e.get('n', '?')} {e.get('shot', '?')} {e.get('take', '?')} " \
           f"{display_kind(e.get('kind', KIND_MUST_FIX))}: {' '.join(str(e.get('text', '')).split())}{fix} [{state}]"


def log_flaw(root, shot: str, take: str, text: str, kind: str = KIND_MUST_FIX, fix: str | None = None) -> dict:
    if not re.fullmatch(SHOT_ID, shot):
        raise ProjectError(f"{shot!r} is not a shot id like S04")
    if not re.fullmatch(r"T\d+", take):
        raise ProjectError(f"{take!r} is not a take like T02")
    if not text.strip():
        raise ProjectError("say what the flaw is, with its time")
    shot_fields.refuse_edit_only(root, shot)  # the cut lists a flaw under the take it shows, the other shot's
    path = root / FLAWS_FILE
    _read(path)  # a file that cannot be read stops here with its own message
    entry = {}

    def add(entries):
        n = max([e["n"] for e in entries if isinstance(e, dict) and isinstance(e.get("n"), int)] or [0]) + 1
        entry.update({"n": n, "shot": shot, "take": take, "text": text.strip(), "kind": kind, "fix": fix,
                      "logged": date.today().isoformat(), "answer": None, "answered": None})
        entries.append(entry)

    _update(path, add)
    return entry


def not_in_latest_cut(root, shot: str, take: str) -> str:
    """A note when the latest cut has an edit list and this shot and take are not among its clips, else ''."""
    cut = latest_cut(root)
    if cut is None:
        return ""
    try:
        rows = json.loads(cut.with_suffix(".edl.json").read_text(encoding="utf-8")).get("shots")
    except (AttributeError, OSError, ValueError):
        return ""
    if not isinstance(rows, list):
        return ""
    for r in rows:
        m = CLIP_NAME.match(Path(r["clip"]).stem) if isinstance(r, dict) and isinstance(r.get("clip"), str) else None
        if m and (m.group(1), m.group(2)) == (shot, take):
            return ""
    return f"note: {shot} {take} is not in {cut.stem}; the block prints it only once a cut uses that take"


def answer_flaw(root, n: int, answer: str) -> dict:
    if not answer.strip():
        raise ProjectError("give the user's answer: story-shorts flaw --answer N \"...\"")
    path = root / FLAWS_FILE
    _read(path)
    found = []

    def put(entries):
        for e in entries:
            if isinstance(e, dict) and e.get("n") == n:
                e["answer"] = answer.strip()
                e["answered"] = date.today().isoformat()
                found.append(e)
                return
        raise ProjectError(f"no logged flaw number {n} (story-shorts flaw lists them)")  # nothing is written

    _update(path, put)
    return found[0]


def set_fix(root, n: int, fix: str) -> dict:
    """Set the typed fix of logged entry `n`: the way a choice attaches to a line that is already logged, so it is
    never logged twice. A typed fix also replaces the suggestion of the kept reject line of the same take."""
    path = root / FLAWS_FILE
    _read(path)
    found = []

    def put(entries):
        for e in entries:
            if isinstance(e, dict) and e.get("n") == n:
                e["fix"] = fix
                found.append(e)
                return
        raise ProjectError(f"no logged flaw number {n} (story-shorts flaw lists them)")  # nothing is written

    _update(path, put)
    return found[0]


def register(sub) -> None:
    p = sub.add_parser("flaw", help="Log a known flaw of a kept take, or the user's answer to one; no arguments lists them.")
    p.add_argument("shot", nargs="?", help="shot id, e.g. S04")
    p.add_argument("take", nargs="?", help="take id, e.g. T02")
    p.add_argument("text", nargs="?", help="what the flaw is, with its time")
    p.add_argument("--hand-fix", "--edit", dest="hand_fix", action="store_true", help="the flaw is one your hand fix in the cut hides (a reframe, a cut-away)")
    p.add_argument("--fix", metavar="TYPE", help="the cheapest fix: edit, retake, blocking, trim, hand-fix or accept")
    p.add_argument("--set-fix", nargs=2, metavar=("N", "TYPE"), help="set the fix of logged entry N (edit, retake, blocking, trim, "
                   "hand-fix or accept), instead of logging it again")
    p.add_argument("--answer", type=int, metavar="N", help="store the user's answer on entry N (the text argument)")
    p.add_argument("--list", action="store_true", help="print every logged flaw")


def run(args) -> int:
    root = find_root()
    if args.set_fix:
        number, chosen = args.set_fix
        if not number.isdigit() or normalize_fix(chosen) is None:
            raise ProjectError(f"--set-fix takes an entry number and one of {', '.join(FIX_TYPES)}, not {number!r} {chosen!r}")
        if args.fix is not None or args.answer is not None or args.list or args.shot or args.take or args.text:
            raise ProjectError("--set-fix N TYPE takes nothing else")
        e = set_fix(root, int(number), normalize_fix(chosen))
        print(f"#{e['n']} {e['shot']} {e['take']}: fix is now {e['fix']}")
        print(next_step(e["fix"], e["shot"], e["take"]))
        return 0
    fix = None
    if args.fix is not None:
        fix = normalize_fix(args.fix)
        if fix is None:
            raise ProjectError(f"--fix must be one of {', '.join(FIX_TYPES)}, not {args.fix!r}")
        if args.answer is not None or args.list:
            raise ProjectError("--fix goes with a new flaw, not with --answer or --list")
    if args.answer is not None:
        # argparse fills the positionals in order, so the answer's words may land in any of them
        words = [x for x in (args.shot, args.take, args.text) if x]
        if not words:
            raise ProjectError("give the user's answer: story-shorts flaw --answer N \"...\"")
        if args.list:
            raise ProjectError("use --answer without --list")
        e = answer_flaw(root, args.answer, " ".join(words))
        print(f"answered #{e['n']}")
        return 0
    if args.list and (args.shot or args.take or args.text):
        raise ProjectError("--list takes no shot, take or text")
    if args.list or not (args.shot or args.take or args.text or fix):
        entries = [e for e in _read(root / FLAWS_FILE) if isinstance(e, dict)]
        print("\n".join(format_entry(e) for e in entries) if entries else "no flaws logged")
        return 0
    if not (args.shot and args.take and args.text):
        raise ProjectError('usage: story-shorts flaw <shot> <take> "<what, with its time>" [--hand-fix] [--fix TYPE]')
    e = log_flaw(root, args.shot, args.take, args.text, KIND_EDIT if args.hand_fix else KIND_MUST_FIX, fix)
    print(f"logged #{e['n']}: {e['shot']} {e['take']} {display_kind(e['kind'])}")
    note = not_in_latest_cut(root, e["shot"], e["take"])
    if note:
        print(note)
    shown = fix
    if not fix:
        shown = entry_default_fix(e["kind"])
        if shown:
            print(f"suggested fix: {shown} (this kind of flaw is covered by it; advice only, nothing is stored; "
                  f"store your choice with --set-fix {e['n']} TYPE)")
        else:
            shown = suggested_for_entry(root, e)
            if shown:
                print(f"suggested fix: {shown} (from the take's check-clip flags that touch this time; advice only, nothing is stored; "
                      f"store your choice with --set-fix {e['n']} TYPE)")
    from story_shorts.flaw_fixes import cost_of_fix, option_costs

    report = take_report(root, e["shot"], e["take"])
    if shown:
        print(f"cost of a {shown}: {cost_of_fix(root, None, shown, e['shot'], e['take'], report)} (estimate; --dry-run is the quote)")
    for line in option_costs(root, None, shown, e["shot"], e["take"], report):
        print(f"cost of a {line}")
    if fix:
        from story_shorts import grouping

        print(next_step(fix, e["shot"], e["take"], group=grouping.group_of(root, e["shot"])))
    return 0
