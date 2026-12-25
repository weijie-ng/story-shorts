"""What a paid video call passes before any key is read or money is spent. The refusals come in one order, so the one
said first is the one to settle first: `first_checks` (route reasons, then the stop after rejected results), then the
command's own approvals (frames, clay), then `before_take`. `shot` (one shot, or a group's members) calls all three,
and so should any other command that pays for a take of a shot; `edit`, which sends a take and its own instruction,
has the first only.

`before_take` reads the prompt findings from shots.json while the call sends the built 05_prompts file, so a file
that is behind shots.json is warned about first, and the words it holds are checked too. Then:

1. A blocking prompt finding (a negative or an over-long Omni prompt, see prompt_checks) refuses the call, unless
   --allow-prompt-warnings.
2. What the shot names, in shots.json or in the file, is set against what is sent (attachments): every missing
   picture is warned about, and a locked prop with a hero image sent without one refuses the call, unless
   --allow-missing-refs (or --no-refs, which says itself that no reference goes).
3. While the animatic gate is not approved, or the film has changed since, it says so.

A dry run refuses nothing here: it prints the table and says what a real run would refuse.

The stop after rejected results is checked long before the call, so a paid run holds `paying` around all of it: two runs
of one shot could else both pass the check before either has a result."""
import contextlib
import io
import re
from pathlib import Path

from story_shorts import (attachments, film_facts, folders, frame_sentence, gates, locks, look_light, outcomes,
                          prompt_checks, prompts, shotfile)
from story_shorts.project import ProjectError
from story_shorts.variables import expand


def refuse(text: str, dry_run: bool) -> None:
    """Refuse the call with `text` (ProjectError); a dry run only says that a real run would be refused."""
    if not dry_run:
        raise ProjectError(text)
    print(f"warn  a real run would be refused: {text}")


@contextlib.contextmanager
def paying(root, sids, dry_run: bool = False):
    """Held by the one command that pays for a take of `sids`, from the first check to the end of the call; a second one
    is refused at once. Every command takes a group's shots in the same order. A dry run pays for nothing and holds
    nothing; the system drops the locks of a process that dies."""
    with contextlib.ExitStack() as held:
        for sid in [] if dry_run else sorted(set(sids)):
            try:
                held.enter_context(locks.hold(Path(root) / locks.LOCK_DIR / f"paid-{sid}.lock", timeout=0))
            except ProjectError:
                raise ProjectError(f"{sid}: another story-shorts command is paying for a take of this shot. Nothing was "
                                   "sent. Wait for it to end.") from None
        yield


def first_checks(root, sids, dry_run: bool) -> None:
    """Refuse (ProjectError; a dry run only warns) a film that needs route reasons and lacks one, then a shot of
    `sids` rejected too often with no cause recorded (outcomes.guard, which also prints what it has cost so far)."""
    if refusal := film_facts.route_refusal(Path(root)):
        if not dry_run:
            raise ProjectError(refusal)
        print(f"warn  {refusal}")
    outcomes.guard(root, list(sids), dry_run)


def _sent_prompt(root: Path, sid: str) -> str:
    """The prompt in 05_prompts/<sid>.md; "" when there is no such file or it cannot be read."""
    try:
        return shotfile.parse_shot(root, sid).prompt
    except (ProjectError, OSError, ValueError):
        return ""


def _sent_fields(root: Path, sid: str) -> dict:
    """{field: text} of the labelled lines in the prompt of 05_prompts/<sid>.md."""
    keys = {label: key for key, label in prompts.PROMPT_FIELDS}
    out = {}
    for line in _sent_prompt(root, sid).split("\n"):
        label, found, text = line.partition(": ")
        if found and label in keys:
            out[keys[label]] = text
    return out


def _shot_now(spec: dict, sid: str) -> "dict | None":
    """Shot `sid` of `spec` with the defaults, or None."""
    raw = next((s for s in spec["shots"] if s["id"] == sid), None)
    return None if raw is None else {**spec.get("defaults", {}), **raw}


def _field_text(spec: dict, shot: dict, key: str) -> str:
    return re.sub(r"\s+", " ", expand(str(shot[key]), spec["variables"])).strip()


def _inputs_behind(root: Path, shot: dict, sid: str) -> list:
    """Of "dur", "attach" and "frames", those in which 05_prompts/<sid>.md differs from `shot`."""
    try:
        built = shotfile.parse_shot(root, sid)
    except (ProjectError, OSError, ValueError):
        return []
    frames = [f"{folders.FRAMES}/{n}.png" for n in shot.get("frames", [])[1 if shot.get("chain") else 0:]]
    said = {"dur": f"{built.duration}s", "attach": built.attach,
            "frames": built.frames or [f for f in [built.chain_end] if f]}
    now = {"dur": shot.get("dur"), "attach": [f"{folders.REFERENCES}/{n}.png" for n in shot.get("attach", [])],
           "frames": frames}
    return [key for key in now if now[key] != said[key]]


def _behind(root: Path, spec: dict, sid: str) -> list:
    """The fields in which 05_prompts/<sid>.md differs from what shots.json says now. `spec` is as
    prompts._load returns it."""
    shot = _shot_now(spec, sid)
    sent = _sent_prompt(root, sid).split("\n")
    if shot is None or sent == [""]:
        return []
    out = []
    for key, label in prompts.PROMPT_FIELDS:
        lines = [x for x in sent if x.startswith(f"{label}: ")]
        if key not in shot:
            if lines:
                out.append(key)
            continue
        text = _field_text(spec, shot, key)
        said = [f"{label}: {text}"]
        if key == "camera":  # a Blender camera line may end with the sentence `prompts` adds
            said.append(f"{label}: {frame_sentence.add_to_camera(text, '9:16')}")
        if not any(x in said for x in lines):
            out.append(key)
    return out + _inputs_behind(root, shot, sid)


def _sent_blocks(root: Path, spec: dict, sid: str) -> list:
    """The "block" lines of shot `sid` read with the words of 05_prompts/<sid>.md in place of shots.json's, less the
    ones shots.json's own words earn too (so a negative that the checks leave alone there is left alone here)."""
    shot = _shot_now(spec, sid)
    keys = [key for key, _label in prompts.PROMPT_FIELDS]
    now = {key: _field_text(spec, shot, key) for key in keys if key in shot}
    rest = {key: value for key, value in shot.items() if key not in keys}

    def lines(words: dict) -> list:
        one = {**spec, "defaults": {}, "shots": [{**rest, **words}]}
        return prompt_checks.blocking(root, one, [sid])

    known = lines(now)
    return [line for line in lines(_sent_fields(root, sid)) if line not in known]


def _check_prompts(root: Path, sids: list, prompts_by_gid: dict, dry_run: bool, allow: bool) -> None:
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # its note about a missing variables file is `prompts`'s to say
            spec = prompts._load(root, Path(prompts.SHOTS_FILE))
    except ProjectError as e:
        print(f"warn  the prompt was not checked: {e}")
        return
    stale = []
    for sid in sids:
        if fields := _behind(root, spec, sid):
            print(f"warn  {sid}: {folders.PROMPTS}/{sid}.md is behind {prompts.SHOTS_FILE} ({', '.join(fields)}), and "
                  "the file is what is sent; run `story-shorts prompts` first")
            stale += _sent_blocks(root, spec, sid)
    lines = prompt_checks.blocking(root, spec, sids, prompts_by_gid)
    lines += [line for line in stale if line not in lines]
    if not lines:
        return
    if allow:
        for line in lines:
            print(line)
        print("note: sent anyway (--allow-prompt-warnings)")
        return
    refuse("the prompt has blocking finding(s):\n" + "\n".join(lines) + "\nFix the text in "
            f"{prompts.SHOTS_FILE} and run `story-shorts prompts`, or pass --allow-prompt-warnings", dry_run)


def _check_refs(root: Path, label: str, sids: list, sent: list, takes_refs: bool, dry_run: bool, refs: bool,
                allow: bool) -> None:
    spec = look_light.read_spec(root)
    rows = {}
    for sid in sids:
        # the action as shots.json has it (None) and as the prompt file sends it, which may be behind
        for action in (None, _sent_fields(root, sid).get("action")):
            for row in attachments.shot_table(root, spec, sid, sent=sent, takes_refs=takes_refs, action=action,
                                              prompt=_sent_prompt(root, sid)):
                if row.refuses or (row.kind, row.name) not in rows:  # one refusal stands for the whole call
                    rows[row.kind, row.name] = row
    rows = list(rows.values())
    out = attachments.lines(label, rows) if dry_run else []
    refusal = attachments.refusal(label, rows)
    said = [r for r in rows if not (refusal and r.refuses)]  # the refusal names the others and says what to do
    out += attachments.warnings(root, label, said) + attachments.people_warnings(root, label, sent_refs(root, sent))
    for line in out:
        print(line)
    if refusal:
        if allow or not refs:
            print(f"warn  {refusal}: sent anyway ({'--allow-missing-refs' if allow else '--no-refs'})")
        else:
            refuse(refusal, dry_run)


def sent_refs(root: Path, sent: list) -> list:
    """The paths of `sent` that are under the film, as film-relative text."""
    return [Path(p).relative_to(root).as_posix() for p in sent if Path(p).is_relative_to(root)]


def animatic_warning(root) -> "str | None":
    """Why the sequence is not approved as it now stands, or None."""
    from story_shorts import animatic  # lazily: it pulls in the image libraries

    try:
        state = gates.gate_state(root, "animatic")
        if state == "approved" and not animatic.outdated(root):
            return None
    except (ProjectError, OSError, ValueError) as e:
        return f"warn  animatic gate: {e}"
    why = {"missing": "no animatic yet", "unapproved": "not approved yet",
           "stale": "a picture changed since the approval", "approved": "the film changed since the approval"}[state]
    return (f"warn  animatic gate: {why}. Before the paid takes, run `story-shorts animatic` (free), have the user "
            "watch the whole sequence and, after their yes, run `story-shorts approve animatic`")


def before_take(root, label: str, sids, sent, *, takes_refs: bool = True, dry_run: bool = False, refs: bool = True,
                group_prompt: "str | None" = None, allow_prompt_warnings: bool = False,
                allow_missing_refs: bool = False) -> None:
    """Refuse (ProjectError) or warn about the call for `label` (a shot, or a group whose shots are `sids` and whose
    prompt is `group_prompt`). `sent` are the image paths the call sends; `takes_refs` False says it can send no
    references (frames only)."""
    root = Path(root)
    sids = list(sids)
    _check_prompts(root, sids, {label: group_prompt} if group_prompt else {}, dry_run, allow_prompt_warnings)
    _check_refs(root, label, sids, list(sent), takes_refs, dry_run, refs, allow_missing_refs)
    if warning := animatic_warning(root):
        print(warning)
