"""The fix a flag kind suggests, from a declared table.

A flag kind is the `Flag.category` string any check writes. FIX_FOR_KIND gives every kind that can reach a kept take
its default fix (one of known_flaws.FIX_TYPES); NOT_A_TAKE_FLAW names the kinds that never do (a clay or frame
check's). A check that adds a kind declares it in one of the two: tests/test_flaw_fixes.py fails otherwise.

A suggestion is advisory: it is a starting point for the user, never a decision, and the fix typed with
`story-shorts flaw --fix` always wins. This module only reads: nothing is sent and nothing is spent."""
from dataclasses import dataclass

from story_shorts.known_flaws import FIX_TYPES

EDGE_REACH_S = 0.5  # a flaw this close to a take's head or tail can be trimmed off
# cheapest first: a dearer fix also covers a cheaper one's flaw
TAKE_REPORT_KINDS = ("clips", "groups")  # the qc/<kind> folders whose reports carry a suggested fix
RANK = ("accept", "trim", "hand fix", "edit", "retake")


@dataclass(frozen=True)
class FixRule:
    fix: "str | None"  # the default fix; None: no suggestion, the reviewer chooses
    edge_trim: bool = False  # a flag within EDGE_REACH_S of the take's head or tail is a trim
    high: "str | None" = None  # the fix instead of `fix` when the flag is high


FIX_FOR_KIND: dict = {
    # what the model sees: an edit keeps the motion and changes the look, a change of what happens needs a retake
    "identity": FixRule("edit"), "anatomy": FixRule("edit"), "look": FixRule("edit"), "light": FixRule("edit"),
    "scale": FixRule("edit"), "prop_design": FixRule("edit"),
    "object_permanence": FixRule("retake"), "logic_physics": FixRule("retake"), "set_continuity": FixRule("retake"),
    "prompt": FixRule("retake"), "rules": FixRule("retake"), "position": FixRule("retake"),
    "screen_direction": FixRule("retake"), "other": FixRule(None),
    # what the free measures see
    "layout": FixRule("retake"), "timing": FixRule("retake"), "motion": FixRule("retake"),
    "shape": FixRule("retake"), "length": FixRule("trim", high="retake"),
    "frozen": FixRule("retake", edge_trim=True), "jump": FixRule("retake", edge_trim=True),
    "dissolve": FixRule("edit"), "pop": FixRule("edit"), "snap": FixRule("edit"), "tone": FixRule("edit"),
    "audio": FixRule("hand fix"),
    # what the cut review sees
    "sound": FixRule("hand fix"), "story": FixRule(None),
}

# Kinds that never reach a kept take: every clay check's, and the frame checks'.
NOT_A_TAKE_FLAW: frozenset = frozenset({
    "size", "facing", "same_grey", "travel", "reveal", "feet",  # clay_check.CHECKS
    "silhouette", "safe-zone",  # stand-in and frame checks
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
    if rule.edge_trim and isinstance(at, (int, float)) and not isinstance(at, bool):
        if at <= EDGE_REACH_S or (video_s is not None and video_s - at <= EDGE_REACH_S):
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
        rows.append(f"| `{kind}` | {text} |")
    return rows
