"""List the takes in a cut that the check-clip review rejected, read free from qc/clips/<SHOT>_<TAKE>.json.

The take is the one the cut's edit list names (shots[].clip), so it is the take really in the file. This only
reads and prints: it never blocks a cut or an export.
"""
import json
import re
from pathlib import Path

CLIP_NAME = re.compile(r"^(S\w+?)_(T\d+)")
MAX_FLAW = 80


def _text(s, n=MAX_FLAW) -> str:
    return " ".join(str(s).split())[:n]


def _seconds(x) -> float:
    try:
        return float(x or 0.0)
    except (TypeError, ValueError):
        return 0.0


def known_flaws(root, rows) -> list:
    """For each edit-list row whose clip's stored check-clip verdict is reject: id, take, start (s), score, flaw.
    A missing, unreadable or odd report is skipped."""
    found = []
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
            continue
        if not isinstance(report, dict):
            continue
        review = report.get("review") if isinstance(report.get("review"), dict) else {}
        if (report.get("adjusted_verdict") or review.get("verdict")) != "reject":
            continue
        flags = report.get("flags") if isinstance(report.get("flags"), list) else []
        high = next((f.get("text") for f in flags if isinstance(f, dict) and f.get("severity") == "high"
                     and f.get("text")), None)
        found.append({"id": r.get("id", m.group(1)), "take": m.group(2), "start": _seconds(r.get("start")),
                      "score": review.get("score", "?"), "flaw": _text(high or review.get("summary") or "no reason given")})
    return found


def format_known_flaws(items) -> list:
    """Lines to print: nothing for no items, else a header and one line per kept reject."""
    if not items:
        return []
    lines = ["Known flaws: kept takes the check-clip review rejected. List each to the user before they watch; "
             "a go-ahead on spending does not accept a reject:"]
    for x in items:
        lines.append(f"  {x['id']} {x['take']} reject {x['score']}/10 at {float(x['start']):.2f}s: {_text(x['flaw'])}")
    return lines
