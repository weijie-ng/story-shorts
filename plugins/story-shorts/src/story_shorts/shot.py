"""`story-shorts shot`: generate takes of one shot (05_prompts/<id>.md) on the configured video backend.
A group of shots (G01) is one call, made by group_take.py and split back into takes of its shots.

A Frames shot is generated from its start frames or its ingredients. A Blender shot (the default route) sends its
approved clay to the restyle model (an edit) with its character and prop references; each result is trimmed back to the clay's
real length, and the untrimmed result, as paid for, stays in 06_generations/_raw/. A driver shot's approved driver
render is edited by the driver model (driver_take.py)."""
import contextlib
import dataclasses
import json
import re
import shutil
from pathlib import Path
from typing import NamedTuple

from story_shorts import (approvals, check_clip, clay, conformance, driver_files, edit_compare, face_hooks, folders,
                          frame_sentence, media, outcomes, shot_fields, shotfile, spend, stored_requests, take_gate,
                          video_inputs, video_models)
from story_shorts.backends import openrouter
from story_shorts.backends import ROLES_R2V, VideoBackend, frame_roles, video_backend_for
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.props import described_in, prop_dirs, shot_props
from story_shorts.shotfile import GROUP_ID, RAW, SHOT_ID, append_take, next_take_id, parse_shot, wants_audio

VARIABLE = re.compile(r"\{[A-Z_]+\}")  # a {VARIABLE} that `story-shorts prompts` could not fill


def _rel(root: Path, path: Path) -> str:
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _plan(root: Path, shot, caps):
    """Check every input exists, before any key is read or call made.

    Returns (chain, files): `chain` is (previous shot, clip, take) for a chained start frame, else None;
    `files` are the input images after it (the whole list when there is no chain)."""
    sid = shot.id
    chain, files = None, []
    if shot.chain_from:
        source, named = shot_fields.take_source(root, shot.chain_from)  # an edit-only shot shows another's take
        clip, take = shotfile.named_take(root, source, named)
        if clip is None:
            what = (f"no {source} take is marked kept (✓) in {folders.PROMPTS}/{source}.md" if named is None
                    else f"{source} {named} is not a take on disk")
            raise ProjectError(f"{sid} is chained from {shot.chain_from}, but {what}")
        chain = (shot.chain_from, clip, take)
        files = [shot.chain_end] if shot.chain_end else []
    elif shot.mode == "i2v":
        files = list(shot.frames)
    else:
        files, _, review = video_inputs.split(shot.attach, keep_sets=True)  # review-only images are never sent
        if review:
            print(video_inputs.review_note(sid, review))
        sets = [n for n in files if video_inputs.is_set(n)]
        if sets and caps.set_ref_refusal:
            raise ProjectError(f"{sid}: {', '.join(sets)} is a set reference, {caps.set_ref_refusal}; take it out of the shot's "
                               f"\"attach\" in {folders.PROMPTS}/shots.json, then run `story-shorts prompts`")
        if len(files) > caps.max_images:
            raise ProjectError(f"{sid}: {len(files)} reference images on its **Attach:** line, but {caps.family} takes "
                               f"at most {caps.max_images}; cut the shot's \"attach\" in {folders.PROMPTS}/shots.json, then run "
                               "`story-shorts prompts`")
    if shot.mode == "i2v" and not chain and not files:
        raise ProjectError(f"{sid}: no input frames; refusing a call that would ignore the chain")
    if shot.mode == "r2v" and not files:
        raise ProjectError(f"{sid}: no reference images to send: name them in the shot's \"attach\" list in "
                           f"{folders.PROMPTS}/shots.json, then run `story-shorts prompts`")
    paths = [Path(root) / f for f in files]
    for p, name in zip(paths, files):
        if not p.is_file():
            raise ProjectError(f"{sid}: input image {name} not found at {p}; make it first "
                               "(`story-shorts frames` or `story-shorts refs`)")
    return chain, paths


def _check_frames_approved(root: Path, sid: str, files, allow_unapproved: bool) -> None:
    """Refuse, before any key is read or call made, a take from a frame that is not approved or was replaced after
    its approval (only frames that `frames.json` lists are judged). `allow_unapproved` prints a warning instead."""
    problems = approvals.frame_problems(root, files)
    if not problems:
        return
    what = "; ".join(f"{fid} ({rel}) is {why}" for fid, rel, why in problems)
    if allow_unapproved:
        print(f"warning: {sid} sends frames that are not approved: {what}")
        return
    review = ("; have the reviewer check a frame built from changed inputs against the change first, since the "
              "approval records what it was built from" if any(why.startswith("built from") for _, _, why in problems)
              else "")
    raise ProjectError(f"{sid} would send frames that are not approved: {what}. Look at each one and, after the "
                       f"user's yes, run `story-shorts approve <id>`{review} (--allow-unapproved goes on anyway, for "
                       "a film whose frames were made before this check)")


def approval_refusal(dry_run: bool, check, *args) -> "ProjectError | None":
    """`check(*args)`, an approval check. A real run is refused at once. A dry run gets the refusal back, to raise it
    once the gate after it has said what else a real run would refuse."""
    try:
        check(*args)
    except ProjectError as e:
        if not dry_run:
            raise
        return e
    return None


def _check_clay_review(root: Path, sid: str, allow_unapproved: bool) -> None:
    """Refuse, before any key is read or call made, a Blender shot whose approved clay was built from a rule or file
    that changed since (clay.clay_review). `allow_unapproved` prints a warning instead."""
    if clay.clay_state(root, sid) != "review":
        return
    what = "; ".join(clay.clay_review(root, sid))
    if allow_unapproved:
        print(f"warning: {sid}'s clay needs review: {what}")
        return
    if clay.blend_only_review(root, sid):
        raise ProjectError(f"{sid}'s clay was approved before its .blend or a build script changed: {what}. (--allow-unapproved goes "
                           "on anyway)")
    raise ProjectError(f"{sid}'s clay was approved before an input changed: {what}. Have the reviewer check the clay "
                       f"against the change and, after the user's yes, run `story-shorts approve {sid}:clay`, which "
                       "records the new inputs (--allow-unapproved goes on anyway)")


def _frame_refs(root: Path, shot, n_frames: int, caps) -> tuple:
    """The references a Frames shot sends after its frames: (paths, names left out for the cap).

    These are its Attach images, characters first. Set (location) references are left out: the frames already
    fix the set, and a set reference makes the model drift or dissolve toward its view. The frames count toward the
    cap of caps.max_images images. A missing file stops the shot, like a missing frame."""
    names, sets, review = video_inputs.split(shot.attach)
    if sets:
        print(f"note: {shot.id} never sends a set reference, so these are left out: " + ", ".join(sets))
    if review:
        print(video_inputs.review_note(shot.id, review))
    names = video_inputs.characters_first(names)
    paths = [Path(root) / n for n in names]
    for p, n in zip(paths, names):
        if not p.is_file():
            raise ProjectError(f"{shot.id}: reference image {n} not found at {p}; make it first "
                               "(`story-shorts refs`), or pass --no-refs to send no references")
    room = max(0, caps.max_images - n_frames)
    return paths[:room], names[room:]


def _chain_start(root: Path, sid: str, prev: str, clip: Path, take) -> Path:
    frames = Path(root) / folders.GENERATIONS / "_frames"
    frames.mkdir(parents=True, exist_ok=True)
    at = f"_at{take.trim:g}s" if take.trim is not None else ""
    return check_clip.chain_picture(root, prev, clip, take, frames / f"{sid}_start_from_{prev}_{take.take}{at}.png")


def next_free_take(root: Path, sid: str) -> str:
    """The next take id, past every row in the table and every clip file on disk, untrimmed restyles in _raw/
    included, and every id a running command holds (a paid clip is never overwritten)."""
    n = int(next_take_id(root, sid)[1:])
    gen = Path(root) / folders.GENERATIONS
    for p in [*gen.glob(f"{sid}_T*_*.mp4"), *(gen / RAW).glob(f"{sid}_T*_*.mp4")]:
        m = re.match(rf"{re.escape(sid)}_T(\d+)_", p.name)
        if m:
            n = max(n, int(m.group(1)) + 1)
    return f"T{max([n - 1, *shotfile.held_numbers(root, sid, 'T')]) + 1:02d}"


def free_take(root: Path, sid: str, wanted: "str | None" = None) -> str:
    """`wanted` (the id a job was sent for) while no row has it and no running command holds it; else the next free."""
    if (wanted and int(wanted[1:]) not in shotfile.held_numbers(root, sid, "T")
            and all(t.take != wanted for t in shotfile.takes(root, sid))):
        return wanted
    return next_free_take(root, sid)


def held_take(root: Path, sid: str, wanted: "str | None" = None):
    """The next free take id of `sid` (or `wanted`, while it is free), held until the block ends (see
    shotfile.held_id)."""
    return shotfile.held_id(root, shotfile.shot_path(root, sid), sid, lambda r, s: free_take(r, s, wanted))


def record_billed_failure(root, command: str, item: str, video, recover_hint: bool = True) -> None:
    """A call that was paid for but gave no video: the money is spent, so the spend log says so, and the
    command that recovers the video is printed. `item` is <shot>_<take>_<res>. `recover_hint=False` leaves the
    command out, for a call that is not a shot of the film (the doctor probe), which no command can recover."""
    billed = getattr(video, "billed", None)
    if billed:
        iid = getattr(video, "last_id", None)
        what = getattr(video, "billed_note", None) or "billed, no video"  # a backend may say how the sum is known
        spend.record(root, command, item, billed, f"{what}; interaction {iid}{shape_note(video)}" if iid
                     else f"{what}; no interaction id{shape_note(video)}",
                     extra={"no_video": True, "recoverable": bool(getattr(video, "recoverable", True)),
                            **stored_requests.spend_extra(video)})
        if iid and recover_hint and getattr(video, "recoverable", True):
            sid, res = item.split("_")[0], item.split("_")[-1]
            print(f"recover it later, with no new spend: story-shorts shot {sid} --recover {iid} --res {res}")


def id_note(video) -> str:
    """", id <interaction id>" for a take's notes, or "" when the backend gave none."""
    iid = getattr(video, "last_id", None)
    return f", id {iid}" if iid else ""


def shape_note(video) -> str:
    """", <request shape>" for a take's notes and the spend detail, or "" when the backend records none. It goes
    before the id note, and holds no "trim" or "head": shotfile.py parses the notes for those."""
    shape = getattr(video, "last_shape", "")
    return f", {shape}" if shape else ""


def keep_wrong_shape(root: Path, label: str, clip: Path, size: str, aspect: str) -> Path:
    """Move a wrong-shape video to _raw/ (so check-clip --all finds no clip without a row), say so, and return
    where it is. `label` is what the message starts with, e.g. "S04 T01"."""
    keep = Path(root) / folders.GENERATIONS / RAW / Path(clip).name
    if Path(clip).resolve() != keep.resolve():
        keep.parent.mkdir(parents=True, exist_ok=True)
        Path(clip).replace(keep)
    print(f"{label}: the video came back {size}, not the film's {aspect}; no take was logged. "
          f"It is kept at {_rel(Path(root), keep)}")
    return keep


RETRY_MAX = 2  # reruns of one call that --retry-shape allows


@dataclasses.dataclass
class Attempt:
    """One paid call of a retry loop: the take id it was made under, what it cost, and `size` (None when the shape
    is right; else what came back, as `Result.refused` says)."""
    tid: str
    cost: float
    size: "str | None"


def check_retry(retries: int, task: str) -> None:
    """Refuse `--retry-shape` before any call: out of range, or a task whose request sets the shape (so a miss means
    the request changed and a rerun would only pay again for the same fault). One rule for every command."""
    if not 0 <= retries <= RETRY_MAX:
        raise ProjectError(f"--retry-shape is 0 to {RETRY_MAX}, not {retries}")
    if retries and not conformance.can_retry(task):
        raise ProjectError(f"--retry-shape: {conformance.retry_refusal(task)}")


def retry_shape_loop(retries: int, label: str, call) -> "tuple[Attempt | None, int]":
    """Run `call(n)` (n = 0 for the first call, 1.. for reruns) until it comes back in the right shape, up to
    `retries` reruns. `call` does its own spend line and keeps a wrong-shape video; it returns an Attempt, or None
    when there was no video (stop at once: that is not a shape miss). A video that cannot be read is not a chance
    miss either (it may be a broken download), so it is not rerun. Returns the last attempt and how many reruns
    were made. The one implementation of the rule for every command that pays for such a call."""
    for n in range(retries + 1):
        attempt = call(n)
        if attempt is None or not attempt.size or attempt.size == "unreadable" or n == retries:
            return attempt, n
        print(f"{label} {attempt.tid}: wrong shape, rerunning (retry {n + 1} of {retries})", flush=True)
    raise AssertionError("unreachable")


def _check_take(root: Path, sid: str, tid: str) -> None:
    """Check a new take (check-clip). The take is paid for and kept: a failed check must not lose it or the rest."""
    try:
        check_clip.check_clip(root, sid, take=tid)
    except ProjectError as e:
        print(f"{sid} {tid}: check failed: {e}")


# ---------------------------------------------------------------- the Blender route

def _clay_lengths(root: Path, cfg, sid: str) -> tuple:
    """(real_s, padded_s) from the shot's clay.json: its real length and the whole seconds it was padded to.

    The length comes from the animation, so it is checked here against the clip lengths of the restyle model's
    record, before any estimate, call or recovery."""
    p = clay.clay_paths(root, sid)
    try:
        data = json.loads(p.json.read_text(encoding="utf-8"))
        real_s, padded_s = float(data["real_s"]), float(data["padded_s"])
    except (OSError, ValueError, KeyError, TypeError):
        real_s = padded_s = 0.0
    if not (padded_s.is_integer() and 0 < real_s <= padded_s):
        raise ProjectError(f"{_rel(root, p.json)} has no usable real_s and padded_s; "
                           f"run `story-shorts clay {sid}` again")
    rec = video_models.restyle_record(cfg)  # a clay goes to the restyle model
    if not rec.min_s <= padded_s <= rec.max_s:
        raise ProjectError(f"{sid}'s clay is {real_s:g}s (sent as {padded_s:g}s), but clips run "
                           f"{rec.min_s}-{rec.max_s} s: {'lengthen' if padded_s < rec.min_s else 'shorten'} the "
                           f"shot in Blender ({_rel(root, p.blend)}) and run `story-shorts clay {sid}` again")
    return real_s, int(padded_s)


def _approved_clay(root: Path, shot, cfg) -> tuple:
    """A Blender shot's refusals, before any key is read or call made; returns (ClayPaths, real_s, padded_s)."""
    sid = shot.id
    if cfg.backend == "gflow":  # Flow can't take a source video, whatever the state of the clay
        raise ProjectError(f'{sid} is a Blender shot: restyling clay needs the api backend. Set backend = "api", '
                           f'or give the shot "route": "frames" in {folders.PROMPTS}/shots.json, then run `story-shorts prompts`.')
    p = clay.clay_paths(root, sid)
    state = clay.clay_state(root, sid)
    if state == "missing":
        raise ProjectError(f"{sid} is a Blender shot with no clay yet: block it in {_rel(root, p.blend)}, render it "
                           f"with `story-shorts clay {sid}`, check the contact sheet and, after the user's yes, run "
                           f"`story-shorts approve {sid}:clay` (or give the shot \"route\": \"frames\" in "
                           f"{folders.PROMPTS}/shots.json, then run `story-shorts prompts`)")
    if state == "unapproved":
        raise ProjectError(f"{sid}'s clay is not approved: check {_rel(root, p.sheet)} against the camera plan and, "
                           f"after the user's yes, run `story-shorts approve {sid}:clay`")
    if state == "stale":
        raise ProjectError(f"{sid}'s clay changed after it was approved: check the new clay ({_rel(root, p.sheet)}) "
                           f"and, after the user's yes, run `story-shorts approve {sid}:clay`")
    real_s, padded_s = _clay_lengths(root, cfg, sid)
    return p, real_s, padded_s


def _dropped_prop_warnings(root: Path, shot, dropped: list, family: str) -> None:
    """After the cap note: a warning for each dropped image of a prop that the action names. Advice only. `family`
    is the word for the model the images were left out of."""
    named = {d.name for d in shot_props(root, shot)}
    folders_ = {d.name: d for d in prop_dirs(root)}
    for n in dropped:
        parts = n.replace("\\", "/").removeprefix(f"{folders.REFERENCES}/").split("/")
        if len(parts) < 3 or parts[0] != "props" or parts[1] not in named:
            continue
        name = f"props/{parts[1]}"
        if described_in(root, folders_[parts[1]], shot.prompt):
            print(f"warning: {shot.id} leaves out the image of {name}, which its action names; only its words "
                  f"reach {family}")
        else:
            print(f"warning: {shot.id} leaves out the image of {name}, which its action names but does not "
                  f"describe; {family} will draw it from the words alone. Put it earlier in \"attach\" (props are cut "
                  "last-listed first), drop a character sheet, or paste its description (see `story-shorts prompts`)")


def _ref_name(root: Path, path: Path) -> str:
    """A reference as a take's notes name it: its path under 02_references/, without .png."""
    return _rel(root, path).removeprefix(f"{folders.REFERENCES}/").removesuffix(".png")


def trim_back(root: Path, sid: str, tid: str, raw: Path, target: Path, real_s: float) -> None:
    """Cut a restyle or an edit back to its source's real length (a clay, a short take): the model gets it padded to
    whole seconds, and Omni has returned double length."""
    try:
        media.trim(raw, target, real_s)
    except ProjectError as e:
        raise ProjectError(f"{sid} {tid}: the result is saved at {_rel(root, raw)}, but trimming it to {real_s:g}s "
                           f"failed, so no take was logged: {e}") from None


class RetakeEstimate(NamedTuple):
    lines: list                 # (label, usd) as the dry run prints them
    total: float                # their sum: a take's generation (or restyle) and, with `check`, its review
    alone_usd: "float | None"   # a shot of a group: what it costs alone; else None
    group_usd: "float | None"   # a shot of a group: what the whole group costs again; else None
    seconds: float              # the length that is priced


def retake_estimate(root, cfg, shot, res, count=1, check=True, padded_s=None, retry_shape=0) -> RetakeEstimate:
    """What `count` takes of `shot` at `res` cost: the lines the dry run prints, which `story-shorts status` and the
    Known flaws block also quote, so no two numbers differ. A Blender shot is priced as a restyle-model edit of its approved
    clay's padded length (`padded_s`, else read from its clay.json), a driver shot as a driver-model edit of its driver
    render's length (the shot's own length before there is one); any other shot as a generation of its own length.
    A shot of a group also gets the group's numbers, from the same function that prints the retake choice.
    Free: a file read at most. Raises ProjectError for an unsupported resolution or a clay with no usable length."""
    sid = shot.id
    if shot.route == "blender":
        padded_s = padded_s if padded_s is not None else _clay_lengths(root, cfg, sid)[1]
        est, seconds = spend.estimate_edit(cfg, padded_s * count, res), padded_s
        lines = [(f"{sid} {res} clay restyle {padded_s}s x{count}", est)]
    elif shot.route == "driver":
        seconds = driver_files.seconds(root, sid) or shot.duration
        est = spend.estimate_edit(cfg, seconds * count, res, model=video_models.driver_record(cfg))
        lines = [(f"{sid} {res} driver take {seconds:g}s x{count}", est)]
    else:
        est, seconds = spend.estimate_video(cfg, shot.duration * count, res), shot.duration
        lines = [(f"{sid} {res} {shot.duration}s x{count}", est)]
    if retry_shape:  # the worst case, shown as part of the total: every take of the run misses, every time
        lines.append(spend.retry_line(lines[0][0].rsplit(" x", 1)[0], est / count, count * retry_shape))
    if check:  # check-clip reviews every new take
        lines.append((f"{sid} check-clip review x{count}", count * cfg.prices["review_call"]))
    alone = group = None
    if shot.group:
        from story_shorts import group_take

        got = group_take.group_estimate(root, cfg, shot, res)
        alone, group = got.alone_usd[sid], got.group_usd
    return RetakeEstimate(lines, sum(usd for _, usd in lines), alone, group, seconds)


def _restyle_clay(root: Path, shot, cfg, *, res, count, dry_run, check, video, refs, retry_shape=0,
                  allow_unapproved=False, allow=None) -> list:
    """Make `count` takes of a Blender shot: its approved clay restyled by the restyle model with the shot's character
    and prop references (never a set reference), each result trimmed to the clay's real length."""
    sid = shot.id
    rec = video_models.restyle_record(cfg)
    try:
        _check_clay_review(root, sid, allow_unapproved)
        p, real_s, padded_s = _approved_clay(root, shot, cfg)
    except ProjectError:
        if dry_run:  # the clay's refusal ends the quote, so what the gate would refuse is said first
            with contextlib.suppress(ProjectError):  # a missing reference must not hide the clay's refusal
                ref_paths = _frame_refs(root, shot, 0, rec)[0] if refs else []
                take_gate.before_take(root, sid, [sid], ref_paths, dry_run=True, refs=refs, **(allow or {}))
        raise
    if video_models.restyle_model(cfg) != cfg.models["video"]:  # the film's video model cannot restyle; a restyle runs on the model that can
        print(f"note: {sid} is a Blender shot: its clay restyle runs on {rec.family} ({video_models.restyle_model(cfg)}), "
              f"not on {cfg.models['video']}")
    estimate = retake_estimate(root, cfg, shot, res, count, check, padded_s, retry_shape)  # the model gets the padded clay; also rejects an unsupported res
    est = estimate.lines[0][1]
    ref_paths, dropped = _frame_refs(root, shot, 0, rec) if refs else ([], [])
    if refs and not ref_paths:
        print(f"warning: {sid} sends no reference images, so {rec.family} restyles the clay from the words alone and will "
              "drift off-model; add its characters' and props' references to its \"attach\" list in "
              f"{folders.PROMPTS}/shots.json (or pass --no-refs to silence this)")
    if dropped:
        print(f"note: {sid} sends at most {rec.max_images} reference images, so these are left out: "
              + ", ".join(dropped))
        _dropped_prop_warnings(root, shot, dropped, rec.family)
    if shot.duration != padded_s:
        print(f"note: {folders.PROMPTS}/{sid}.md says {shot.duration}s, but the clay is {real_s:g}s (sent as {padded_s}s); "
              "the take follows the clay")
    names = [p.mp4.name] + [f"ref {_ref_name(root, r)}" for r in ref_paths]
    print(f"{sid}: clay restyle, {real_s:g}s (sent as {padded_s}s), {res}, {count} take(s), "
          f"{len(shot.prompt.split())}-word prompt, inputs: {', '.join(names)}, backend: {cfg.backend}")
    if cfg.aspect == "9:16" and frame_sentence.PORTRAIT not in shot.prompt:  # sent as it is: it may be left out on purpose
        print(f"note: {sid}'s prompt has no portrait-frame sentence; run story-shorts prompts --only {sid} to add it "
              "(a 9:16 restyle has come back 640x360)")
    take_gate.before_take(root, sid, [sid], ref_paths, dry_run=dry_run, refs=refs, **(allow or {}))
    face_hooks.shot_warnings(root, [sid], refs=ref_paths)
    if dry_run:
        print(spend.format_estimate(estimate.lines, root, cfg))
        print("dry run: nothing sent")
        return []

    spend.check_worst_case(root, cfg, est * (1 + retry_shape), retry_shape)  # nothing is paid if the reruns could pass the cap
    media.require_ffmpeg()  # the length check, the trim and the clip check need it: stop before the paid call
    if video_models.input_seconds(video_models.restyle_record(cfg), p.mp4) != padded_s:  # a model that takes whole seconds only also raises when it isn't
        raise ProjectError(f"{_rel(root, p.mp4)} is not the {padded_s} s that {_rel(root, p.json)} records; "
                           f"run `story-shorts clay {sid}` again")
    video = video or video_backend_for(video_models.restyle_cfg(cfg), root)  # a missing key stops here, before any spend
    dest = root / folders.GENERATIONS
    (dest / RAW).mkdir(parents=True, exist_ok=True)
    ref_note = ", ".join(_ref_name(root, r) for r in ref_paths) or "none"
    made = []
    audio = wants_audio(root, sid)
    for i in range(count):
        def call(n, i=i):
            if i or n:
                outcomes.check_stop(root, [sid])
            with held_take(root, sid) as tid:  # a kept wrong-shape raw is counted, so a rerun gets a new id
                item = f"{sid}_{tid}_{res}"
                raw = dest / RAW / f"{item}.mp4"
                print(f"{sid} take {i + 1}: sending the clay to the {cfg.backend} backend (this can take a few minutes)",
                      flush=True)
                with spend.reserve(root, cfg, est / count, item):  # one call's share of the estimate
                    video_inputs.guard(root, ref_paths)
                    cost = video.edit(p.mp4, shot.prompt, res, raw, refs=ref_paths, audio=audio)
                    if cost is None:
                        record_billed_failure(root, "shot", item, video)
                        return None
                    result = conformance.check_video(raw, cfg.aspect, padded_s, audio=audio, task="restyle",
                                                     model=rec, res=res)  # the raw restyle, before the trim
                    # money first: the spend line is written before the trim and the take row, so nothing after the call loses it
                    spend.record(root, "shot", item, cost,
                                 result.detail(f"{cfg.backend}, clay restyle {padded_s}s{shape_note(video)}"),
                                 extra={**result.fields("restyle", video_models.restyle_model(cfg), res),
                                        "frame_sentence": frame_sentence.PORTRAIT in shot.prompt,
                                        "prompt_words": len(shot.prompt.split()), "retry": n,
                                        **stored_requests.spend_extra(video)})
            if result.refused:
                stored_requests.forget(root, cfg, video)
                keep_wrong_shape(root, f"{sid} {tid}", raw, result.refused, cfg.aspect)
            return Attempt(tid, cost, result.refused)

        got, used = retry_shape_loop(retry_shape, sid, call)
        if got is None:
            print(f"{sid} take {i + 1}: no video; stopping ({len(made)} of {count} take(s) made)")
            break
        tid, cost, size = got.tid, got.cost, got.size
        raw, target = dest / RAW / f"{sid}_{tid}_{res}.mp4", dest / f"{sid}_{tid}_{res}.mp4"
        if size:
            used_note = f"; {used} rerun(s) used" if retry_shape else ""
            print(f"{sid} take {i + 1}: wrong shape{used_note}; stopping ({len(made)} of {count} take(s) made)")
            break
        trim_back(root, sid, tid, raw, target, real_s)
        notes = (f"{cfg.backend} US${cost:.3f}, {video_models.restyle_model(cfg)}, {padded_s}s, clay restyle, refs {ref_note}, "
                 f"trim to {real_s:g}s{shape_note(video)}{id_note(video)}")
        append_take(root, sid, tid, res, notes)
        stored_requests.forget(root, cfg, video)
        made.append(tid)
        print(f"saved  {_rel(root, target)}  (US${cost:.3f}; trimmed to {real_s:g}s, untrimmed in {_rel(root, raw)})",
              flush=True)
        if check:
            _check_take(root, sid, tid)
    return made


# ---------------------------------------------------------------- shot

def retake_options(root, cfg, caps, shot, res) -> str:
    """The text for a shot of a group asked for on its own: both ways to retake it, with their costs."""
    from story_shorts import group_take

    return group_take.retake_options(root, cfg, caps, shot, res)


def _alone_sends_group_refs(root, shot) -> bool:
    """Would a lone retake of this member of a group go out with the group's references and map by default?

    Yes when the group's own call sends references and the member's own call would too, because it has no start frame
    or chain frame to send instead. Without the group's map its references would arrive unexplained."""
    from story_shorts import shotfile

    return shot.mode == "r2v" and not shot.chain_from and shotfile.parse_group(root, shot.group).mode == "r2v"


def _alone_has_own_start(shot) -> bool:
    """Does a lone retake of this member of a group start from the member's own start frame? Yes when its call is a
    frames call with no chain: a shot that is not chained and sends no references has frames to start from."""
    return shot.mode == "i2v" and not shot.chain_from


def _alone_in_group(root, shot, with_refs: bool) -> str:
    """Prepare a lone retake of a shot of a group (changes `shot` in place); returns the note for its row.

    A member whose call would send references, in a group whose call sends references, sends the group's references
    and map (as with `with_refs`). A member with its own start frame runs as a normal shot from it. Any other member
    starts from the chain frame of the piece before it. `with_refs` asks for the references anyway."""
    from story_shorts import grouping, shotfile

    gid, sid = shot.group, shot.id
    if with_refs or _alone_sends_group_refs(root, shot):
        shot.prompt, shot.attach = grouping.single_in_group(root, gid, sid)
        shot.mode, shot.frames, shot.chain_from = "r2v", [], None
        return f", retake of group {gid} with references"
    ids = [m.id for m in shotfile.parse_group(root, gid).members]
    i = ids.index(sid)
    if i and shot.chain_from != ids[i - 1] and not _alone_has_own_start(shot):
        raise ProjectError(f'{sid} is in group {gid} but is not chained from {ids[i - 1]}: set "chain": true on it in '
                           f"{folders.PROMPTS}/shots.json (a group call ignores it; a lone retake starts from the "
                           "piece before it), run story-shorts prompts, or use --with-refs")
    return f", retake of group {gid}"


def run_shot(root, sid, *, res=None, count=1, backend=None, dry_run=False, check=True,
             video: "VideoBackend | None" = None, refs=True, allow_unapproved=False, alone=False,
             with_refs=False, retry_shape=0, allow_prompt_warnings=False, allow_missing_refs=False, tunnel=False,
             source_url=None) -> list:
    """Make `count` takes of shot `sid`, one backend call each; returns the take ids made.

    A shot that belongs to a group is refused with both ways to retake it (and its costs) unless `alone` says to
    retake it as a single call: from the chain frame of the piece before it, or, with `with_refs`, from the
    group's references.

    A Blender shot (the default route) restyles its approved clay with the restyle model's edit, on the api backend only, and
    sends its character and prop references with it. A Frames shot on the Gemini API also sends its character and
    prop references after its frames. Flow's Frames mode can't take them, so the gflow backend never sends them.
    `refs=False` sends no references.
    Refused before any call: a Frames shot's frame that `frames.json` lists and that is not approved, changed after
    its approval, or was approved before an input it was built from changed (a character rule or a reference
    image); a Blender shot whose clay was approved before an input changed (a rule, a stand-in, the .blend or a
    build script). `allow_unapproved=True` only warns about all of these.

    `retry_shape` reruns a call that came back in the wrong shape, that many times, for a call whose request cannot
    set the shape (a restyle); refused for any other (see conformance.can_retry). The dry run quotes the worst case.

    A driver shot edits its approved driver render (driver_take.run_shot), which must be on a public URL for the job:
    `tunnel` opens one from this machine, `source_url` names one the user hosts.

    Stops at the first failed call (no row, no spend line for it). Each new take is checked (`check-clip`) unless `check` is False.
    One run of a shot pays at a time (take_gate.paying)."""
    with take_gate.paying(root, [sid], dry_run):
        return _run_shot(root, sid, res=res, count=count, backend=backend, dry_run=dry_run, check=check, video=video,
                         refs=refs, allow_unapproved=allow_unapproved, alone=alone, with_refs=with_refs,
                         retry_shape=retry_shape, allow_prompt_warnings=allow_prompt_warnings,
                         allow_missing_refs=allow_missing_refs, tunnel=tunnel, source_url=source_url)


def _run_shot(root, sid, *, res, count, backend, dry_run, check, video, refs, allow_unapproved, alone, with_refs,
              retry_shape, allow_prompt_warnings, allow_missing_refs, tunnel, source_url) -> list:
    root = Path(root)
    if count < 1:
        raise ProjectError("--count must be at least 1")
    cfg = load_config(root)
    if backend:
        cfg = dataclasses.replace(cfg, backend=backend)
    entry = shot_fields.shot_entry(root, sid)
    if shot_fields.is_edit_only(entry):
        raise ProjectError(f'{sid} is an edit-only shot (its "edit" has "from"): it is made from another shot\'s take, '
                           "so there is nothing to generate")
    shot = parse_shot(root, sid)
    planned = entry.get("route", "blender")  # what `prompts` would build the file for now
    if entry and shot.route != planned:  # everything below would answer for the route the shot has left
        raise ProjectError(f"{sid}: {folders.PROMPTS}/{sid}.md was built for the {shot.route} route, but "
                           f"{folders.PROMPTS}/shots.json now has the shot on the {planned} route: run "
                           "`story-shorts prompts` first")
    if (tunnel or source_url) and shot.route != "driver":
        raise ProjectError(f"{sid} is not a driver shot: --tunnel and --source-url host a driver video only")
    take_gate.first_checks(root, [sid], dry_run)
    caps = video_models.video_model_for(cfg, shot.route)  # a Blender shot is a restyle; also refuses gflow with a model that is not Omni
    res = res or caps.test_res
    if shot.route == "blender" and res not in caps.resolutions:
        raise ProjectError(f"{sid} is a Blender shot, which runs on {caps.family}, so its resolution is "
                           f"{' or '.join(caps.resolutions)}, not {res}")
    retake_note = ""
    check_retry(retry_shape, "frames" if shot.route == "frames" else "restyle")  # a group member is a frames call too
    if with_refs and not alone:
        raise ProjectError("--with-refs goes with --alone: it sends the group's references in a single-shot retake")
    if alone and not shot.group:
        raise ProjectError(f"{sid} is not in a group; --alone is for retaking one shot of a group")
    if shot.group and not alone:
        text = retake_options(root, cfg, caps, shot, res)
        if dry_run:
            print(text)
            return []
        raise ProjectError(text)
    if shot.group:
        retake_note = _alone_in_group(root, shot, with_refs)
    left = sorted(set(VARIABLE.findall(shot.prompt)))
    if left:
        raise ProjectError(f"{sid}'s prompt still holds {' '.join(left)}, which would reach {caps.family} as written: add the "
                           f"variable to {folders.REFERENCES}/refs.json (the art designer's), then run `story-shorts prompts`")
    if shot.route == "driver":
        from story_shorts import driver_take

        return driver_take.run_shot(root, shot, cfg, res=res, count=count, dry_run=dry_run, check=check, video=video,
                                    refs=refs, allow_unapproved=allow_unapproved, tunnel=tunnel,
                                    source_url=source_url, retry_shape=retry_shape,
                                    allow_prompt_warnings=allow_prompt_warnings,
                                    allow_missing_refs=allow_missing_refs)
    if shot.route == "blender":
        return _restyle_clay(root, shot, cfg, res=res, count=count, dry_run=dry_run, check=check, video=video,
                             refs=refs, retry_shape=retry_shape, allow_unapproved=allow_unapproved,
                             allow=dict(allow_prompt_warnings=allow_prompt_warnings,
                                        allow_missing_refs=allow_missing_refs))
    estimate = retake_estimate(root, cfg, shot, res, count, check)  # also rejects an unsupported res
    est = estimate.lines[0][1]
    chain, files = _plan(root, shot, caps)
    unapproved = approval_refusal(dry_run, _check_frames_approved, root, sid, files, allow_unapproved)

    n_frames = len(files) + (1 if chain else 0)
    top = caps.max_two_frames_s if shot.mode == "i2v" and n_frames == 2 else caps.max_s
    if not caps.min_s <= shot.duration <= top:
        two = "with a start and an end frame " if top < caps.max_s else ""
        raise ProjectError(f"{sid} is {shot.duration}s, but a clip {two}runs {caps.min_s}-{top} s: change its \"dur\" "
                           f"in {folders.PROMPTS}/shots.json, then run `story-shorts prompts`")
    ref_paths, dropped = [], []
    if shot.mode == "r2v":
        roles = ROLES_R2V
        if not caps.frames_with_refs:
            print(f'{sid}: reference order, as in "attach" (name them in the prompt as Image 1, Image 2, ...): '
                  + ", ".join(f"{i} {_ref_name(root, p)}" for i, p in enumerate(files, 1)))
    else:
        if cfg.backend == "gflow":
            if refs and shot.attach:
                print("note: Flow's Frames mode can't take reference images, so this shot's references are not "
                      "sent; use the api backend to send them")
        elif refs and not caps.frames_with_refs:  # frames win: HappyWan takes frames or references, not both
            if shot.attach:
                print(f"note: {sid} sends its frames only: {caps.family} takes frames or references, not both, so its "
                      f"{len(shot.attach)} reference image(s) are left out. Frames carry the look and the characters' "
                      "identity. If a character drifts in the take, send references instead: "
                      + (f"take \"chain\" and \"frames\" out of {folders.PROMPTS}/shots.json for this shot and set its "
                         f"\"mode\" to \"ING\" (it then no longer starts from the kept {shot.chain_from} take's last "
                         "frame), then run `story-shorts prompts`." if shot.chain_from else
                         f"take \"frames\" out of {folders.PROMPTS}/shots.json for this shot, then run "
                         "`story-shorts prompts`."))
        elif refs:
            ref_paths, dropped = _frame_refs(root, shot, n_frames, caps)
        if cfg.backend != "gflow" and refs and caps.frames_with_refs and not ref_paths and not dropped:
            print(f"warning: {sid} sends no reference images, so {caps.family} sees only the frame(s) and the words and "
                  "will exaggerate them; add its characters' and props' references to its \"attach\" list in "
                  f"{folders.PROMPTS}/shots.json (or pass --no-refs to silence this)")
        if dropped:
            print(f"note: {sid} sends at most {caps.max_images} images, so these references are left out: "
                  + ", ".join(dropped))
            _dropped_prop_warnings(root, shot, dropped, caps.family)
        roles = frame_roles(n_frames, len(ref_paths))
    names = ([f"last frame of kept {shot.chain_from} take"] if chain else []) + [p.name for p in files]
    names += [f"ref {_ref_name(root, p)}" for p in ref_paths]  # by path: two characters' sheets share a name
    print(f"{sid}: {shot.mode}, {shot.duration}s, {res}, {count} take(s), {len(shot.prompt.split())}-word prompt, "
          f"inputs: {', '.join(names)}, backend: {cfg.backend}")
    take_gate.before_take(root, sid, [sid], files + ref_paths, dry_run=dry_run, refs=refs,
                          takes_refs=shot.mode == "r2v" or (cfg.backend != "gflow" and caps.frames_with_refs),
                          allow_prompt_warnings=allow_prompt_warnings, allow_missing_refs=allow_missing_refs)
    refs_mode = shot.mode == "r2v"  # its files are references, not start and end frames
    face_hooks.shot_warnings(root, [sid], frames=[] if refs_mode else files, refs=files if refs_mode else ref_paths,
                             chain=chain)
    if unapproved:
        raise unapproved
    if dry_run:
        print(spend.format_estimate(estimate.lines, root, cfg))
        print("dry run: nothing sent")
        return []

    media.require_ffmpeg()  # the chain frame and the clip check need it: stop before the paid call, not after
    # the key is loaded here, by building the backend, before any frame is extracted: a missing key costs nothing
    video = video or video_backend_for(cfg, root)
    images = list(files)
    start_note = ""
    if chain:
        _, clip, take = chain
        start = _chain_start(root, sid, shot.chain_from, clip, take)
        images.insert(0, start)
        start_note = f", start from {shot.chain_from} {take.take}" + (f" at {take.trim:g}s" if take.trim is not None else "")

    images += ref_paths
    dest = Path(root) / folders.GENERATIONS
    dest.mkdir(parents=True, exist_ok=True)
    made = []
    audio = wants_audio(root, sid)
    for i in range(count):
        if i:
            outcomes.check_stop(root, [sid])
        with held_take(root, sid) as tid:
            target = dest / f"{sid}_{tid}_{res}.mp4"
            wait = (f"a {caps.family} take can take up to {openrouter.poll_timeout_s(shot.duration) // 60} minutes; "
                    "run it in the background" if caps.long_wait else "this can take a few minutes")
            print(f"{sid} take {i + 1}: sending to the {cfg.backend} backend ({wait})", flush=True)
            # one take's share of the estimate; Flow credits are logged as US$0, so they are outside the cap
            with spend.reserve(root, cfg, 0 if cfg.backend == "gflow" else est / count, f"{sid}_{tid}_{res}"):
                video_inputs.guard(root, images)
                cost = video.generate(shot.prompt, images, roles, res, shot.duration, target, audio=audio)
                if cost is None:
                    record_billed_failure(root, "shot", f"{sid}_{tid}_{res}", video)
                    print(f"{sid} take {i + 1}: no video; stopping ({len(made)} of {count} take(s) made)")
                    break
                result = conformance.check_video(target, cfg.aspect, shot.duration, audio=audio, task="frames", model=caps, res=res)
                size = result.refused
                # money first: the spend line is written before the take row, so a failure after the call never loses it
                cost_note = getattr(video, "cost_note", "")  # set when the cost is an estimate
                spend.record(root, "shot", f"{sid}_{tid}_{res}", cost,
                             result.detail("flow credits" if cfg.backend == "gflow" else f"{cfg.backend}, {shot.duration}s{shape_note(video)}"
                                           + (f"; {cost_note}" if cost_note else "")),
                             extra={**result.fields("frames", cfg.models["video"], res),
                                    **stored_requests.spend_extra(video)})
        if size:
            stored_requests.forget(root, cfg, video)  # before the file is moved
            keep_wrong_shape(root, f"{sid} {tid}", target, size, cfg.aspect)
            print(f"{sid} take {i + 1}: wrong shape; stopping ({len(made)} of {count} take(s) made)")
            break
        notes = f"{cfg.backend} US${cost:.3f}, {cfg.models['video']}, {shot.duration}s{start_note}{shape_note(video)}{id_note(video)}{retake_note}"
        append_take(root, sid, tid, res, notes)
        stored_requests.forget(root, cfg, video)
        made.append(tid)
        print(f"saved  {target.relative_to(root).as_posix()}  (US${cost:.3f})", flush=True)
        if check:
            _check_take(root, sid, tid)
    return made


def recover_take(root, sid, interaction_id, *, res, check=True, dry_run=False, video=None) -> "str | None":
    """Save the video of an earlier call that was billed but gave none (`interaction_id`: from the Gemini API, or an
    OpenRouter job id for a Frames shot on HappyWan) as the next take of shot `sid`; returns its take id (None for a dry run). A Blender shot's restyle is saved
    in _raw/ and trimmed to the clay's real length, as `shot` does. A lost `edit` comes back as the edit would have:
    noted with its source, and trimmed back when a padded copy was sent (edit.lost_edit).

    No spend line is written for it: the call's billed line is already in the spend log. A driver shot's job is
    fetched by driver_take.recover_take, which needs no id and logs the cost when the log does not hold it."""
    from story_shorts import edit

    root = Path(root)
    cfg = load_config(root)
    shot = parse_shot(root, sid)  # the take's row goes in 05_prompts/<sid>.md
    stored_requests.refuse_deleted(root, sid, interaction_id)
    lost = edit.lost_edit(root, sid, interaction_id)
    if not lost and interaction_id and (have := edit.saved_edit(root, sid, interaction_id)):
        print(f"{sid}: {interaction_id} is already in the film as {have}; nothing to fetch")
        return have
    if lost and res != lost["res"]:
        raise ProjectError(f"{sid}: that edit was made at {lost['res']}: pass --res {lost['res']}")
    if shot.route == "driver" and not lost:  # an edit runs on the restyle model, whatever the shot's route
        from story_shorts import driver_take

        return driver_take.recover_take(root, shot, cfg, interaction_id, res=res, check=check, dry_run=dry_run,
                                        video=video)
    if not interaction_id:
        raise ProjectError("--recover needs the interaction or job id: only a driver shot is recovered without one")
    restyled = bool(lost) or shot.route == "blender"  # made by the restyle model
    caps = video_models.restyle_record(cfg) if restyled else video_models.video_model_for(cfg, shot.route)
    spend._check_res(res, caps)  # rejects an unsupported res
    if lost:
        real_s = lost["seconds"]  # set when a padded copy was sent
    else:
        real_s = _clay_lengths(root, cfg, sid)[0] if shot.route == "blender" else None
    with contextlib.ExitStack() as run:  # the id is this run's until its video is on disk
        tid = next_free_take(root, sid) if dry_run else run.enter_context(held_take(root, sid))
        target = root / folders.GENERATIONS / f"{sid}_{tid}_{res}.mp4"
        out = target.parent / RAW / target.name if real_s else target
        print(f"{sid}: recovering interaction {interaction_id} as {target.relative_to(root).as_posix()} "
              + (f"(trimmed to {'' if lost else 'the clay' + chr(39) + 's '}{real_s:g}s) " if real_s else "")
              + "(already billed: no new spend)")
        if dry_run:
            print(spend.format_estimate([(f"{sid} check-clip review x1", cfg.prices["review_call"])], root, cfg)
                  if check else "nothing paid is sent")
            print("dry run: nothing sent")
            return None
        if real_s:
            media.require_ffmpeg()  # for the trim
        if video is None:  # an id comes from the model's own provider, whatever backend the toml names
            own = video_models.restyle_cfg(cfg) if restyled else cfg
            video = video_backend_for(dataclasses.replace(own, backend="api"), root)
        out.parent.mkdir(parents=True, exist_ok=True)
        if not video.recover(interaction_id, out):
            raise ProjectError(f"{sid}: could not recover {interaction_id}; no take was logged")
    size = conformance.check_video(out, cfg.aspect, lenient=not (shutil.which("ffmpeg") and shutil.which("ffprobe"))).refused  # already billed: no spend line, but the shape is checked all the same
    if size:
        whole = stored_requests.forget(root, cfg, video, interaction_id)  # before the file is moved
        keep_wrong_shape(root, f"{sid} {tid}", out, size, cfg.aspect)
        if lost and whole:
            edit.drop_record(root, interaction_id)  # fetching it again would give the same shape
        raise ProjectError(f"{sid}: the recovered video is {size}, not the film's {cfg.aspect}; no take was logged")
    notes = f"recovered from {interaction_id}" + (f", {edit.take_notes(lost)}" if lost else "")
    if real_s:
        trim_back(root, sid, tid, out, target, real_s)
        notes += "" if lost else f", clay restyle, trim to {real_s:g}s"
    append_take(root, sid, tid, res, notes)
    if stored_requests.forget(root, cfg, video, interaction_id) and lost:
        edit.drop_record(root, interaction_id)
    print(f"saved  {target.relative_to(root).as_posix()}  (recovered, no new spend)", flush=True)
    if lost and (source := root / lost["source"]).is_file():
        edit_compare.record(root, sid, tid, target, source, lost["take"], lost["asked"])
    if check:
        _check_take(root, sid, tid)
    return tid


def register(sub) -> None:
    p = sub.add_parser("shot", help="Generate takes of one shot, or of a group of shots in one call; each take costs money.")
    p.add_argument("shot", help="shot id, e.g. S01, or group id, e.g. G01")
    p.add_argument("--res", help="a resolution the film's video model makes (default: its cheap test resolution; the "
                                 "error names the choices); --recover needs it given")
    p.add_argument("--count", type=int, default=1, help="takes, one call each")
    p.add_argument("--backend", choices=["api", "gflow"], help="override the backend in story-shorts.toml")
    p.add_argument("--dry-run", action="store_true", help="print the estimate and send nothing")
    p.add_argument("--no-refs", action="store_true",
                   help="send no character or prop references: a Blender shot sends only its clay, a Frames shot "
                        "only its frames")
    p.add_argument("--allow-unapproved", action="store_true",
                   help="a shot refuses a frame that is not approved or was changed after its approval, and a "
                        "clay or frame whose recorded inputs changed since its approval; this only warns "
                        "instead (for a film made before these checks, or when you have looked and accept the change)")
    p.add_argument("--no-check", action="store_true", help="skip the clip check after each take")
    p.add_argument("--allow-prompt-warnings", action="store_true",
                   help="send a prompt with a blocking finding (a negative, or an over-long Omni prompt)")
    p.add_argument("--allow-missing-refs", action="store_true",
                   help="send a shot that names a locked prop which has a hero image but none attached")
    p.add_argument("--alone", action="store_true", help="retake one shot of a group as a single call")
    p.add_argument("--with-refs", action="store_true",
                   help="with --alone: send the group's references instead of the chain frame")
    p.add_argument("--retry-shape", type=int, default=0, metavar="N",
                   help=f"rerun a call that comes back in the wrong shape, up to N times (0 to {RETRY_MAX}), for a call "
                        "whose request cannot set the shape (a Blender shot's restyle); the dry run quotes the worst case")
    p.add_argument("--skip-test", action="store_true",
                   help="a group: go to the keeper resolution with no test run")
    p.add_argument("--tunnel", action="store_true",
                   help="a driver shot: serve its approved driver video from this machine through a temporary public "
                        "Cloudflare quick tunnel while the job runs (needs cloudflared)")
    p.add_argument("--source-url", metavar="URL",
                   help="a driver shot: the https URL where you host its approved driver video, instead of --tunnel")
    p.add_argument("--recover", metavar="INTERACTION_ID", nargs="?", const="",
                   help="save the video of an earlier call that was billed but gave none (an interaction id, or a HappyWan "
                        "job id; a lost `edit` comes back as that edit), as a new take (no new spend). A driver shot needs no id: the unfinished job recorded for "
                        "it at --res is fetched. For a group: a run id such as R02 splits that run's kept video "
                        "again, when the split failed (no call, no new spend)")


def run(args) -> int:
    if re.fullmatch(GROUP_ID, args.shot):
        from story_shorts import group_take

        if args.recover == "":  # not the same as no --recover, which makes a new paid call
            raise ProjectError("a group's --recover needs the interaction or job id, or a run id such as R02")
        if args.tunnel or args.source_url:
            raise ProjectError("--tunnel and --source-url are for a driver shot; a group holds none")

        return group_take.run(args)
    if not re.fullmatch(SHOT_ID, args.shot):
        raise ProjectError(f"{args.shot!r} is not a shot or group id (expected something like S01, S10a or G01)")
    if args.skip_test:
        raise ProjectError(f"--skip-test is for a group; {args.shot} is a shot")
    if args.recover is not None:
        if args.tunnel or args.source_url:
            raise ProjectError("--recover fetches a job that was sent: leave out --tunnel and --source-url")
        if args.retry_shape:
            raise ProjectError("--retry-shape does not go with --recover: a recovery makes no new call to rerun")
        if not args.res:
            raise ProjectError("--recover needs --res: the resolution the lost take was made at")
        if args.count != 1 or args.backend == "gflow":
            raise ProjectError("--recover saves one take from the API that made the call; leave out --count and --backend gflow")
        recover_take(find_root(), args.shot, args.recover, res=args.res, check=not args.no_check, dry_run=args.dry_run)
        return 0
    made = run_shot(find_root(), args.shot, res=args.res, count=args.count, backend=args.backend,
                    dry_run=args.dry_run, check=not args.no_check, refs=not args.no_refs,
                    allow_unapproved=args.allow_unapproved, alone=args.alone, with_refs=args.with_refs,
                    retry_shape=args.retry_shape, allow_prompt_warnings=args.allow_prompt_warnings,
                    allow_missing_refs=args.allow_missing_refs, tunnel=args.tunnel, source_url=args.source_url)
    return 1 if not args.dry_run and len(made) < args.count else 0
