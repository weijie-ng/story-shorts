"""Suggest limits for the look and light flags of `story-shorts check-cuts` from the director's labels.

This script spends no money and calls no API. It reads files only.

  story-shorts-python tests/live/calibrate_cut_tone.py <qc/cuts folder> labels.json

The qc/cuts folder holds one folder per checked cut, each with a report.json. labels.json says, for each cut
inside one scene, whether a viewer sees a look or light jump that the story did not plan:

  {"<cut name>": {"S04>S05": "mistake", "S05>S06": "ok"}}

"mistake" is a jump the story did not plan. "ok" is no jump, or one the story planned. The procedure is in
tests/live/README.md."""
import json
import math
import sys
from pathlib import Path


def _values(rows: list, label: str) -> dict:
    """The abs(dL) and the chroma of every row with this label, sorted."""
    picked = [r for r in rows if r.get("label") == label]
    return {"light_dl": sorted(abs(float(r["dL"])) for r in picked),
            "look_chroma": sorted(math.hypot(float(r["da"]), float(r["db"])) for r in picked)}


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
    """rows: dicts with "dL", "da", "db" (the report.json numbers) and "label" ("ok" or "mistake"). Returns
    {"light_dl": {...}, "look_chroma": {...}} with, for each measure (abs(dL), and sqrt(da^2 + db^2)), the sorted
    values of each label, "max_ok", "min_mistake", the suggested "limit" (the midpoint when the groups separate,
    else None) and a "text" that says so. Rows with another label are ignored."""
    ok, mistake = _values(rows, "ok"), _values(rows, "mistake")
    return {name: _one(ok[name], mistake[name]) for name in ("light_dl", "look_chroma")}


def collect(cuts_folder, labels: dict) -> tuple:
    """(rows, missing): a row for every labelled cut found in <cuts_folder>/<cut name>/report.json; `missing` lists
    the labelled cuts that no report holds."""
    rows, missing = [], []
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
            else:
                rows.append({"cut": f"{name}: {cut}", "dL": c["dL"], "da": c["da"], "db": c["db"], "label": label})
    return rows, missing


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    labels = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    rows, missing = collect(argv[0], labels)
    for m in missing:
        print(f"not found in the reports: {m}")
    result = suggest(rows)
    print(f"{len(rows)} labelled cuts")
    for name, title in (("light_dl", "brightness, abs(dL) in L*"), ("look_chroma", "colour, sqrt(da^2 + db^2)")):
        r = result[name]
        print(f"\n{title}\n  ok:      {r['ok']}\n  mistake: {r['mistake']}\n  {r['text']}")
    print("\nNext: put the limits in look_light.py, drop 'provisional', and read the mistakes that no limit finds "
          "(see tests/live/README.md).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
