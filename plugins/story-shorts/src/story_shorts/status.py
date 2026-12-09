"""`story-shorts status`: read production.md and say what to do next."""
import re
from collections.abc import Sequence
from dataclasses import dataclass

from story_shorts import __version__, approvals, clay, migrate, spend
from story_shorts.project import ProjectError, find_root, load_config

STAGES: list[tuple[int, str]] = [
    (0, "Setup"),
    (1, "Brief"),
    (2, "Look and voice lock"),
    (3, "Script"),
    (4, "Narration"),
    (5, "Shot list"),
    (6, "References"),
    (7, "Locations"),
    (8, "Stand-ins"),
    (9, "Blocking and clay"),
    (10, "Prompts"),
    (11, "Takes"),
    (12, "Rough cut"),
    (13, "Assemble and export"),
]
OLD_TABLE = ("production.md has the stage table of an older story-shorts. Ask the director to move it to the "
             'new stages (see "Older films" in the director skill).')
STATUSES = ("todo", "doing", "approved")
_HEADER = "| # | Stage | Location | Status | Date | Notes |"
_TABLE_ERROR = "production.md: could not read the stage table"


@dataclass
class StageRow:
    stage: int
    name: str
    location: str
    status: str
    date: str
    notes: str


@dataclass
class Production:
    version: str
    rows: list[StageRow]


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_production(text: str, *, check_status: bool = True) -> Production:
    """The stage table of production.md. `check_status=False` accepts any status word, so `doctor` can tell a
    table of the current stages with one bad word from a table of older stages."""
    lines = text.splitlines()
    header = next((i for i, ln in enumerate(lines) if ln.strip() == _HEADER), None)
    if header is None:
        raise ProjectError(_TABLE_ERROR)
    m = re.search(r"^Started with story-shorts (\S+?)\.?\s*$", text, re.M)
    version = m.group(1) if m else ""
    rows: list[StageRow] = []
    for ln in lines[header + 2:]:  # skip the |---| separator
        if not ln.strip().startswith("|"):
            break
        cells = _cells(ln)
        if len(cells) != 6:
            raise ProjectError(_TABLE_ERROR)
        try:
            stage = int(cells[0])
        except ValueError:
            raise ProjectError(_TABLE_ERROR) from None
        row = StageRow(stage, *cells[1:])
        if check_status and row.status not in STATUSES:
            raise ProjectError(
                f"production.md: stage {stage} {row.name} has unknown status "
                f"'{row.status}'; use one of: {', '.join(STATUSES)}"
            )
        rows.append(row)
    if not rows:
        raise ProjectError(_TABLE_ERROR)
    return Production(version, rows)


def current(prod: Production) -> StageRow | None:
    return next((r for r in prod.rows if r.status != "approved"), None)


def next_action(prod: Production) -> str:
    row = current(prod)
    if row is None:
        return "All stages approved."
    where = f" ({row.location})" if row.location else ""
    return f"Stage {row.stage} {row.name}{where}: {row.status}"


def table_matches(prod: Production) -> bool:
    """True when the row names (Location ignored) are the STAGES names in order; a stage may repeat per location."""
    names = [name for _, name in STAGES]
    seen: list[str] = []
    for row in prod.rows:
        if not seen or seen[-1] != row.name:
            seen.append(row.name)
    return seen == names


def format_status(title: str, prod: Production, stale_clay: Sequence[str] = (),
                  unapproved_frames: Sequence[str] = (), changed_frames: Sequence[str] = (),
                  needs_review: Sequence[str] = (), shape_lines: Sequence[str] = ()) -> list[str]:
    """Lines printed by `status`. `stale_clay`: shots whose clay changed after approval (clay.stale_clay).
    `unapproved_frames` have an image but no approval; `changed_frames` changed after their approval
    (approvals.frame_states). `needs_review`: one line per reason an approved clay or frame was built from
    something that changed since (clay.review_clay, approvals.frame_review). `shape_lines`: the wrong-shape rate of
    the film's Omni edit calls (shape_lines below)."""
    approved = sum(r.status == "approved" for r in prod.rows)
    lines = [f"Film: {title}", next_action(prod), f"Approved: {approved} of {len(prod.rows)} stages"]
    if stale_clay:
        lines.append(f"Stale clay: {', '.join(stale_clay)} (changed after approval; check it, then "
                     "story-shorts approve <shot>:clay)")
    if needs_review:
        lines.append("Needs review (built from something that changed since the approval; each line says what "
                     "to do):")
        lines += [f"  {r}" for r in needs_review]
    if unapproved_frames:
        lines.append(f"Unapproved frames: {', '.join(unapproved_frames)} (a take will not start from them; look at "
                     "each and, after the user's yes, story-shorts approve <id>)")
    if changed_frames:
        lines.append(f"Changed frames: {', '.join(changed_frames)} (changed after approval; check each, then "
                     "story-shorts approve <id>)")
    lines += shape_lines
    if not table_matches(prod):
        lines.append(OLD_TABLE)
    if prod.version != __version__:
        lines.append(f"This film started with story-shorts {prod.version}; installed is {__version__}.")
    return lines


def _edit_call(entry: dict) -> "tuple[bool | None, bool, str] | None":
    """(wrong shape or None when unreadable, portrait sentence sent, "restyle" or "edit") for a spend line of an Omni edit call that
    returned a video; None for any other line (checks, narration, images, billed lines with no video, frames
    takes, doctor probes). Rows written before the `task` key existed are read from their detail text, which
    `shot.shape_detail` writes: change both together."""
    if entry.get("task") == "edit":
        wrong = entry.get("wrong_shape")
        kind = "restyle" if entry.get("command") == "shot" else "edit"
        return (wrong if isinstance(wrong, bool) else None), entry.get("frame_sentence") is True, kind
    detail = entry.get("detail")
    if "task" in entry or not isinstance(detail, str) or detail.startswith("billed"):
        return None
    command = entry.get("command")
    if (command == "shot" and "clay restyle" in detail) or (command == "edit" and "edit of" in detail):
        kind = "restyle" if command == "shot" else "edit"
        if "video was unreadable" in detail:  # shape_detail wrote "wrong shape" for an unreadable video too
            return None, False, kind
        return "wrong shape" in detail, False, kind  # they predate the sentence
    return None


def _resolution(entry: dict) -> str:
    item = entry.get("item")
    last = item.rsplit("_", 1)[-1] if isinstance(item, str) else ""
    return last if re.fullmatch(r"\d+p", last) else "unknown resolution"


def _calls(n: int) -> str:
    return f"{n} Omni edit call" + ("" if n == 1 else "s")


def shape_lines(root) -> list[str]:
    """The wrong-shape rate of the film's Omni edit calls (clay restyles and `story-shorts edit`), from its spend
    log, one line per resolution, lowest first. Resolutions are never pooled: the 360p rate must not be diluted
    by 720p calls. Nothing when the log has no such call. Counts only: a film has too few calls for a verdict."""
    groups: dict[str, list[tuple[bool | None, bool, str]]] = {}
    for entry in spend.entries(root):
        call = _edit_call(entry)
        if call is not None:
            groups.setdefault(_resolution(entry), []).append(call)
    lines: list[str] = []
    for res in sorted(groups, key=lambda r: (not r[:-1].isdigit(), int(r[:-1]) if r[:-1].isdigit() else 0)):
        calls = groups[res]
        read = [c for c in calls if c[0] is not None]
        unread = len(calls) - len(read)
        wrong = sum(1 for w, _, _ in read if w)
        if not read:
            lines.append(f"Wrong shape at {res}: no readable video in {_calls(len(calls))}.")
        elif not wrong:
            lines.append(f"Wrong shape at {res}: none in {_calls(len(read))}.")
        else:
            lines.append(f"Wrong shape at {res}: {wrong} of {_calls(len(read))} ({round(100 * wrong / len(read))}%); "
                         "each one is billed and refused. Budget one retry per blender keeper.")
        # the sentence is judged on clay restyles only: a `story-shorts edit` never carries it
        restyles = [(w, sent) for w, sent, kind in read if kind == "restyle"]
        edits = [w for w, _, kind in read if kind == "edit"]
        if any(sent for _, sent in restyles):
            with_s = [w for w, sent in restyles if sent]
            without = [w for w, sent in restyles if not sent]
            lines.append(f"  With the portrait sentence: {sum(with_s)} of {len(with_s)}. "
                         + (f"Without it: {sum(without)} of {len(without)}." if without
                            else "Without it: none sent."))
        if edits and restyles:  # the two kinds fail at different rates, so they are never left pooled
            lines.append(f"  story-shorts edit: {sum(edits)} of {len(edits)}.")
        if unread and read:  # with nothing read, the first line already says so
            lines.append(f"  {unread} video{'' if unread == 1 else 's'} could not be read and "
                         f"{'is' if unread == 1 else 'are'} left out of the rate.")
    return lines


def register(sub) -> None:
    sub.add_parser("status", help="Show the film title, the next stage and progress.")


def _read_production(root) -> Production:
    path = root / "production.md"
    if not path.is_file():
        raise ProjectError("production.md not found")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ProjectError(f"production.md could not be read ({e})") from e
    return parse_production(text)


def _print_latest_cut_flaws(root) -> None:
    """The known flaws of the latest cut, with times from its edit list. Skipped quietly on any trouble."""
    try:
        from story_shorts.known_flaws import cut_flaw_lines, latest_cut

        cut = latest_cut(root)
        lines = cut_flaw_lines(root, cut)
    except Exception:  # advice only: never fail status over a bad edit list or flaws file
        return
    if lines:
        print(f"Latest cut: {cut.name}")
        for line in lines:
            print(line)


def run(args) -> int:
    root = find_root(layout=False)
    try:
        prod = _read_production(root)
    except ProjectError:
        # The folder names come first: a film on the 0.2 names is told to migrate whatever state production.md is
        # in (an unreadable file is then read again after the migration).
        problem = migrate.layout_problem(root)
        if not problem:
            raise
        print(problem)
        return 0
    unapproved, changed = approvals.frame_states(root)
    review = clay.review_clay(root) + approvals.frame_review(root)
    for line in format_status(load_config(root).title, prod, clay.stale_clay(root), unapproved, changed, review,
                              shape_lines(root)):
        print(line)
    problem = migrate.layout_report(root)
    if problem:
        print(problem)
    _print_latest_cut_flaws(root)
    return 0
