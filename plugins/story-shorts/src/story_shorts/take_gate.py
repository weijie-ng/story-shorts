"""What a paid video call passes before any key is read or money is spent: `shot` (one shot, or a group's members)
calls `before_take` once, and so should any other command that pays for a take of a shot.

1. A blocking prompt finding (a negative or an over-long Omni prompt, see prompt_checks) refuses the call, unless
   --allow-prompt-warnings.
2. What the shot names is set against what is sent (attachments): every missing picture is warned about, and a locked
   prop with a hero image sent without one refuses the call, unless --allow-missing-refs (or --no-refs, which says
   itself that no reference goes).
3. While the animatic gate is not approved, or the film has changed since, it says so.

A dry run refuses nothing: it prints the table and says what a real run would refuse."""
import contextlib
import io
from pathlib import Path

from story_shorts import attachments, gates, look_light, prompt_checks, prompts
from story_shorts.project import ProjectError


def _refuse(text: str, dry_run: bool) -> None:
    if not dry_run:
        raise ProjectError(text)
    print(f"warn  a real run would be refused: {text}")


def _check_prompts(root: Path, sids: list, prompts_by_gid: dict, dry_run: bool, allow: bool) -> None:
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # its note about a missing variables file is `prompts`'s to say
            spec = prompts._load(root, Path(prompts.SHOTS_FILE))
    except ProjectError as e:
        print(f"warn  the prompt was not checked: {e}")
        return
    lines = prompt_checks.blocking(root, spec, sids, prompts_by_gid)
    if not lines:
        return
    if allow:
        for line in lines:
            print(line)
        print("note: sent anyway (--allow-prompt-warnings)")
        return
    _refuse("the prompt has blocking finding(s):\n" + "\n".join(lines) + "\nFix the text in "
            f"{prompts.SHOTS_FILE} and run `story-shorts prompts`, or pass --allow-prompt-warnings", dry_run)


def _check_refs(root: Path, label: str, sids: list, sent: list, takes_refs: bool, dry_run: bool, refs: bool,
                allow: bool) -> None:
    spec = look_light.read_spec(root)
    rows = {}
    for sid in sids:
        for row in attachments.shot_table(root, spec, sid, sent=sent, takes_refs=takes_refs):
            rows.setdefault((row.kind, row.name), row)
    rows = list(rows.values())
    out = attachments.lines(label, rows) if dry_run else []
    out += attachments.warnings(root, label, rows) + attachments.people_warnings(root, label, sent_refs(root, sent))
    for line in out:
        print(line)
    if refusal := attachments.refusal(label, rows):
        if allow or not refs:
            print(f"warn  {refusal}: sent anyway ({'--allow-missing-refs' if allow else '--no-refs'})")
        else:
            _refuse(refusal, dry_run)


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
