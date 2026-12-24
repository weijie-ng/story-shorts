"""Grouped takes: several consecutive shots made in one call, for a video model whose record says it can cut within a take.

A group is named by "group" on each member shot in 05_prompts/shots.json, plus an optional top-level "groups" object
(per group: "map", "attach", "setup"). This module holds the rules (hard errors and advice) and builds the group
prompt. Pure functions on the spec that `prompts._load` returns (variables resolved, `defaults` not yet merged).
Nothing here names a model: the limits and the family name come from the model record (video_models).

`prompts` imports this module; this module imports `prompts` only inside functions."""
import contextlib
import io
import re
from pathlib import Path

from story_shorts import characters, folders, image_names, look_light, shotfile, video_inputs
from story_shorts.project import ProjectError
from story_shorts.shotfile import Member
from story_shorts.variables import expand

SHARED_KEYS = ("style", "lighting", "location", "voice", "sound", "text")  # one text for the whole take when it reads the same in every shot
_NO_CUTS = re.compile(r"(?i)\bno (jump )?cuts?\b|one continuous (shot|take)")


def _shots(spec: dict) -> list:
    return [s for s in spec.get("shots", []) if isinstance(s, dict)]


def _merged(spec: dict, raw: dict) -> dict:
    defaults = spec.get("defaults") if isinstance(spec.get("defaults"), dict) else {}
    return {**defaults, **raw}


def _secs(shot: dict) -> int:
    m = re.fullmatch(r"(\d+)s", shot.get("dur") or "") if isinstance(shot.get("dur"), str) else None
    return int(m.group(1)) if m else 0


def group_ids(spec: dict) -> list:
    """The group ids in first-seen order."""
    out = []
    for raw in _shots(spec):
        gid = _merged(spec, raw).get("group")
        if isinstance(gid, str) and gid and gid not in out:
            out.append(gid)
    return out


def members_of(spec: dict, gid: str) -> list:
    """{**defaults, **shot} for each member of group `gid`, in shots.json order."""
    return [_merged(spec, raw) for raw in _shots(spec) if _merged(spec, raw).get("group") == gid]


def _group_def(spec: dict, gid: str) -> dict:
    groups = spec.get("groups")
    one = groups.get(gid) if isinstance(groups, dict) else None
    return one if isinstance(one, dict) else {}


def _starts_from_frame(members: list) -> bool:
    """A group starts from a frame when its first shot has a start frame or a chain."""
    first = members[0]
    return bool(first.get("chain") or first.get("frames"))


def _end_frame(members: list) -> "str | None":
    """A frame group's end frame: the last shot's, if it has one."""
    frames = members[-1].get("frames")
    return frames[1] if isinstance(frames, list) and len(frames) >= 2 else None


def _limit(members: list, caps) -> tuple:
    """(longest take in seconds, whether that limit is the start-and-end-frame one)."""
    both = _starts_from_frame(members) and _end_frame(members) is not None
    return (caps.max_two_frames_s if both else caps.max_s), both


def check_structure(spec: dict, caps) -> None:
    """The hard limits (E1-E6): a ProjectError, before anything is written, for a group the model cannot make."""
    ids = group_ids(spec)
    order = [s.get("id") for s in _shots(spec)]
    for gid in ids:
        members = members_of(spec, gid)
        names = [m["id"] for m in members]
        if not caps.cuts_in_take:  # E1
            raise ProjectError(f'{gid}: {caps.family} cannot cut within a take, so its shots cannot share a call. Take '
                               f'"group" out of {folders.PROMPTS}/shots.json (one take per shot), then run story-shorts prompts')
        if len(members) < 2:  # E5
            raise ProjectError(f"{gid} has one shot; a group needs two or more (remove \"group\" or add a shot)")
        at = [order.index(n) for n in names]
        for a, b in zip(at, at[1:]):  # E2
            if b != a + 1:
                raise ProjectError(f"{gid}: {order[a]} and {order[b]} share a group but {order[a + 1]} sits between them; "
                                   "a group is a run of consecutive shots")
        for m in members:  # E3
            if m.get("route", "blender") != "frames":
                kind, why = (("driver", "an edit of its driver video") if m.get("route") == "driver"
                             else ("Blender", "a restyle of its clay"))
                raise ProjectError(f'{gid}: {m["id"]} is a {kind} shot; only "frames" shots can share a call '
                                   f"(a {kind} shot is {why})")
        total = sum(_secs(m) for m in members)  # E4
        limit, both = _limit(members, caps)
        if total > limit:
            with_ = " with a start and an end frame" if both else ""
            raise ProjectError(f"{gid} runs {total} s, but a take{with_} runs at most {limit} s: split the group")
    groups = spec.get("groups")
    for gid in (groups if isinstance(groups, dict) else {}):  # E6
        if gid not in ids:
            raise ProjectError(f"groups.{gid} in shots.json names a group no shot is in")


def plan(spec: dict, gid: str, members: "list | None" = None) -> list:
    """The whole-second window of each member in the call: [Member(id, dur, start, end)]."""
    out, at = [], 0
    for m in (members if members is not None else members_of(spec, gid)):
        out.append(Member(m["id"], _secs(m), at, at + _secs(m)))
        at += _secs(m)
    return out


def _text(spec: dict, shot: dict, key: str) -> str:
    value = shot.get(key)
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", expand(value, spec["variables"])).strip()


def group_attach(spec: dict, gid: str) -> list:
    """The reference names (under 02_references/, no .png) a reference group sends: its "attach", else the union of the
    members' lists in first-seen order, characters first."""
    listed = _group_def(spec, gid).get("attach")
    if isinstance(listed, list):
        names = [n for n in listed if isinstance(n, str)]
    else:
        names = []
        for m in members_of(spec, gid):
            for n in m.get("attach") or []:
                if n not in names:
                    names.append(n)
    return sorted(names, key=lambda n: "/characters/" not in "/" + n.replace("\\", "/"))  # stable: characters first


def _cuts_text(windows: list) -> str:
    cuts = [f"{w.end} s" for w in windows[:-1]]
    if len(cuts) == 1:
        return f"a hard cut at {cuts[0]}"
    return f"hard cuts at {', '.join(cuts[:-1])} and {cuts[-1]}"


def build_prompt(root, spec: dict, gid: str, members: "list | None" = None) -> str:
    """The group prompt: one take, with each shot as a time range.

    A field that reads the same in every shot (style, lighting, location, voice, sound, text) is written once at the
    top; a field that differs is written inside each shot's range. "camera" and "action" are always per shot.
    `members` lets a lone retake pass one shot of the group (it then reads as one take with one range)."""
    from story_shorts.prompts import PROMPT_FIELDS

    chosen = members if members is not None else members_of(spec, gid)
    full = members_of(spec, gid)
    windows = plan(spec, gid, chosen)
    texts = [{key: _text(spec, m, key) for key, _label in PROMPT_FIELDS} for m in chosen]
    for m, t in zip(chosen, texts):
        left = [x for v in t.values() for x in re.findall(r"\{[A-Z_]+\}", v)]
        if left:
            raise ProjectError(f"{gid}: unknown variable(s) {' '.join(dict.fromkeys(left))} in {m['id']}")
    shared = {key for key in SHARED_KEYS if all(t[key] == texts[0][key] for t in texts) and texts[0][key]}
    labels = dict(PROMPT_FIELDS)
    total = windows[-1].end
    if len(chosen) == 1:
        lines = [f"ONE TAKE: {total} s, one shot."]
    else:
        lines = [f"ONE TAKE: {total} s, {len(chosen)} shots, with {_cuts_text(windows)} and at no other time. "
                 "Each shot below is a time range."]
    for key in SHARED_KEYS[:3]:
        if key in shared:
            lines.append(f"{labels[key]}: {texts[0][key]}")
    group = _group_def(spec, gid)
    with_refs = members is not None or not (full and _starts_from_frame(full))
    for key, label in (("map", "REFERENCES"), ("setup", "SETUP")):
        if key == "map" and not with_refs:
            continue
        text = group.get(key)
        text = re.sub(r"\s+", " ", expand(text, spec["variables"])).strip() if isinstance(text, str) else ""
        left = re.findall(r"\{[A-Z_]+\}", text)
        if left:
            raise ProjectError(f"{gid}: unknown variable(s) {' '.join(dict.fromkeys(left))} in groups.{gid}.{key}")
        if text:
            lines.append(f"{label}: {text}")
    for key in SHARED_KEYS[3:]:
        if key in shared:
            lines.append(f"{labels[key]}: {texts[0][key]}")
    for w, t in zip(windows, texts):
        body = " ".join(f"{label}: {t[key]}" for key, label in PROMPT_FIELDS if key not in shared and t[key])
        lines.append(f"{w.start}-{w.end}s: {body}")
    return "\n".join(lines)


def load_spec(root) -> dict:
    """05_prompts/shots.json as `prompts._load` reads it."""
    from story_shorts import prompts

    return prompts._load(Path(root), Path(prompts.SHOTS_FILE))


def planned_place_change(root, spec: dict, a_id: str, b_id: str) -> bool:
    """Does the colour script plan a change of place between two shots?"""
    row = look_light.colour_change(root, spec, a_id, b_id)
    return row is not None and row.reason == "place"


def group_of(root, sid: str) -> "str | None":
    """The group shot `sid` is in, from shots.json; None for an ungrouped shot and on any error."""
    try:
        gid = look_light.merged(look_light.read_spec(root), sid).get("group")
    except Exception:
        return None
    return gid if isinstance(gid, str) and re.fullmatch(shotfile.GROUP_ID, gid) else None


def check_group_now(root, gid: str, caps) -> None:
    """For `shot G01`: the hard limits, then whether 05_prompts/G01.md still matches shots.json."""
    spec = load_spec(root)
    if gid not in group_ids(spec):
        raise ProjectError(f"{gid} is not a group in {folders.PROMPTS}/shots.json")
    check_structure(spec, caps)
    parsed = shotfile.parse_group(root, gid)
    same = [tuple(m) for m in plan(spec, gid)] == [tuple(m) for m in parsed.members]
    if not same or build_prompt(root, spec, gid) != parsed.prompt or not _inputs_match(spec, gid, parsed):
        raise ProjectError(f"{folders.PROMPTS}/{gid}.md is out of date (shots.json changed since it was built): "
                           "run story-shorts prompts")


def _chain_source(spec: dict, first: dict) -> "str | None":
    """The shot a chained group starts from: the shot before its first member in shots.json (None when not chained).
    A shot inserted between them changes it, so the group file is then out of date."""
    if not first.get("chain"):
        return None
    ids = [s.get("id") for s in spec["shots"] if isinstance(s, dict)]
    at = ids.index(first["id"]) if first["id"] in ids else 0
    return ids[at - 1] if at else None


def _inputs_match(spec: dict, gid: str, parsed) -> bool:
    """Does the group file still list what the group sends: its frames, or its references?"""
    members = members_of(spec, gid)
    first = members[0]
    if _starts_from_frame(members):
        end = _end_frame(members)
        frames = ([] if first.get("chain") else [f"{folders.FRAMES}/{first['frames'][0]}.png"])
        frames += [f"{folders.FRAMES}/{end}.png"] if end else []
        got = list(parsed.frames) if not first.get("chain") else ([parsed.chain_end] if parsed.chain_end else [])
        return (parsed.mode == "i2v" and got == frames and parsed.chain_from == _chain_source(spec, first)
                and not parsed.attach)
    attach = [f"{folders.REFERENCES}/{n}.png" for n in group_attach(spec, gid)]
    return parsed.mode == "r2v" and list(parsed.attach) == attach


def single_in_group(root, gid: str, sid: str) -> tuple:
    """(prompt, attach) for a lone retake of shot `sid` that sends the group's references: the group prompt for that one
    shot, and the group's reference paths relative to the project (with .png, as a prompt file lists them), never a
    location reference or an image made for review only (video_inputs)."""
    spec = load_spec(root)
    one = [m for m in members_of(spec, gid) if m["id"] == sid]
    if not one:
        raise ProjectError(f"{sid} is not in group {gid}")
    attach = [f"{folders.REFERENCES}/{n}.png" for n in video_inputs.split(group_attach(spec, gid))[0]]
    return build_prompt(root, spec, gid, members=one), attach


# --- advice (W1-W12): printed with the other prompt warnings, never an error ---

def _display(folder: Path) -> str:
    return characters._display_name(folder) or folder.name


def _in_attach(folder: Path, attach: list) -> bool:
    return any(f"/characters/{folder.name}/" in "/" + a.replace("\\", "/") for a in attach)


def _cast(root, spec: dict, sid: str) -> list:
    with contextlib.redirect_stdout(io.StringIO()):  # shot_characters prints its own notes
        return characters.shot_characters(Path(root), spec, sid)


def soft_warnings(root, spec: dict, caps) -> list:
    """The `warn  ...` lines for every group, in group order."""
    root, out = Path(root), []
    for gid in group_ids(spec):
        members = members_of(spec, gid)
        windows = {w.id: w for w in plan(spec, gid)}
        frame_group = _starts_from_frame(members)
        attach = group_attach(spec, gid)
        if caps.group_max_shots and len(members) > caps.group_max_shots:  # W1
            out.append(f"warn  {gid}: {len(members)} shots in one call; this model's record caps a group at "
                       f"{caps.group_max_shots} shots, and the cap is provisional (until the live test in "
                       "tests/live/test_group_takes.py sets it)")
        total = sum(w.dur for w in windows.values())
        if caps.group_max_s and total > caps.group_max_s:  # W1b
            out.append(f"warn  {gid}: {total} s in one call; this model's record has identity holding in the last shot "
                       f"of a group only up to {caps.group_max_s} s, and the length is provisional (until the live test in "
                       "tests/live/test_group_takes.py sets it)")
        for m in members:
            s = windows[m["id"]].dur
            if s < caps.group_min_shot_s:  # W2
                out.append(f"warn  {m['id']}: {s}s is under {caps.group_min_shot_s}s, the shortest shot to put in a "
                           f"group; a cut up to {caps.cut_tol_s:g}s off its plan is a large part of it")
        for a, b in zip(members, members[1:]):  # W3
            sa, sb = a.get("scene"), b.get("scene")
            if isinstance(sa, str) and isinstance(sb, str) and sa and sb and sa != sb \
                    and not planned_place_change(root, spec, a["id"], b["id"]):
                out.append(f"warn  {gid}: {a['id']} ({sa}) and {b['id']} ({sb}) are different scenes with no change of "
                           "place planned between them; keep a group in one scene, or plan the change in the colour script")
        appears = {}  # character folder -> the first member it appears in
        for m in members:
            text = " ".join(_text(spec, m, k) for k in ("camera", "action"))
            for folder in _cast(root, spec, m["id"]):
                appears.setdefault(folder, m["id"])
                if not characters.is_named(root, folder, text):  # W4
                    out.append(f"warn  {m['id']}: its text does not name {_display(folder)}, who appears in it; name each "
                               "character in each shot of a group (a face drifts after a cut when the shot does not "
                               "restate who is in it)")
        if frame_group:  # W5, W6
            later = [m["id"] for m in members[1:]]
            if attach or any(sid != members[0]["id"] for sid in appears.values()):
                out.append(f"warn  {gid}: starts from a frame, so it sends no references (the model takes frames or "
                           f"references, not both); {' and '.join(later)} rest on the words alone")
        else:
            for folder, sid in appears.items():
                if not _in_attach(folder, attach):
                    out.append(f"warn  {gid}: no reference image for {_display(folder)}, who appears in {sid}; only the "
                               "first shot can take a start frame, so a group relies on references for the cast")
            out += _map_warnings(spec, gid, len(attach), image_names.numbers)
        for m in members:
            sid, own = m["id"], " ".join(_text(spec, m, k) for k in ("camera", "action"))
            if m.get("solo"):  # W7
                out.append(f'warn  {sid}: marked "solo" but in group {gid}; shoot a hero beat, a hard effect or a likely '
                           "retake alone")
            if _NO_CUTS.search(own):  # W8
                out.append(f'warn  {sid}: says "one continuous shot" or "no cuts", which contradicts the cuts of group '
                           f"{gid}; leave it out of a shot in a group")
            if any(t.kept for t in shotfile.takes(root, sid)):  # W9
                out.append(f"warn  {sid}: already has a kept take; a group call makes new takes of all its shots (the "
                           "kept take stays until you pick another)")
            if image_names.NAME.search(_text(spec, m, "action")):  # W10
                out.append(f"warn  {sid}: its action holds a reference map; put it in groups.{gid}.map, where the group "
                           "prompt writes it once")
            out += _unused_inputs(m, members, frame_group, attach)  # W11
    named = set(group_ids(spec))  # W12
    for f in sorted((root / folders.PROMPTS).glob("G*.md")):
        if re.fullmatch(shotfile.GROUP_ID, f.stem) and f.stem not in named:
            out.append(f"warn  {folders.PROMPTS}/{f.name} is a group no shot names any more")
    return out


def _unused_inputs(m: dict, members: list, frame_group: bool, sent_refs: list) -> list:
    """W11: every input the member names that the group call does not send. A frame group sends the first shot's start
    frame (or the chain) and the last shot's end frame; a reference group sends no frame, and only the references in
    `sent_refs`. (A frame group sends no reference: the warning for the group says so once.)"""
    unused = []
    frames = m.get("frames")
    if isinstance(frames, list) and frames:
        first, last = m is members[0], m is members[-1]
        if not frame_group:
            unused = [f"its start frame ({frames[0]})"] + ([f"its end frame ({frames[1]})"] if len(frames) >= 2 else [])
        else:
            if not first or m.get("chain"):
                unused.append(f"its start frame ({frames[0]})")
            if len(frames) >= 2 and not last:
                unused.append(f"its end frame ({frames[1]})")
    why = []
    if unused:
        why.append("a group that starts from a frame sends only its first shot's start frame and its last shot's end frame"
                   if frame_group else "a group of references sends no frame")
    refs = [n for n in (m.get("attach") or []) if isinstance(n, str) and n not in sent_refs] if not frame_group else []
    if refs:
        unused += [f"its reference {n}" for n in refs]
        why.append("a group of references sends only the references in its attach list")
    if not unused:
        return []
    return [f"warn  {m['id']}: {' and '.join(unused)} {'is' if len(unused) == 1 else 'are'} not used; {'; '.join(why)}"]


def _map_warnings(spec: dict, gid: str, n: int, numbers) -> list:
    """W6: the reference map of a reference group says what each of the `n` attached images supplies."""
    if n < 1:
        return []
    group = _group_def(spec, gid)
    text = group.get("map")
    text = expand(text, spec["variables"]) if isinstance(text, str) else ""
    named = numbers(text)
    where = f"groups.{gid}.map"
    if not named:
        return [f'warn  {gid}: {n} reference image{"s" if n > 1 else ""} but {where} is empty; write one sentence per image ("Image 1 is Mira: '
                'her face and costume only"), in attach order']
    out = []
    above = [k for k in named if k > n]
    if above:
        out.append(f"warn  {gid}: {where} names {', '.join(f'Image {k}' for k in above)} but only {n} are attached")
    unnamed = [k for k in range(1, n + 1) if k not in named]
    if unnamed and n >= 2:
        out.append(f"warn  {gid}: {where} writes 'Image N' for {n - len(unnamed)} of {n} attached images (not for "
                   f"{', '.join(str(k) for k in unnamed)}); write one sentence per image, in attach order")
    return out
