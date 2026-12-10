"""Compare one grouped take with the same shots made one by one (item 7 of #79).

This module spends no money and calls no API. It only reads files a live run left in a film folder:

  - the group's sidecar, `06_generations/_groups/<gid>_<run>_<res>.json`;
  - the spend log, `.story-shorts/spend.jsonl`;
  - the check-clip reports of the pieces and of the shots made alone, `qc/clips/<shot>_<take>.json`;
  - the group check's report, `qc/groups/<gid>_<run>.json`.

`compare(root, gid, run)` returns a dict and writes `qc/groups/<gid>_comparison.md`. `render(result)` makes the
markdown table. The procedure that uses it is `skills/camera/references/grouped-takes-test.md`.

Rules the numbers follow:

  - A count is None when the report it comes from is missing. It is never guessed as 0.
  - A shot's takes made alone are the takes the spend log holds for it that are not pieces of a group run, oldest
    first. Run it on a film where the shots had no other takes before the test, or the counts include them.
  - A retake is a take beyond the first of a shot (alone), or a run beyond the first of the group (grouped).
  - Both arms are counted from the same kind of report: the check-clip report of one take of each shot, which is the
    shot's piece (grouped) or its first take made alone. A shot retaken alone counts once, not once per take, and a
    flag is counted once. Identity is counted for the first shot (early) and the last shot (late); continuity is
    summed over every shot's report.
  - The group check's report has no alone equivalent, so it is its own rows ("Group check"): its continuity flags,
    and its identity flags whose time falls inside the first and the last piece. They are never added to the
    grouped column above.
  - Cut error is the found time minus the planned time of each cut. Only a grouped take has cuts.
"""
import json
import re
from pathlib import Path

CONTINUITY = ("position", "screen_direction", "light", "look")
LOG = Path(".story-shorts") / "spend.jsonl"


def _json(path: Path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _flags(report) -> "list | None":
    if report is None:
        return None
    flags = report.get("flags")
    return [f for f in flags if isinstance(f, dict)] if isinstance(flags, list) else []


def _count(flags, category: str, window: "tuple | None" = None) -> "int | None":
    """How many flags have this category (and, with a window, a time inside it). None when there are no flags to read."""
    if flags is None:
        return None
    n = 0
    for f in flags:
        if f.get("category") != category:
            continue
        if window is not None:
            at = f.get("at")
            if not isinstance(at, (int, float)) or not window[0] <= at < window[1]:
                continue
        n += 1
    return n


def _sum(*counts) -> "int | None":
    known = [c for c in counts if c is not None]
    return sum(known) if known else None


def _spend_lines(root: Path) -> list:
    path = Path(root) / LOG
    lines = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return lines
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            lines.append(entry)
    return lines


def _usd(entry: dict) -> float:
    try:
        return float(entry.get("usd") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _sidecar(root: Path, gid: str, run: str) -> dict:
    found = sorted((Path(root) / "06_generations" / "_groups").glob(f"{gid}_{run}_*.json"))
    data = _json(found[0]) if found else None
    if data is None:
        raise FileNotFoundError(f"no sidecar for {gid} {run} under 06_generations/_groups/")
    return data


def _group_pieces(root: Path, gid: str) -> set:
    """(shot, take) of every piece of every run of the group."""
    pieces = set()
    for path in sorted((Path(root) / "06_generations" / "_groups").glob(f"{gid}_R*.json")):
        for p in (_json(path) or {}).get("pieces", []):
            if isinstance(p, dict):
                pieces.add((p.get("shot"), p.get("take")))
    return pieces


def _alone_takes(root: Path, shots: list, pieces: set, lines: list) -> dict:
    """{shot: [(take, usd), ...]} oldest first, from the spend log, for takes that are not group pieces."""
    out = {sid: [] for sid in shots}
    take = re.compile(r"^(S\d+[a-z0-9]*)_(T\d+)_\w+$")
    for entry in sorted(lines, key=lambda e: str(e.get("ts", ""))):
        if entry.get("command") != "shot":
            continue
        m = take.match(str(entry.get("item", "")))
        if m and m.group(1) in out and (m.group(1), m.group(2)) not in pieces:
            out[m.group(1)].append((m.group(2), _usd(entry)))
    return out


def compare(root, gid: str, run: str, *, write: bool = True) -> dict:
    """The grouped run `run` of `gid` against the same shots made alone. Writes qc/groups/<gid>_comparison.md."""
    root = Path(root)
    sidecar = _sidecar(root, gid, run)
    pieces = [p for p in sidecar.get("pieces", []) if isinstance(p, dict)]
    shots = [p["shot"] for p in pieces]
    if len(shots) < 2:
        raise ValueError(f"{gid} {run}: the sidecar has {len(shots)} piece(s); a group has two or more")
    first, last = pieces[0], pieces[-1]
    lines = _spend_lines(root)

    # grouped
    group_report = _json(root / "qc" / "groups" / f"{gid}_{run}.json")
    group_flags = _flags(group_report)

    def piece_flags(p):
        return _flags(_json(root / "qc" / "clips" / f"{p['shot']}_{p['take']}.json"))

    def group_window(p):
        return (float(p.get("from_s") or 0.0), float(p.get("to_s") or 0.0))

    cuts = [{"between": f"{c.get('after')}/{c.get('before')}", "planned_s": c.get("planned_s"),
             "found_s": c.get("found_s"), "found": bool(c.get("found")),
             "error_s": round(c["found_s"] - c["planned_s"], 3) if c.get("found") else None}
            for c in sidecar.get("cuts", []) if isinstance(c, dict)]
    runs = sorted({p.name.split("_")[1] for p in (root / "06_generations" / "_groups").glob(f"{gid}_R*.json")})
    group_lines = [e for e in lines if e.get("command") == "shot" and str(e.get("item", "")).startswith(f"{gid}_R")]
    first_run_usd = sum(_usd(e) for e in group_lines if str(e["item"]).split("_")[1] == (runs[0] if runs else run))
    total_usd = sum(_usd(e) for e in group_lines)
    grouped = {
        "identity": {"early": _count(piece_flags(first), "identity"), "late": _count(piece_flags(last), "identity")},
        "cut_error_s": cuts,
        "continuity": {c: _sum(*[_count(piece_flags(p), c) for p in pieces]) for c in CONTINUITY},
        "group_check": {
            "identity": {"early": _count(group_flags, "identity", group_window(first)),
                         "late": _count(group_flags, "identity", group_window(last))},
            "continuity": {c: _count(group_flags, c) for c in CONTINUITY}},
        "cost": {"usd": round(total_usd, 4), "calls": len(group_lines), "retakes": max(0, len(runs) - 1),
                 "retake_usd": round(total_usd - first_run_usd, 4)},
    }

    # alone
    alone_takes = _alone_takes(root, shots, _group_pieces(root, gid), lines)

    def first_alone_flags(sid):
        takes = alone_takes[sid]
        return _flags(_json(root / "qc" / "clips" / f"{sid}_{takes[0][0]}.json")) if takes else None

    first_alone = [first_alone_flags(sid) for sid in shots]
    continuity = {c: _sum(*[_count(f, c) for f in first_alone]) for c in CONTINUITY}
    retake_lines = [(t, u) for sid in shots for t, u in alone_takes[sid][1:]]
    alone = {
        "identity": {"early": _count(first_alone_flags(shots[0]), "identity"),
                     "late": _count(first_alone_flags(shots[-1]), "identity")},
        "cut_error_s": None,
        "continuity": continuity,
        "cost": {"usd": round(sum(u for sid in shots for _, u in alone_takes[sid]), 4),
                 "calls": sum(len(alone_takes[sid]) for sid in shots), "retakes": len(retake_lines),
                 "retake_usd": round(sum(u for _, u in retake_lines), 4)},
        "takes": {sid: [t for t, _ in alone_takes[sid]] for sid in shots},
    }

    result = {"group": gid, "run": run, "shots": shots, "grouped": grouped, "alone": alone}
    if write:
        out = root / "qc" / "groups" / f"{gid}_comparison.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render(result), encoding="utf-8")
    return result


def _n(value) -> str:
    return "not read" if value is None else str(value)


def render(result: dict) -> str:
    """The markdown comparison: one table of grouped against alone, then the cuts."""
    g, a, shots = result["grouped"], result["alone"], result["shots"]
    gc, ac = g["cost"], a["cost"]
    rows = [
        ("Identity flags, first shot (early)", g["identity"]["early"], a["identity"]["early"]),
        ("Identity flags, last shot (late)", g["identity"]["late"], a["identity"]["late"]),
    ] + [(f"Continuity flags: {c}", g["continuity"][c], a["continuity"][c]) for c in CONTINUITY] + [
        ("Group check: identity flags in the first piece", g["group_check"]["identity"]["early"], "n/a"),
        ("Group check: identity flags in the last piece", g["group_check"]["identity"]["late"], "n/a"),
    ] + [(f"Group check: continuity flags: {c}", g["group_check"]["continuity"][c], "n/a") for c in CONTINUITY] + [
        ("Cost (US$)", f"{gc['usd']:.3f}", f"{ac['usd']:.3f}"),
        ("Calls", gc["calls"], ac["calls"]),
        ("Retakes", gc["retakes"], ac["retakes"]),
        ("Cost of retakes (US$)", f"{gc['retake_usd']:.3f}", f"{ac['retake_usd']:.3f}"),
    ]
    out = [f"# {result['group']} {result['run']}: grouped against one by one", "",
           f"Shots: {', '.join(shots)}. A count of `not read` means its report is missing.", "",
           "| Measure | Grouped | Alone |", "|---|---|---|"]
    out += [f"| {name} | {_n(x) if not isinstance(x, str) else x} | {_n(y) if not isinstance(y, str) else y} |"
            for name, x, y in rows]
    out += ["", "## Cut error (found minus planned)", "", "| Cut | Planned (s) | Found (s) | Error (s) |", "|---|---|---|---|"]
    for c in g["cut_error_s"]:
        found = f"{c['found_s']:g}" if c["found"] else "no cut found"
        error = f"{c['error_s']:+g}" if c["error_s"] is not None else "n/a"
        out.append(f"| {c['between']} | {c['planned_s']:g} | {found} | {error} |")
    if not g["cut_error_s"]:
        out.append("| none | | | |")
    out += ["", "A shot made alone has no cut. Every number is one run: the decision rules in "
            "`grouped-takes-test.md` need at least 3 groups.", ""]
    return "\n".join(out)
