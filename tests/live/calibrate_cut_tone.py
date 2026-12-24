"""Suggest limits for the look and light flags of `story-shorts check-cuts` from the director's labels.

This script spends no money and calls no API. It reads files only.

  story-shorts-python tests/live/calibrate_cut_tone.py <qc/cuts folder> labels.json

The qc/cuts folder holds one folder per checked cut, each with a report.json. labels.json says, for each cut
inside one scene, whether a viewer sees a jump the story did not plan, and of which kind:

  {"<cut name>": {"S04>S05": "light", "S05>S06": "look", "S06>S07": "ok"}}

"light" is a jump in brightness, "look" a jump in colour and "ok" no jump. Label a cut by what the viewer sees:
a cut with a jump of one kind is left out of the other measure, so brightness is set from the "light" and "ok"
cuts and colour from the "look" and "ok" cuts. A cut the report says is planned, or is between two scenes, is
skipped and listed, because check-cuts never flags it. The procedure is in tests/live/README.md."""
import json
import math
import sys
from pathlib import Path


def _dl(r: dict) -> float:
    return abs(float(r["dL"]))


def _chroma(r: dict) -> float:
    return math.hypot(float(r["da"]), float(r["db"]))


def _one(ok: list, mistake: list) -> dict:
    """The summary of one measure: the values, the highest ok, the lowest mistake and the suggested limit."""
    out = {"ok": [round(v, 1) for v in ok], "mistake": [round(v, 1) for v in mistake],
           "max_ok": round(max(ok), 1) if ok else None, "min_mistake": round(min(mistake), 1) if mistake else None,
           "limit": None}
    if not ok or not mistake:
        out["text"] = "no limit: needs at least one ok cut and one mistake cut"
    elif max(ok) < min(mistake):
        out["limit"] = round((max(ok) + min(mistake)) / 2, 1)
        out["text"] = f"limit {out['limit']:g}: the groups separate (highest ok {out['max_ok']:g}, lowest mistake {out['min_mistake']:g})"
    else:
        n_ok = sum(1 for v in ok if v >= min(mistake))
        n_mistake = sum(1 for v in mistake if v <= max(ok))
        out["text"] = (f"no clean limit: {n_ok} ok above {n_mistake} mistake (the groups overlap from "
                       f"{out['min_mistake']:g} to {out['max_ok']:g})")
    return out


def suggest(rows: list) -> dict:
    """rows: dicts with "dL", "da", "db" (the report.json numbers) and "label" ("ok", "light" or "look"). Returns
    {"light_dl": {...}, "look_chroma": {...}}. Brightness (abs(dL)) compares the "light" rows with the "ok" rows;
    colour (sqrt(da^2 + db^2)) compares the "look" rows with the "ok" rows. Each has the sorted values of both
    groups, "max_ok", "min_mistake", the suggested "limit" (the midpoint when the groups separate, else None) and a
    "text" that says so. Rows with another label are ignored."""
    ok = [r for r in rows if r.get("label") == "ok"]
    out = {}
    for name, label, measure in (("light_dl", "light", _dl), ("look_chroma", "look", _chroma)):
        bad = [r for r in rows if r.get("label") == label]
        out[name] = _one(sorted(measure(r) for r in ok), sorted(measure(r) for r in bad))
    return out


def collect(cuts_folder, labels: dict) -> tuple:
    """(rows, missing, skipped): a row for every labelled cut found in <cuts_folder>/<cut name>/report.json;
    `missing` lists the labelled cuts that no report holds; `skipped` lists the labelled cuts the report calls
    planned or not inside one scene, which check-cuts never flags, so they say nothing about a limit."""
    rows, missing, skipped = [], [], []
    for name, marks in labels.items():
        try:
            data = json.loads((Path(cuts_folder) / name / "report.json").read_text(encoding="utf-8"))
            by_cut = {c["cut"]: c for c in data["cuts"]}
        except (OSError, ValueError, KeyError, TypeError):
            missing += [f"{name}: {cut}" for cut in marks]
            continue
        for cut, label in marks.items():
            c = by_cut.get(cut)
            if c is None:
                missing.append(f"{name}: {cut}")
            elif c.get("planned_change") or c.get("same_scene") is False:
                skipped.append(f"{name}: {cut}")
            else:
                rows.append({"cut": f"{name}: {cut}", "dL": c["dL"], "da": c["da"], "db": c["db"], "label": label})
    return rows, missing, skipped


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    labels = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    rows, missing, skipped = collect(argv[0], labels)
    for m in missing:
        print(f"not found in the reports: {m}")
    for m in skipped:
        print(f"skipped, planned or between scenes: {m}")
    result = suggest(rows)
    print(f"{len(rows)} labelled cuts")
    for name, title, label in (("light_dl", "brightness, abs(dL) in L*", "light"),
                               ("look_chroma", "colour, sqrt(da^2 + db^2)", "look")):
        r = result[name]
        print(f"\n{title}\n  ok:    {r['ok']}\n  {label + ':':<6} {r['mistake']}\n  {r['text']}")
    print("\nNext: put the brightness limit in project.DEFAULT_CHECKS (light_step_medium) and the colour limit in "
          "look_light.py, drop 'provisional', and read the mistakes that no limit finds (see tests/live/README.md).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
