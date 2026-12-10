"""List the known flaws in a cut: kept takes the check-clip review rejected (qc/clips/<SHOT>_<TAKE>.json), the group review's reject for each
shot of a group call (qc/groups/<GROUP>_<RUN>.json) and the
flaws logged with `story-shorts flaw` (qc/flaws.json).

The take is the one the cut's edit list names (shots[].clip), so it is the take really in the file. This only
reads and prints: it never blocks a cut or an export.
"""
import json
import re
from pathlib import Path

from story_shorts import folders, shotfile

CLIP_NAME = re.compile(r"^(S\w+?)_(T\d+)")
MAX_FLAW = 80
_BETWEEN = re.compile(r"^\(between ([^)]*)\)")
FLAWS_FILE = "qc/flaws.json"
FIX_TYPES = ("edit", "retake", "trim", "hand fix", "accept")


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
        "trim": f"next: write the new trim in {shot} {take}'s row in {folders.PROMPTS}/{shot}.md, then story-shorts cut",
        "hand fix": "next: the editor makes it in the cut and logs what it hides with --hand-fix; no paid call",
        "accept": "next: none; log the user's answer with story-shorts flaw --answer N",
    }[fix]


def display_kind(kind) -> str:
    """The kind as printed. The stored kind 'hidden by an edit' reads 'hidden by a hand fix'."""
    return "hidden by a hand fix" if kind == "hidden by an edit" else kind


def latest_cut(root) -> Path | None:
    """The highest-numbered 07_edit/roughcut_vN.mp4, or None."""
    found = []
    for p in (Path(root) / folders.EDIT).glob("roughcut_v*.mp4"):
        m = re.fullmatch(r"roughcut_v(\d+)\.mp4", p.name)
        if m:
            found.append((int(m.group(1)), p))
    return max(found)[1] if found else None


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


def _video_s(report) -> "float | None":
    m = report.get("metrics") if isinstance(report, dict) else None
    v = m.get("video_s") if isinstance(m, dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _suggested(report) -> "str | None":
    """The fix a stored check-clip or check-group report suggests for its take: the stored `suggested_fix` when it is
    one of FIX_TYPES, else worked out from the stored flags (a report made before the field existed)."""
    if not isinstance(report, dict):
        return None
    stored = normalize_fix(report.get("suggested_fix")) if report.get("suggested_fix") else None
    if stored:
        return stored
    from story_shorts import flaw_fixes

    flags = report.get("flags") if isinstance(report.get("flags"), list) else []
    return flaw_fixes.suggest_for_flags([f for f in flags if isinstance(f, dict)], _video_s(report))


def take_report(root, shot: str, take: str) -> "dict | None":
    """The take's stored check-clip report, or None when it has none or it cannot be read."""
    try:
        report = json.loads((Path(root) / "qc" / "clips" / f"{shot}_{take}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return report if isinstance(report, dict) else None


def suggested_for_take(root, shot: str, take: str) -> "str | None":
    """The fix the take's stored check-clip report suggests; None when it has no report or no suggestion. Read only."""
    return _suggested(take_report(root, shot, take))


def _group_reject(root, shot, take, cache: dict) -> "dict | None":
    """The reject of the group run a take is a piece of (qc/groups/<group>_<run>.json), as
    {group, run, review, flaws, report}: `flaws` lists (text, shots, flag) for each high flag, where `shots` is the set of
    shots a flag across a cut names, or None when it touches every piece (no "between", or a "between" that names no shot).
    The result also has `flaw` (the text of the first flag that touches this shot) and `fix` (the suggested fix of the
    flags that touch it).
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
                    m = _BETWEEN.match(str(f["text"]))
                    named = set(re.findall(shotfile.SHOT_ID, m.group(1))) if m else set()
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
    fix = flaw_fixes.suggest_for_flags(flags, _video_s(one["report"])) if flags else _suggested(one["report"])
    return {**one, "flaw": touching[0][0], "fix": fix}


class _Costs:
    """The cost phrase of each item's fix (flaw_fixes.cost_of_fix), with the config loaded once and only when a paid fix
    needs it. A cost that cannot be worked out is a phrase saying why, never an exception."""

    def __init__(self, root):
        self.root, self.cfg = root, None

    def of(self, fix, shot, take, report) -> str:
        if not fix:
            return ""
        from story_shorts import flaw_fixes

        if self.cfg is None and fix in flaw_fixes.PAID_FIXES:
            try:
                from story_shorts.project import load_config

                self.cfg = load_config(self.root)
            except Exception as e:  # a bad config must not stop a cut or an export
                return f"cost not worked out: {' '.join(str(e).split())[:100]}"
        return flaw_fixes.cost_of_fix(self.root, self.cfg, fix, shot, take, report)


def known_flaws(root, rows) -> list:
    """For each edit-list row whose clip's stored check-clip verdict is reject: id, take, start (s), score, flaw.
    A take cut from a group call also lists the group review's reject when it touches that shot (its `group` key
    names the run). A missing, unreadable or odd report is skipped."""
    found, cache = [], {}
    logged = read_flaws(root)
    costs = _Costs(root)
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("clip"), str):
            continue
        m = CLIP_NAME.match(Path(r["clip"]).stem)
        if not m:
            continue
        item = f"{m.group(1)}_{m.group(2)}"
        try:
            report = json.loads((Path(root) / "qc" / "clips" / f"{item}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = None
        suggested = _suggested(report)
        for e in logged:
            if e.get("shot") == m.group(1) and e.get("take") == m.group(2):
                found.append({"id": r.get("id", m.group(1)), "take": m.group(2), "start": _seconds(r.get("start")),
                              "kind": str(e.get("kind") or "must-fix"), "n": e.get("n"),
                              "flaw": _text(e.get("text") or "no text"), "fix": normalize_fix(e.get("fix")) or suggested,
                              "fix_source": "typed" if normalize_fix(e.get("fix")) else "suggested",
                              "answer": e.get("answer") or None,
                              "cost": costs.of(normalize_fix(e.get("fix")) or suggested, m.group(1), m.group(2), report)})
        g = _group_reject(root, m.group(1), m.group(2), cache)
        if g:
            found.append({"id": r.get("id", m.group(1)), "take": m.group(2), "start": _seconds(r.get("start")),
                          "kind": "reject", "answer": None, "score": g["review"].get("score", "?"),
                          "group": f"{g['group']} {g['run']}", "flaw": _text(g["flaw"]),
                          "fix": g["fix"], "fix_source": "suggested",
                          "cost": costs.of(g["fix"], m.group(1), m.group(2), g["report"])})
        got = _reject_of(report)
        if not got:
            continue
        review, flags = got
        high = next((f.get("text") for f in flags if f.get("severity") == "high" and f.get("text")), None)
        found.append({"id": r.get("id", m.group(1)), "take": m.group(2), "start": _seconds(r.get("start")),
                      "kind": "reject", "answer": None, "score": review.get("score", "?"), "flaw": _text(high or review.get("summary") or "no reason given"),
                      "fix": suggested, "fix_source": "suggested", "cost": costs.of(suggested, m.group(1), m.group(2), report)})
    return found


def _fix_note(x) -> str:
    """' (fix: edit, US$0.50 for 4 s at 720p)' for a typed fix, with ', suggested' after the fix for one the flags
    suggest, '' for none. The cost is an estimate worked out for free (flaw_fixes.cost_of_fix)."""
    if not x.get("fix"):
        return ""
    cost = f", {x['cost']}" if x.get("cost") else ""
    return f" (fix: {x['fix']}{', suggested' if x.get('fix_source') == 'suggested' else ''}{cost})"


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
                                    "story-shorts flaw --fix. story-shorts flaw printed the next step when a flaw was logged:")
    for x in items:
        head = f"  {x['id']} {x['take']}"
        at = f"at {float(x['start']):.2f}s"
        if x.get("kind", "reject") == "reject" and "n" not in x:  # a check-clip reject (a logged entry has its n)
            of = f" (the group call {x['group']})" if x.get("group") else ""
            lines.append(f"{head} reject{of} {x.get('score', '?')}/10 {at}: {_text(x['flaw'])}{_fix_note(x)}")
        else:
            state = f"[answered: {_text(x['answer'], 120)}]" if x.get("answer") else "[open]"
            lines.append(f"{head} {display_kind(x['kind'])} #{x.get('n', '?')} {at}: {_text(x['flaw'], 120)}{_fix_note(x)} {state}")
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
