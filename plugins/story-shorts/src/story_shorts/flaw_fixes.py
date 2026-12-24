"""The fix a flag kind suggests, from a declared table.

A flag kind is the `Flag.category` string any check writes. FIX_FOR_KIND gives every kind that can reach a kept take
its default fix (one of known_flaws.FIX_TYPES); NOT_A_TAKE_FLAW names the kinds that never do (a clay or frame
check's). A check that adds a kind declares it in one of the two: tests/test_flaw_fixes.py fails otherwise.

A suggestion is advisory: it is a starting point for the user, never a decision, and the fix typed with
`story-shorts flaw --fix` always wins. Each fix type also declares how its price is derived (FREE_FIXES, PAID_FIXES):
cost_of_fix prices it with the estimate functions the paid commands quote with, so the block and --dry-run agree.
This module only reads: nothing is sent and nothing is spent."""
from dataclasses import dataclass

from story_shorts import shotfile
from story_shorts.known_flaws import FIX_TYPES, take_seconds, video_s
from story_shorts.project import ProjectError, load_config

# a flaw this close to a take's head or tail can be trimmed off. Calibrated on one film's 9:16 reports: of 47 high jump
# flags, 4 lay within 0.5 s of an end and none between 0.25 s and 0.5 s (so 0.5 s drops nothing a smaller reach keeps),
# 36 were more than 1 s from either end; 83 of 85 frozen flags lay within 0.5 s of an end. A report with no measured
# length counts the tail by the free length fallback (known_flaws.take_seconds).
EDGE_REACH_S = 0.5
# cheapest first: a dearer fix also covers a cheaper one's flaw
TAKE_REPORT_KINDS = ("clips", "groups")  # the qc/<kind> folders whose reports carry a suggested fix
RANK = ("accept", "trim", "hand fix", "edit", "retake")


@dataclass(frozen=True)
class FixRule:
    fix: "str | None"  # the default fix; None: no suggestion, the reviewer chooses
    edge_trim: bool = False  # a flag within EDGE_REACH_S of the take's head or tail is a trim
    high: "str | None" = None  # the fix instead of `fix` when the flag is high
    trim_at: bool = False  # a flag with an `at` is a trim: the flaw is a stretch at that time that can be cut off


FIX_FOR_KIND: dict = {
    # what the model sees: an edit keeps the motion and changes the look, a change of what happens needs a retake
    "identity": FixRule("edit"), "anatomy": FixRule("edit"), "look": FixRule("edit"), "light": FixRule("edit"),
    "scale": FixRule("edit"), "prop_design": FixRule("edit"),
    "object_permanence": FixRule("retake"), "logic_physics": FixRule("retake"), "set_continuity": FixRule("retake"),
    "prompt": FixRule("retake"), "rules": FixRule("retake"), "position": FixRule("retake"),
    "screen_direction": FixRule("retake"), "other": FixRule(None),
    # what the free measures see
    "layout": FixRule("retake"), "timing": FixRule("retake"), "motion": FixRule("retake"),
    "shape": FixRule("retake"), "fps": FixRule("retake"), "length": FixRule("retake", trim_at=True),
    "frozen": FixRule("retake", edge_trim=True), "jump": FixRule("retake", edge_trim=True),
    "dissolve": FixRule("edit"), "pop": FixRule("edit"), "snap": FixRule("edit"), "tone": FixRule("edit"),
    "audio": FixRule("hand fix"),
    # what the local face checks see
    "likeness": FixRule("edit"), "lens_look": FixRule("retake", edge_trim=True),
    # what the cut review sees
    "sound": FixRule("hand fix"), "story": FixRule(None),
}

# Kinds that never reach a kept take: every clay check's, and the frame checks'.
NOT_A_TAKE_FLAW: frozenset = frozenset({
    "size", "facing", "same_grey", "travel", "reveal", "feet",  # clay_check.CHECKS
    "silhouette", "safe-zone", "shift",  # stand-in and frame checks (a frame is remade, so it is never a kept take)
    "prop_size",  # check-props compares a prop across every shot: its report is the film's, not a take's
})


def _get(flag, name):
    return flag.get(name) if isinstance(flag, dict) else getattr(flag, name, None)


def suggest_fix(flag, video_s: "float | None" = None) -> "str | None":
    """The fix a flag suggests (a Flag or a stored flag dict): 'accept' for a low flag, else its kind's fix, a trim
    when the kind is edge_trim and the flag lies within EDGE_REACH_S of the take's head or tail (`video_s` is the
    take's length; without it only the head counts). None for a kind with no suggestion or no row."""
    severity = _get(flag, "severity")
    if severity == "low":
        return "accept"
    rule = FIX_FOR_KIND.get(_get(flag, "category"))
    if rule is None:
        return None
    fix = rule.high if severity == "high" and rule.high else rule.fix
    at = _get(flag, "at")
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        if rule.trim_at and severity != "high":
            fix = "trim"
        elif rule.edge_trim and (at <= EDGE_REACH_S or (video_s is not None and video_s - at <= EDGE_REACH_S)):
            fix = "trim"
    return fix if fix in FIX_TYPES else None


def suggest_for_flags(flags, video_s: "float | None" = None) -> "str | None":
    """The fix for a whole take: the most demanding among its high flags (among all if none is high), since a dearer
    fix also covers a cheaper one's flaw. None when no flag in that set suggests one."""
    flags = [f for f in flags if isinstance(f, dict) or hasattr(f, "category")]
    pool = [f for f in flags if _get(f, "severity") == "high"] or flags
    got = [x for x in (suggest_fix(f, video_s) for f in pool) if x]
    return max(got, key=RANK.index) if got else None


def table_lines() -> list:
    """FIX_FOR_KIND as the markdown table of skills/reviewer/references/flaw-fixes.md (a test keeps the two equal)."""
    rows = ["| Kind | Suggested fix |", "|---|---|"]
    for kind, rule in FIX_FOR_KIND.items():
        text = rule.fix or "none: the reviewer chooses"
        if rule.high:
            text += f" (`{rule.high}` when high)"
        if rule.edge_trim:
            text += " (edge: `trim` near the head or tail)"
        if rule.trim_at:
            text += " (`trim` when the flag gives a time: the take runs long)"
        rows.append(f"| `{kind}` | {text} |")
    return rows


# How each fix type is priced: no paid call, or the estimate a paid command quotes (a function below). A new fix type
# joins one of the two; tests/test_flaw_fixes.py fails when a type is in neither.
FREE_FIXES = ("trim", "hand fix", "accept")
FREE_TEXT = "free, no paid call"


def _take_seconds(report, row, shot) -> float:
    """The length of the clip an edit sends, read for free (known_flaws.take_seconds): never the cut trim of the cut,
    which is a cut point. It is the length `edit --dry-run` reads from the file."""
    return take_seconds(report, row.notes if row is not None else "", shot.duration)


def _edit_cost(root, cfg, shot, row, report) -> str:
    from story_shorts import edit

    seconds = _take_seconds(report, row, shot)
    plan = edit.edit_plan(cfg, seconds, None, row.res if row is not None else None)
    if plan.problem:
        return f"cost not worked out: {plan.problem}"
    return f"US${plan.usd:.2f} for {seconds:g} s at {plan.res}"


def _retake_cost(root, cfg, shot, row, report) -> str:
    from story_shorts import shot as shot_mod

    res = row.res if row is not None else None
    if res is None:
        raise ProjectError("the take has no row in its shot file")
    est = shot_mod.retake_estimate(root, cfg, shot, res)
    if shot.group:
        return (f"US${est.alone_usd:.2f} for this shot alone ({shot.duration} s at {res}), "
                f"US${est.group_usd:.2f} for the whole group again")
    return f"US${est.total:.2f} for {est.seconds:g} s at {res}, with its check-clip review"


PAID_FIXES: dict = {"edit": _edit_cost, "retake": _retake_cost}


def option_costs(root, cfg, fix, shot_id, take_id, report=None) -> list:
    """The other paid fixes of a take, each with its estimate ("edit US$0.30 for 3 s at 360p"), worked out like
    cost_of_fix: every paid route the user could choose has its price shown, not only the suggested one. A route that
    cannot be priced (an edit of a clip that is not whole seconds) is no option, so it is left out; the fix's own
    cost_of_fix says why when it is the one that fails."""
    costs = {other: cost_of_fix(root, cfg, other, shot_id, take_id, report) for other in PAID_FIXES if other != fix}
    return [f"{other} {cost}" for other, cost in costs.items() if cost.startswith("US$")]


def cost_of_fix(root, cfg, fix, shot_id, take_id, report=None) -> str:
    """The cost of a fix as one short phrase, worked out for free from the take's length, resolution and group.
    A free fix says so without reading anything. A cost that cannot be worked out is said with its reason; this
    never raises, so a missing file or setting cannot stop a cut, an export or a status. `cfg` may be None: it is
    then loaded, only when the fix is a paid one. Estimates, not quotes: --dry-run is the quote."""
    if fix in FREE_FIXES:
        return FREE_TEXT
    price = PAID_FIXES.get(fix)
    if price is None:
        return ""
    try:
        from story_shorts import shot as shot_mod

        cfg = cfg or load_config(root)
        shot = shot_mod.parse_shot(root, shot_id)
        row = next((t for t in shotfile.takes(root, shot_id) if t.take == take_id), None)
        return price(root, cfg, shot, row, report)
    except (ProjectError, OSError, KeyError, ValueError, TypeError, AttributeError) as e:
        return f"cost not worked out: {' '.join(str(e).split())[:100] or type(e).__name__}"
