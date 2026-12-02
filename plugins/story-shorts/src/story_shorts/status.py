"""`story-shorts status`: read production.md and say what to do next."""
import re
from collections.abc import Sequence
from dataclasses import dataclass

from story_shorts import __version__, approvals, clay, migrate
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
                  needs_review: Sequence[str] = ()) -> list[str]:
    """Lines printed by `status`. `stale_clay`: shots whose clay changed after approval (clay.stale_clay).
    `unapproved_frames` have an image but no approval; `changed_frames` changed after their approval
    (approvals.frame_states). `needs_review`: one line per reason an approved clay or frame was built from
    something that changed since (clay.review_clay, approvals.frame_review)."""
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
    if not table_matches(prod):
        lines.append(OLD_TABLE)
    if prod.version != __version__:
        lines.append(f"This film started with story-shorts {prod.version}; installed is {__version__}.")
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
    for line in format_status(load_config(root).title, prod, clay.stale_clay(root), unapproved, changed, review):
        print(line)
    problem = migrate.layout_report(root)
    if problem:
        print(problem)
    _print_latest_cut_flaws(root)
    return 0
