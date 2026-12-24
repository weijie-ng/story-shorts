"""`story-shorts status`: read production.md and say what to do next."""
import re
from collections.abc import Sequence
from dataclasses import dataclass

from story_shorts import (__version__, approvals, clay, conformance, film_facts, gates, migrate, model_table, outcomes,
                          paid_results, spend)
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
                  needs_review: Sequence[str] = (), spec_lines: Sequence[str] = ()) -> list[str]:
    """Lines printed by `status`. `stale_clay`: shots whose clay changed after approval (clay.stale_clay).
    `unapproved_frames` have an image but no approval; `changed_frames` changed after their approval
    (approvals.frame_states). `needs_review`: one line per reason an approved clay or frame was built from
    something that changed since (clay.review_clay, approvals.frame_review). `spec_lines`: how often the film's paid
    results were not what was asked for (spec_lines below), then the paid videos the film holds (paid_results)."""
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
    lines += spec_lines
    if not table_matches(prod):
        lines.append(OLD_TABLE)
    if prod.version != __version__:
        lines.append(f"This film started with story-shorts {prod.version}; installed is {__version__}.")
    return lines


def _result_call(entry: dict) -> "tuple[str, str, str, bool, list | None, bool, frozenset, str] | None":
    """(task, model, resolution, a driver take, what is off or None when unreadable, portrait sentence sent, the
    properties the call recorded as asked, a note on its pixel size: "unknown", "unverified" or "") for a spend line of a
    paid result checked by `conformance`; None for any other line (checks, narration, billed lines with no result,
    doctor probes, a row with a task and no "off", which nothing checked). Rows written before `task` existed are
    read from their detail text, which `conformance.Result.detail` writes: change both together."""
    task = entry.get("task")
    if task in conformance.TASKS and "off" in entry:  # a checked result always says what was off, even nothing
        off = entry.get("off")
        off = off if isinstance(off, list) and "unreadable" not in off else None
        asked = entry.get("asked")
        got = entry.get("got")
        got = got if isinstance(got, dict) else {}
        note = "unknown" if got.get("size_known") is False else "unverified" if got.get("size_unverified") else ""
        return task, str(entry.get("model") or "unknown model"), entry.get("res") or _resolution(entry), \
            entry.get("route") == "driver", off, entry.get("frame_sentence") is True, \
            _asked_props(asked if isinstance(asked, dict) else {}), note
    detail = entry.get("detail")
    if "task" in entry or not isinstance(detail, str) or detail.startswith("billed"):
        return None
    command = entry.get("command")
    if (command == "shot" and "clay restyle" in detail) or (command == "edit" and "edit of" in detail):
        task = "restyle" if command == "shot" else "edit"
        if "video was unreadable" in detail:  # the old detail wrote "wrong shape" for an unreadable video too
            return task, "unknown model", _resolution(entry), False, None, False, frozenset(), ""
        return task, "unknown model", _resolution(entry), False, ["shape"] if "wrong shape" in detail else [], False, \
            frozenset(["shape"]), ""
    return None


def _asked_props(asked: dict) -> frozenset:
    """The properties (keys of conformance.PROPS) a spend line recorded as asked: rows written before a property
    joined the table do not hold it, and cannot be counted toward its rate."""
    return frozenset(k for k, prop in conformance.PROPS.items() if prop.asked in asked)


def _resolution(entry: dict) -> str:
    item = entry.get("item")
    last = item.rsplit("_", 1)[-1] if isinstance(item, str) else ""
    return last if re.fullmatch(r"\d+p", last) else "unknown resolution"


def _calls(n: int) -> str:
    return f"{n} call" + ("" if n == 1 else "s")


FEW_CALLS = 20  # a pooled group with fewer readable calls than this says it is too few for a verdict
FILM_KEY = "_film"  # the key a pooled entry carries: which film it came from (off_spec sets it)


def spec_lines(root) -> list[str]:
    """How often the film's paid results were not what was asked for: spec_report over its own spend log."""
    return spec_report(spend.entries(root))


def spec_report(entries, *, pooled: bool = False) -> list[str]:
    """How often paid results were not what was asked for (the properties of conformance.PROPS), from spend entries: one
    line per task, model and resolution, never pooled across those (the 360p rate must not be diluted by 720p calls, nor a
    restyle's by an edit's). Nothing when there is no such call. Counts only: a film has too few calls for a verdict.
    `pooled`: the entries come from several films (each carries FILM_KEY). A line then also names how many films made its
    calls, a rerun (`retry` above 0) is counted on its own line so a chance-miss rate is not diluted by reruns, a group of
    fewer than FEW_CALLS readable calls says it is too few for a verdict, and a last line counts the rows with no task."""
    groups: dict[tuple, list] = {}
    films: dict[tuple, set] = {}
    old_rows = 0
    for entry in entries:
        call = _result_call(entry)
        if call is None:
            continue
        retry = entry.get("retry")
        rerun = pooled and isinstance(retry, int) and retry > 0
        key = (*call[:3], rerun, call[3])  # a driver take is its own line: its advice differs
        groups.setdefault(key, []).append(call[4:])
        films.setdefault(key, set()).add(entry.get(FILM_KEY))
        old_rows += entry.get("task") not in conformance.TASKS
    lines: list[str] = []
    for key in sorted(groups, key=lambda k: (conformance.TASKS.index(k[0]), k[2][:-1].isdigit() is False,
                                             int(k[2][:-1]) if k[2][:-1].isdigit() else 0, k[1], k[3], k[4])):
        task, model, res, rerun, driver = key
        calls = groups[key]
        read = [c for c in calls if c[0] is not None]
        label = f"Off spec, {'driver ' if driver else ''}{task} on {model} at {res}"
        if pooled:
            label += ", reruns" if rerun else ""
            label += f" ({len(films[key])} film{'' if len(films[key]) == 1 else 's'})"
        few = " Too few calls for a verdict." if pooled and len(read) < FEW_CALLS else ""
        if not read:
            lines.append(f"{label}: no readable result in {_calls(len(calls))}.")
            continue
        off = [c for c in read if c[0]]
        if not off:
            lines.append(f"{label}: none in {_calls(len(read))}." + few)
        else:
            kinds = ", ".join(f"{p.label} {sum(k in c[0] for c in read)}" for k, p in conformance.PROPS.items()
                              if any(k in c[0] for c in read))
            lines.append(f"{label}: {len(off)} of {_calls(len(read))} ({round(100 * len(off) / len(read))}%; {kinds})."
                         + "".join(" " + note for note in dict.fromkeys(
                             conformance.retry_note(task, k, driver) for k in conformance.PROPS
                             if any(k in c[0] for c in off))) + few)
        recorded: dict = {}  # how many read calls recorded each property, grouped by that count
        for k, p in conformance.PROPS.items():
            n = sum(k in c[2] for c in read)
            if p.newer and conformance.applies(task, k) and n < len(read):
                recorded.setdefault(n, []).append(p.label)
        for n, labels in sorted(recorded.items(), reverse=True):
            text = ", ".join(labels[:-1]) + " and " + labels[-1] if len(labels) > 1 else labels[0]
            lines.append(f"  {text[0].upper() + text[1:]} {'were' if len(labels) > 1 else 'was'} recorded on {n} of "
                         f"{_calls(len(read))}; earlier calls did not record {'them' if len(labels) > 1 else 'it'}.")
        if task == "restyle":  # the portrait sentence is judged on clay restyles only: nothing else carries it
            with_s = [c[0] for c in read if c[1]]
            without = [c[0] for c in read if not c[1]]
            if with_s:
                lines.append(f"  With the portrait sentence: {sum('shape' in o for o in with_s)} of {len(with_s)} "
                             f"wrong shape. " + (f"Without it: {sum('shape' in o for o in without)} of {len(without)}."
                                                 if without else "Without it: none sent."))
        for note, text in (("unknown", "had no pixel size to be judged against: the model's record lists none for this size and shape"),
                           ("unverified", "came back outside the record's unverified size list (noted, not judged)"
                                          + ("" if driver else
                                             f"; run {conformance.probe_command(task)} to measure the sizes"))):
            n = sum(c[3] == note for c in read)
            if n:
                lines.append(f"  {n} result{'' if n == 1 else 's'} {text}.")
        unread = len(calls) - len(read)
        if unread:  # with nothing read, the first line already says so
            lines.append(f"  {unread} result{'' if unread == 1 else 's'} could not be read and "
                         f"{'is' if unread == 1 else 'are'} left out of the rate.")
    if pooled and old_rows:
        lines.append(f"{_calls(old_rows)} had no task recorded (written before 0.10). They are read from their detail text "
                     f"and pooled under 'unknown model', which hides any difference between models.")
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


def model_lines(cfg) -> list:
    """The film's [models] names that have no record, in the words doctor uses; a "/" video name with no record says
    which models it can use. Advice only."""
    try:
        return model_table.unrecorded_notes(cfg.models)
    except model_table.UnknownModel as e:
        return [f"[models] video = {cfg.models['video']!r}: {e}"]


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
    cfg = load_config(root)
    for line in format_status(cfg.title, prod, clay.stale_clay(root), unapproved, changed, review,
                              spec_lines(root) + paid_results.lines(root)):
        print(line)
    for line in gates.lines(root):
        print(line)
    for line in outcomes.status_lines(root):
        print(line)
    if refusal := film_facts.route_refusal(root):
        print(f"Routes missing: {refusal}")
    for line in model_lines(cfg):
        print(line)
    problem = migrate.layout_report(root)
    if problem:
        print(problem)
    _print_latest_cut_flaws(root)
    return 0
