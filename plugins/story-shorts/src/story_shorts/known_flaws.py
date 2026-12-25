"""List the known flaws in a cut: kept takes the check-clip review rejected (qc/clips/<SHOT>_<TAKE>.json), the group review's reject for each
shot of a group call (qc/groups/<GROUP>_<RUN>.json) and the
flaws logged with `story-shorts flaw` (qc/flaws.json).

The take is the one the cut's edit list names (shots[].clip), so it is the take really in the file (for a shot made
from another shot's take, that take). A flaw's time is measured on the take; where the shot's edit picks or reorders
frames, its line also says where that moment is in the cut, or that the shot leaves it out. This only reads and
prints: it never blocks a cut or an export.
"""
import json
import re
from pathlib import Path

from story_shorts import edit_ops, folders, shotfile
from story_shorts.project import ProjectError

CLIP_NAME = re.compile(r"^(S\w+?)_(T\d+)")
MAX_FLAW = 80
_BETWEEN = re.compile(r"^\(between ([^)]*)\)")
FLAWS_FILE = "qc/flaws.json"
FIX_TYPES = ("edit", "retake", "blocking", "trim", "hand fix", "accept")


def normalize_fix(value) -> str | None:
    """A fix type from its spelling ('Hand-Fix' -> 'hand fix'), or None when it is not one of FIX_TYPES."""
    v = " ".join(str(value).lower().replace("-", " ").replace("_", " ").split())
    return v if v in FIX_TYPES else None


def next_step(fix: str, shot: str, take: str, group: "str | None" = None) -> str:
    """The line that says what follows a flaw of this fix type: the next command, or that none is needed.
    Nothing is computed or sent. A retake of a shot in a group (`group`) names both ways to do it."""
    if fix == "retake" and group:
        return (f"next: {shot} is in group {group}: retake it alone (story-shorts shot {shot} --alone --dry-run) or rerun "
                f"the group (story-shorts shot {group} --dry-run); the dry run shows both costs and the director chooses")
    return {
        "edit": f'next: story-shorts edit {shot} {take} "<one positive change>" --ref <character sheet> --dry-run',
        "retake": (f"next: fix the shot in {folders.PROMPTS}/shots.json (or its clay, for a blender shot), run story-shorts prompts, "
                   f"then story-shorts shot {shot} --res 720p --dry-run"),
        "blocking": ("next: change where each character and prop stands, its path or where it looks in the shot's clay "
                     "or driver, render and approve it again, run story-shorts prompts, then story-shorts shot "
                     f"{shot} --res 720p --dry-run; the change is free, the take is not (a frames shot has no "
                     "blocking: a new start frame is a paid image)"),
        "trim": f"next: write the new trim in {shot} {take}'s row in {folders.PROMPTS}/{shot}.md, then story-shorts cut",
        "hand fix": "next: the editor makes it in the cut and logs what it hides with --hand-fix; no paid call",
        "accept": "next: none; log the user's answer with story-shorts flaw --answer N",
    }[fix]


# The fix a logged entry of a kind already has, when it was logged without a typed fix. A flaw "hidden by an edit" is
# one the editor's hand fix covers, so the take's flags say nothing about it. Any other entry is a must-fix: it takes
# the suggestion of the flags that touch it (suggested_for_entry), never the whole take's.
ENTRY_KIND_FIX = {"hidden by an edit": "hand fix"}
ENTRY_REACH_S = 1.0  # a flag touches a logged flaw when its time is within this of a time the flaw's text names
_TIME_IN_TEXT = re.compile(r"(\d+(?:\.\d+)?)\s*s\b")


def _flag_end(flag: dict) -> float:
    """When a stored flag's flaw ends: its "until" for one that lasts, else its "at"."""
    until = flag.get("until")
    return until if isinstance(until, (int, float)) else flag["at"]


def entry_default_fix(kind) -> "str | None":
    return ENTRY_KIND_FIX.get(kind)


def _entry_fix(entry, report, seconds, route=None) -> "str | None":
    """The suggested fix of a logged entry with no typed fix: its kind's fix, else the suggestion of the take's flags
    that touch the entry (a non-low flag, or the stretch it lasts, within ENTRY_REACH_S of a time its text names).
    A must-fix is never 'accept', and a flag that says nothing about the entry gives it no fix: None means the
    reviewer chooses."""
    default = entry_default_fix(entry.get("kind"))
    if default:
        return default
    times = [float(x) for x in _TIME_IN_TEXT.findall(str(entry.get("text") or ""))]
    flags = report.get("flags") if isinstance(report, dict) and isinstance(report.get("flags"), list) else []
    near = [f for f in flags if isinstance(f, dict) and f.get("severity") != "low"
            and isinstance(f.get("at"), (int, float))
            and any(f["at"] - ENTRY_REACH_S <= t <= _flag_end(f) + ENTRY_REACH_S for t in times)]
    if not near:
        return None
    from story_shorts import flaw_fixes

    return flaw_fixes.suggest_for_flags(near, video_s(report) or seconds, route)


def typed_fix(logged, shot: str, take: str) -> "str | None":
    """The most demanding typed fix among the logged entries of a take that are still open; None when there is none.
    It stands for the take's kept-reject line, so the line and the entry never show two fixes."""
    from story_shorts import flaw_fixes

    fixes = [normalize_fix(e.get("fix")) for e in logged
             if e.get("shot") == shot and e.get("take") == take and not e.get("answer")]
    fixes = [f for f in fixes if f]
    return max(fixes, key=flaw_fixes.RANK.index) if fixes else None


def display_kind(kind) -> str:
    """The kind as printed. The stored kind 'hidden by an edit' reads 'hidden by a hand fix'."""
    return "hidden by a hand fix" if kind == "hidden by an edit" else kind


def numbered(folder, stem: str) -> list:
    """(N, path) of each <stem>_vN.mp4 in `folder`, lowest N first."""
    pattern = re.compile(rf"{re.escape(stem)}_v(\d+)\.mp4")
    return sorted((int(m.group(1)), p) for p in Path(folder).glob("*.mp4") if (m := pattern.fullmatch(p.name)))


def next_numbered(folder, stem: str, digits: int = 1) -> Path:
    """The <stem>_vN.mp4 to write: one above the highest there, never a lower number that is free, so the highest is
    always the newest (latest_cut). N is padded with zeros to `digits`."""
    found = numbered(folder, stem)
    return Path(folder) / f"{stem}_v{found[-1][0] + 1 if found else 1:0{digits}d}.mp4"


def latest_cut(root) -> Path | None:
    """The highest-numbered 07_edit/roughcut_vN.mp4, or None."""
    found = numbered(Path(root) / folders.EDIT, "roughcut")
    return found[-1][1] if found else None


def read_flaws(root) -> list:
    """The logged entries of qc/flaws.json; [] when the file is missing, unreadable or not a list."""
    try:
        data = json.loads((Path(root) / FLAWS_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []


def unreadable_flaws(root) -> bool:
    """True when qc/flaws.json exists but cannot be used (not JSON, not a list)."""
    path = Path(root) / FLAWS_FILE
    if not path.is_file():
        return False
    try:
        return not isinstance(json.loads(path.read_text(encoding="utf-8-sig")), list)
    except (OSError, ValueError):
        return True


def _text(s, n=MAX_FLAW) -> str:
    return " ".join(str(s).split())[:n]


def _seconds(x) -> float:
    try:
        return float(x or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _reject_of(report) -> "tuple | None":
    """(review, flags) of a stored report whose verdict is reject; None for any other report or an odd one."""
    if not isinstance(report, dict):
        return None
    review = report.get("review") if isinstance(report.get("review"), dict) else {}
    if (report.get("adjusted_verdict") or review.get("verdict")) != "reject":
        return None
    flags = report.get("flags") if isinstance(report.get("flags"), list) else []
    return review, [f for f in flags if isinstance(f, dict)]


def _metric(report, key) -> "float | None":
    m = report.get("metrics") if isinstance(report, dict) else None
    v = m.get(key) if isinstance(m, dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def video_s(report) -> "float | None":
    """The take's measured length (metrics.video_s) from a stored report; None for a report with no metrics."""
    return _metric(report, "video_s")


def take_seconds(report, notes: str = "", planned: "float | None" = None) -> "float | None":
    """The length of the clip a take is, read for free, in the order of what is surest: the report's measured length
    (metrics.video_s, then metrics.duration_s), what the take's row records for the generation itself
    (shotfile.recorded_seconds), then the shot's planned length (`planned`). This is the clip an edit sends, never a
    cut point of the cut. None when nothing says."""
    return video_s(report) or _metric(report, "duration_s") or shotfile.recorded_seconds(notes) or planned


def _suggested(report, seconds: "float | None" = None, route: "str | None" = None) -> "str | None":
    """The fix a stored check-clip or check-group report suggests for its take: the stored `suggested_fix` when it is
    one of FIX_TYPES, else worked out from the stored flags (a report made before the field existed) against the take's
    length: `seconds` when the report has no metrics."""
    if not isinstance(report, dict):
        return None
    stored = normalize_fix(report.get("suggested_fix")) if report.get("suggested_fix") else None
    if stored:
        return stored
    from story_shorts import flaw_fixes

    flags = report.get("flags") if isinstance(report.get("flags"), list) else []
    return flaw_fixes.suggest_for_flags([f for f in flags if isinstance(f, dict)], video_s(report) or seconds, route)


def take_report(root, shot: str, take: str) -> "dict | None":
    """The take's stored check-clip report, or None when it has none or it cannot be read."""
    try:
        report = json.loads((Path(root) / "qc" / "clips" / f"{shot}_{take}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return report if isinstance(report, dict) else None


def suggested_for_entry(root, entry) -> "str | None":
    """The fix suggested for a logged entry (a dict with shot, take, kind and text) that has no typed fix. Read only."""
    from story_shorts import flaw_fixes

    report = take_report(root, entry.get("shot"), entry.get("take"))
    return _entry_fix(entry, report, _length(root, entry.get("shot"), entry.get("take"), report),
                      flaw_fixes.route_of(root, entry.get("shot")))


def _tone_fixes(fix, flags) -> bool:
    """Whether a suggested `hand fix` is the tone match: one of the flags behind it is a step of light across a cut."""
    from story_shorts import flaw_fixes

    return fix == "hand fix" and any(f.get("category") == "light" and flaw_fixes.between_shots(f) for f in flags)


def _group_reject(root, shot, take, cache: dict) -> "dict | None":
    """The reject of the group run a take is a piece of (qc/groups/<group>_<run>.json), as
    {group, run, review, flaws, report}: `flaws` lists (text, shots, flag) for each high flag, where `shots` is the set of
    shots a flag across a cut names, or None when it touches every piece (no "between", or a "between" that names no shot).
    The result also has `flaw` (the text of the first flag that touches this shot), `fix` (the suggested fix of the
    flags that touch it) and `tone` (that fix is the cut's tone match).
    None when the take is no group piece, or its run's report is missing or not a reject."""
    piece = next((t.group for t in shotfile.takes(root, shot) if t.take == take and t.group), None)
    if piece is None:
        return None
    key = (piece.group, piece.run)
    if key not in cache:
        cache[key] = None
        try:
            report = json.loads((Path(root) / "qc" / "groups" / f"{piece.group}_{piece.run}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = None
        got = _reject_of(report)
        if got:
            review, flags = got
            flaws = []
            for f in flags:
                if f.get("severity") == "high" and f.get("text"):
                    m = _BETWEEN.match(str(f["text"]))  # the group review's; a measured step says it in "between"
                    named = set(re.findall(shotfile.SHOT_ID, str(f.get("between") or (m.group(1) if m else ""))))
                    flaws.append((str(f["text"]), named or None, f))
            if not flaws:
                flaws = [(review.get("summary") or "no reason given", None, None)]
            cache[key] = {"group": piece.group, "run": piece.run, "review": review, "flaws": flaws, "report": report}
    one = cache[key]
    if not one:
        return None
    touching = [(t, f) for t, shots, f in one["flaws"] if shots is None or shot in shots]
    if not touching:
        return None
    from story_shorts import flaw_fixes

    flags = [f for _, f in touching if f is not None]
    route = flaw_fixes.route_of(root, shot)
    fix = (flaw_fixes.suggest_for_flags(flags, video_s(one["report"]), route) if flags
           else _suggested(one["report"], route=route))
    return {**one, "flaw": touching[0][0], "fix": fix, "tone": _tone_fixes(fix, flags)}


def _length(root, shot: str, take: str, report) -> "float | None":
    """The take's clip length for the free fallbacks (take_seconds); None when the shot file cannot be read."""
    try:
        row = next((t for t in shotfile.takes(root, shot) if t.take == take), None)
        return take_seconds(report, row.notes if row else "", shotfile.parse_shot(root, shot).duration)
    except (OSError, ValueError, KeyError, ProjectError):
        return take_seconds(report)


def _costs(root, fix, shot, take, report, tone: bool = False) -> dict:
    """An item's `cost` (the phrase of its fix, flaw_fixes.cost_of_fix; empty for no fix) and `options` (the other paid
    fixes, each with its own estimate, so the user sees every route's price on the line)."""
    from story_shorts import flaw_fixes

    cost = flaw_fixes.TONE_TEXT if tone else flaw_fixes.cost_of_fix(root, None, fix, shot, take, report) if fix else ""
    return {"cost": cost,
            "options": flaw_fixes.option_costs(root, None, fix, shot, take, report)}


def _in_cut(row: dict, times: list) -> str:
    """For an edit-list row that picks or reorders its take's frames: where the take's flagged seconds land in the
    cut; "" for a row without such an edit, or no time."""
    if "range" not in row or not times:
        return ""
    found = []
    for t in times:
        at = edit_ops.shot_s(row, t)
        found.append(f"the take's {t:g}s is not in this cut" if at is None
                     else f"the take's {t:g}s is at {_seconds(row.get('start')) + at:.2f}s of the cut")
    return f" [{'; '.join(found)}]"


def known_flaws(root, rows) -> list:
    """For each edit-list row whose clip's stored check-clip verdict is reject: id, take, start (s), score, flaw.
    A take cut from a group call also lists the group review's reject when it touches that shot (its `group` key
    names the run). A missing, unreadable or odd report is skipped."""
    from story_shorts import flaw_fixes

    found, cache = [], {}
    logged = read_flaws(root)
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("clip"), str):
            continue
        m = CLIP_NAME.match(Path(r["clip"]).stem)
        if not m:
            continue
        item = f"{m.group(1)}_{m.group(2)}"
        named = r.get("id", m.group(1))
        if named != m.group(1):  # a shot made from another shot's take: say whose take it is
            named = f"{named} (from {m.group(1)})"
        report = take_report(root, m.group(1), m.group(2))
        seconds = _length(root, m.group(1), m.group(2), report)
        route = flaw_fixes.route_of(root, m.group(1))
        suggested = _suggested(report, seconds, route)
        chosen = typed_fix(logged, m.group(1), m.group(2))  # a typed fix of a logged flaw replaces the suggestion
        for e in logged:
            if e.get("shot") == m.group(1) and e.get("take") == m.group(2):
                default = _entry_fix(e, report, seconds, route)
                found.append({"id": named, "take": m.group(2), "start": _seconds(r.get("start")),
                              "kind": str(e.get("kind") or "must-fix"), "n": e.get("n"),
                              "flaw": _text(e.get("text") or "no text"), "fix": normalize_fix(e.get("fix")) or default,
                              "fix_source": "typed" if normalize_fix(e.get("fix")) else "suggested",
                              "answer": e.get("answer") or None,
                              "in_cut": _in_cut(r, [float(x) for x in _TIME_IN_TEXT.findall(str(e.get("text") or ""))]),
                              **_costs(root, normalize_fix(e.get("fix")) or default, m.group(1), m.group(2), report)})
        g = _group_reject(root, m.group(1), m.group(2), cache)
        if g:
            found.append({"id": named, "take": m.group(2), "start": _seconds(r.get("start")),
                          "kind": "reject", "answer": None, "score": g["review"].get("score", "?"),
                          "group": f"{g['group']} {g['run']}", "flaw": _text(g["flaw"]),
                          "fix": chosen or g["fix"], "fix_source": "typed" if chosen else "suggested",
                          **_costs(root, chosen or g["fix"], m.group(1), m.group(2), report,
                                   not chosen and g["tone"])})
        got = _reject_of(report)
        if not got:
            continue
        review, flags = got
        worst = next((f for f in flags if f.get("severity") == "high" and f.get("text")), {})
        high = worst.get("text")
        when = [worst["at"]] if isinstance(worst.get("at"), (int, float)) else []
        found.append({"id": named, "take": m.group(2), "start": _seconds(r.get("start")),
                      "kind": "reject", "answer": None, "score": review.get("score", "?"), "flaw": _text(high or review.get("summary") or "no reason given"),
                      "fix": chosen or suggested, "fix_source": "typed" if chosen else "suggested",
                      "in_cut": _in_cut(r, when),
                      **_costs(root, chosen or suggested, m.group(1), m.group(2), report)})
    return found


def _fix_note(x) -> str:
    """' (fix: edit, US$0.50 for 4 s at 720p; also retake US$0.84 ...)' for a typed fix, with ', suggested' after the
    fix for one the flags suggest. The estimates are worked out for free (flaw_fixes.cost_of_fix): the fix's own, then
    each other paid fix's. A line with no fix lists the paid options alone; '' when there is nothing to say."""
    options = x.get("options") or []
    if not x.get("fix"):
        return f" (paid options: {'; '.join(options)})" if options else ""
    cost = f", {x['cost']}" if x.get("cost") else ""
    more = f"; also {'; '.join(options)}" if options else ""
    return f" (fix: {x['fix']}{', suggested' if x.get('fix_source') == 'suggested' else ''}{cost}{more})"


def format_known_flaws(items) -> list:
    """Lines to print: nothing for no items, else a header and one line per flaw."""
    if not items:
        return []
    lines = ["Known flaws: kept takes the check-clip review rejected, and flaws logged with story-shorts flaw. "
             "List each open one to the user before they watch, with its time; a go-ahead on spending does not "
             "accept a flaw. Log the user's answer to a numbered line (#N) with story-shorts flaw --answer N; a kept "
             "reject has no number: write its answer under ## Decisions in production.md (the line is shown again "
             "on every cut and export):"]
    if any(x.get("fix") for x in items):
        lines[0] = lines[0][:-1] + (". A line's (fix: ...) is the cheapest route and shows its estimated cost, "
                                    "worked out from the take's length and resolution: tell the user the cost as printed "
                                    "(story-shorts shot or edit with --dry-run is the quote, before any spend). "
                                    "A fix marked suggested comes from "
                                    "the flags that raised the flaw: it is advice and a starting point, not a decision "
                                    "and not the user's answer; the fix the user chooses is logged with "
                                    "story-shorts flaw --fix when logging a flaw, or story-shorts flaw --set-fix N TYPE on "
                                    "a numbered line (a typed fix replaces a kept reject's suggestion). "
                                    "story-shorts flaw printed the next step when a flaw was logged:")
    for x in items:
        head = f"  {x['id']} {x['take']}"
        at = f"at {float(x['start']):.2f}s"
        in_cut = x.get("in_cut", "")
        if x.get("kind", "reject") == "reject" and "n" not in x:  # a check-clip reject (a logged entry has its n)
            of = f" (the group call {x['group']})" if x.get("group") else ""
            lines.append(f"{head} reject{of} {x.get('score', '?')}/10 {at}: {_text(x['flaw'])}{in_cut}{_fix_note(x)}")
        else:
            state = f"[answered: {_text(x['answer'], 120)}]" if x.get("answer") else "[open]"
            lines.append(f"{head} {display_kind(x['kind'])} #{x.get('n', '?')} {at}: {_text(x['flaw'], 120)}{in_cut}{_fix_note(x)} {state}")
    return lines


def cut_flaw_lines(root, cut) -> list:
    """The known-flaws block for a cut, from its edit list. No cut, no edit list or an unreadable one: []."""
    if cut is None:
        return []
    try:
        rows = json.loads(Path(cut).with_suffix(".edl.json").read_text(encoding="utf-8")).get("shots")
        lines = format_known_flaws(known_flaws(root, rows if isinstance(rows, list) else []))
    except (AttributeError, OSError, ValueError):
        return []
    return lines + unreadable_notice(root)


def unreadable_notice(root) -> list:
    """One notice line when qc/flaws.json exists but cannot be used, else []."""
    if unreadable_flaws(root):
        return [f"{FLAWS_FILE} could not be read: logged flaws are not shown (fix the file; story-shorts flaw says why)"]
    return []
