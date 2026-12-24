"""An edit of a take compared with the clip it was made from, as part of that take's check.

A video edit redraws the whole clip, so it can add, lose or change things nobody asked for. `story-shorts edit` records
what it edited and what it asked (06_generations/_edits/<shot>_<take>.json); `check-clip` of that take then puts the
two side by side at the same moments, writes the sheet to qc/clips/<shot>_<take>_edit.png (free), and sends the same
pairs to the take's review, which lists what is new, missing or changed outside the asked change."""
import json
from pathlib import Path
from typing import NamedTuple

from story_shorts import folders, records
from story_shorts.approvals import _sha256
from story_shorts.check_cuts import label
from story_shorts.project import ProjectError
from story_shorts.review import imwrite, stills_at, video_seconds

RECORDS = f"{folders.GENERATIONS}/_edits"
PAIR_STEP_S = 1.0  # about a pair a second, the first and last frames among them
MAX_PAIRS = 8  # more costs tokens and dilutes the check


class Edit(NamedTuple):
    take: str  # the take that was edited; a label only for a clip given with --src
    source: Path
    asked: str


def _record_path(root, sid: str, take: str) -> Path:
    return Path(root) / RECORDS / f"{sid}_{take}.json"


def record(root, sid: str, take: str, clip: Path, source: Path, source_take: str, asked: str) -> None:
    """Note that take `take` (the file `clip`) is an edit of `source` asking for `asked`. The take is paid for and
    logged by now, so a record that cannot be written is a warning."""
    root = Path(root)
    name = source.relative_to(root).as_posix() if source.is_relative_to(root) else str(source)
    try:
        records.write_json(_record_path(root, sid, take),
                           {"sha256": _sha256(clip), "source": name, "source_take": source_take, "asked": asked})
    except (OSError, ProjectError) as e:  # ProjectError: the record's lock was not freed
        print(f"warn  {sid} {take}: the edit was not recorded ({e}), so check-clip will not compare it with its source")


def load(root, sid: str, take: str, clip: Path) -> "Edit | None":
    """What `clip`, take `take` of shot `sid`, was edited from; None for a take that is not a recorded edit (a record
    whose sha256 is another file's is of an earlier take that had the same number)."""
    try:
        data = json.loads(_record_path(root, sid, take).read_text(encoding="utf-8"))
        if data["sha256"] != _sha256(clip):
            return None
        return Edit(str(data["source_take"]), Path(root) / data["source"], str(data["asked"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def pairs(clip: Path, edit: Edit, sheet: Path) -> list:
    """(time, JPEG bytes) of the source (left) and the edit (right) at matching moments; `sheet` gets them all, one
    under the other. A source shorter than the edit shows its last frame for the rest."""
    import cv2
    import numpy as np

    end = max(video_seconds(clip) - 0.05, 0.0)
    count = min(MAX_PAIRS, max(2, int(end / PAIR_STEP_S) + 2))
    times = [round(end * i / (count - 1), 2) for i in range(count)]
    last = max(video_seconds(edit.source) - 0.05, 0.0)
    out, rows = [], []
    for (t, new), (_, old) in zip(stills_at(clip, times),
                                  stills_at(edit.source, [round(min(t, last), 2) for t in times])):
        new, old = (cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_COLOR) for d in (new, old))
        h, w = new.shape[:2]
        if old.shape[:2] != (h, w):
            old = cv2.resize(old, (w, h), interpolation=cv2.INTER_AREA)
        row = np.hstack([label(old, f"source {edit.take} {t:.2f}s"), np.zeros((h, 6, 3), np.uint8),
                         label(new, f"edit {t:.2f}s")])
        rows.append(row)
        out.append((t, cv2.imencode(".jpg", row, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()))
    sheet.parent.mkdir(parents=True, exist_ok=True)
    imwrite(sheet, np.vstack(rows))
    return out


def check(root, sid: str, take: str, clip: Path, qc: Path, extra: dict) -> tuple:
    """The free half of an edited take's comparison, for check-clip: (the Edit, the pairs for the review), and
    (None, []) for a take that is no recorded edit. The report's `extra` gets "edit" and a note; a comparison that
    cannot be made says why, and the rest of the check goes ahead."""
    edit = load(root, sid, take, clip)
    if edit is None:
        return None, []
    sheet = qc / f"{sid}_{take}_edit.png"
    try:
        found = pairs(clip, edit, sheet)
    except Exception as e:  # the source is gone or unreadable
        why = " ".join(str(e).split())[:100]
        extra["notes"].append(f"edit of {edit.take}: not compared with {edit.source.name}: {why}")
        return edit, []
    shown = sheet.relative_to(root).as_posix()
    extra["edit"] = {"source": edit.source.name, "asked": edit.asked, "sheet": shown}
    extra["notes"].append(f"edit of {edit.take}: {shown} (source left, this take right): look for anything new, missing "
                          "or changed outside the asked change")
    return edit, found


def legend(edit: Edit, t: float) -> str:
    return f"EDIT PAIR at {t:.2f}s: left the source ({edit.take}), right this edited clip at the same moment"


def prompt_text(edit: Edit) -> str:
    """The review prompt's paragraph on an edited take."""
    return ('EDIT CHECK. This clip is a video edit of an earlier clip. The edit asked only for this: '
            f'"{edit.asked}"\nIn each image labelled EDIT PAIR the left half is that source and the right half this '
            "clip. Compare them one by one and report every character, object or part of the set that is new, missing or "
            "changed (shape, colour, place, size or number) outside the asked change, each as an issue with category "
            'collateral whose "what" starts with "new:", "missing:" or "changed:". High when a viewer would notice it in '
            "the clip alone or beside the other shots, medium when it shows only side by side. The asked change itself, "
            "and differences of grain or compression, are not issues; a flaw the source already has is not collateral. "
            "If the asked change does not show, report that with category prompt.")
