"""What the take review is told about a shot's plan, and how its answers about looks into the lens become flags.

A shot may declare who and what is where when it starts and ends (`state_in`, `state_out`, `state_reason`): the review
is told the planned exits, entries and hiding places, so a planned one is not reported as a thing vanishing while any
other still is. Every character, people and animals alike, is judged for a look into the lens with a time range, except
those `to_camera` names. `check_clip` asks; this module words the question and reads the answer. Free, no network."""
from story_shorts import continuity, flaw_fixes, look_light, shot_fields
from story_shorts.characters import meant_to_look
from story_shorts.project import ProjectError
from story_shorts.review import SEVERITIES, Flag

LENS = "lens_look"
SPACING_S = 0.5  # the review reads stills this far apart, so two readings of one look may miss each other by it


def _changes(start: dict, end: dict) -> list:
    """The changes the two states plan inside the shot: exits, entries, doors, light and room."""
    def gone(entity) -> bool:
        return entity is not None and entity.get("at") == "out"

    out = []
    before, after = start.get("entities", {}), end.get("entities", {})
    for who in {**before, **after}:
        a, b = before.get(who), after.get(who)
        if gone(b) and not gone(a):
            out.append(f"planned exit: {who} leaves the frame during the shot")
        elif gone(a) and b is not None and not gone(b):
            out.append(f"planned entry: {who} comes into the frame during the shot")
    for door, word in end.get("doors", {}).items():
        was = start.get("doors", {}).get(door)
        if was and was != word:
            out.append(f"door {door} goes from {was} to {word}")
    for key in ("light", "room"):
        if key in start and key in end and start[key] != end[key]:
            out.append(f"the {key} changes from {start[key]} to {end[key]}")
    return out


def plan_text(spec: dict, sid: str, notes: "list | None" = None) -> str:
    """The review prompt's DECLARED STATES paragraph; "" for a shot that declares no state (or a malformed one, which
    `story-shorts prompts` refuses: the check goes ahead without it and says so in `notes`)."""
    shot = look_light.merged(spec, sid)
    try:
        start, end = (shot_fields.parse_state(shot.get(key), f'{sid}: "{key}"') for key in ("state_in", "state_out"))
    except ProjectError as e:
        if notes is not None:
            notes.append(f"{e}: the review is not told the shot's states")
        return ""
    reason = shot.get("state_reason")
    if isinstance(reason, dict):
        reason = "; ".join(f"{key}: {text}" for key, text in reason.items())
    lines = [f"{label}: {'; '.join(continuity.describe(state))}"  # worded as the join sheet words it
             for label, state in (("At the start", start), ("At the end", end)) if state]
    lines += _changes(start, end)
    lines += [f"Planned difference from the previous shot: {reason}"] if reason else []
    if not lines:
        return ""
    return ("DECLARED STATES. The shot's plan says who and what is where.\n" + "\n".join(f"- {x}" for x in lines)
            + "\nA planned change is not a flaw when the clip shows it happening: an exit by an edge of the frame, through "
            "a door or behind something, an entry the same way. A character or prop may also be out of sight where its "
            "declared place or holder covers it (behind or inside something, in a hand). Report as object_permanence "
            "every other thing that appears or vanishes, and a planned one that happens another way: gone or appearing "
            "in place, with nothing in front of it.")


def categories(known: list, spec: dict, sid: str, route: str, edited: bool) -> list:
    """The categories of `known` that the review prompt names. "motion", "eyeline" and "collateral" go with the
    paragraph that explains them: motion on a route whose motion is blocked (elsewhere a retake either way, as for
    "prompt"), eyeline for a shot that declares one, collateral for an edited take."""
    asked = {"motion": route in flaw_fixes.BLOCKED_ROUTES, "eyeline": bool(look_light.merged(spec, sid).get("eyeline")),
             "collateral": edited}
    return [c for c in known if asked.get(c, True)]


def watch_text(spec: dict, sid: str, names=(), route: str = "frames") -> str:
    """The review prompt's paragraphs on looks into the lens, on motion (a blender or driver `route`) and, for a shot
    that declares one, on the eyeline. `names` are the ids of the characters known to be in the shot."""
    shot = look_light.merged(spec, sid)
    wanted = shot_fields.to_camera_ids(shot)
    if wanted is True:
        lens = "This shot's characters are meant to look at the camera: report no lens_look."
    else:
        ids = f" Name a character by its id where it is one of these: {', '.join(names)}." if names else ""
        lens = ("Check every character on its own, people and animals alike, for a look into the camera: face turned "
                "to the viewer with the eyes on the lens. Look hardest at the first and the last seconds of the clip. "
                'Report each stretch of each character as one issue with category lens_look, "who" the character, "t" '
                'the first still where it looks into the lens and "t_end" the last: high when it lasts about a second '
                "or more (two or more stills in a row) or a viewer would notice it, medium for a glance in a single "
                "still. A profile or a three-quarter view with the eyes elsewhere is not a look into the lens." + ids)
        if wanted:
            lens += f" {', '.join(sorted(wanted))}: meant to look at the camera, never report a lens_look for them."
    text = f"LOOK INTO THE LENS. {lens}"
    if route in flaw_fixes.BLOCKED_ROUTES:
        text += ("\n\nMOTION. Report as motion a character or prop that moves another way than the prompt asks (another "
                 "path or direction, another gait, a slide, a beat early or late). A physically impossible action stays "
                 "logic_physics.")
    if eyeline := shot.get("eyeline"):
        text += (f'\n\nEYELINES. The plan: "{eyeline}". Report as eyeline a character that for about a second or more '
                 "looks somewhere else than that; a look into the lens is lens_look.")
    return text


def _time(value) -> "float | None":
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _who(issue: dict) -> str:
    return " ".join(str(issue.get("who") or "").split()) or "a character"


def _range(issue: dict) -> tuple:
    """(start, end) of a timed issue that lasts; the end is the start when the reply gives no later one."""
    start, end = _time(issue.get("t")), _time(issue.get("t_end"))
    return start, None if start is None else max(start, end if end is not None else start)


def issue_flag(issue: dict) -> Flag:
    """The flag of one issue of a take review. A look into the lens says who and from when to when."""
    category, severity = str(issue.get("category", "other")), str(issue.get("severity", "low"))
    what = str(issue.get("what", ""))
    if category != LENS:
        return Flag(category, severity, what, _time(issue.get("t")))
    start, end = _range(issue)
    when = "" if start is None else f" at {start:g}s" if end == start else f" from {start:g}s to {end:g}s"
    who = _who(issue)
    return Flag(category, severity, f"{who} looks into the lens{when}: {what}", start, until=end,
                who=None if who == "a character" else who)


def same_look(a: dict, b: dict) -> bool:
    """Whether two flags (as a report stores them) report one look into the lens: times that touch, and no two
    different characters. A face the local check cannot name may be any of them."""
    if a.get("category") != LENS or b.get("category") != LENS or a.get("at") is None or b.get("at") is None:
        return False
    ends = [f["at"] if f.get("until") is None else f["until"] for f in (a, b)]
    if a["at"] > ends[1] + SPACING_S or b["at"] > ends[0] + SPACING_S:
        return False
    x, y = a.get("who"), b.get("who")
    return not x or not y or meant_to_look([x], y) or meant_to_look([y], x)


def one_flag_per_look(local: list, reviewed: list) -> list:
    """`local` without the looks into the lens that the take review reports too: each is written into its flag in
    `reviewed`, which then spans both readings and has the higher severity of the two. The local one's words are
    kept, so nothing either saw is lost."""
    out = []
    for flag in local:
        hit = next((r for r in reviewed if same_look(vars(flag), vars(r))), None)
        if hit is None:
            out.append(flag)
            continue
        end = max(f.at if f.until is None else f.until for f in (flag, hit))
        hit.at, hit.until = min(hit.at, flag.at), end
        hit.severity = min((flag.severity, hit.severity), key=lambda s: SEVERITIES.index(s) if s in SEVERITIES else 9)
        hit.who = hit.who or flag.who
        hit.text += f". The local face check reads it too: {flag.text}"
    return out


def drop_wanted_looks(spec: dict, sid: str, issues: list, notes: list) -> list:
    """`issues` without the looks into the lens of characters who are meant to look there (`to_camera`)."""
    wanted = shot_fields.to_camera_ids(look_light.merged(spec, sid))

    def is_wanted(issue) -> bool:
        return isinstance(issue, dict) and issue.get("category") == LENS and meant_to_look(wanted, _who(issue))

    kept = [i for i in issues if not is_wanted(i)]
    if len(kept) < len(issues):
        notes.append(f"{len(issues) - len(kept)} look(s) into the lens left out: the shot says they are meant "
                     '("to_camera")')
    return kept


def lens_looks(issues: list) -> list:
    """The report's "lens_looks": who looks into the lens and from when to when, for each lens_look issue."""
    return [{"who": _who(i), "from_s": _range(i)[0], "to_s": _range(i)[1], "severity": str(i.get("severity", "low"))}
            for i in issues if i.get("category") == LENS]
