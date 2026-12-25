"""`story-shorts edit`: send a take through the restyle model's video editing and log the result as a new take.

What the take will be (its source, the carried cut points, the length a padded copy is trimmed back to) is written to
06_generations/_edits/ before the paid call, and filed under the interaction id as soon as there is one, so that
`shot --recover` of a call that gave no video makes the same take."""
import hashlib
import json
import math
import re
import tempfile
from pathlib import Path
from typing import NamedTuple

from story_shorts import (conformance, edit_compare, folders, media, model_table, outcomes, prompt_checks, records,
                          spend, stored_requests, take_gate, shot_fields, video_inputs, video_models)
from story_shorts.backends import video_backend_for
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.check_clip import planned_length
from story_shorts.shot import (RAW, RETRY_MAX, Attempt, check_retry, held_take, id_note, keep_wrong_shape,
                               record_billed_failure, retry_shape_loop, shape_note, trim_back)
from story_shorts.shotfile import SHOT_ID, append_take, parse_shot, takes, wants_audio, without_cut_points

KEEP = "Keep everything else the same."
PAD_S = 0.25  # a clip up to this far short of whole seconds is sent with its last frame held (HappyWan's takes are)


def _named(root: Path, sid: str, name: str) -> str:
    f = Path(root) / folders.PROMPTS / "shots.json"
    if not f.is_file():
        raise ProjectError(f"no {folders.PROMPTS}/shots.json to look up the named edit in")
    try:
        spec = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ProjectError(f"{folders.PROMPTS}/shots.json is not valid JSON: {e}") from None
    shots = spec.get("shots") if isinstance(spec, dict) else None
    if not isinstance(shots, list):
        raise ProjectError(f'{folders.PROMPTS}/shots.json: expected an object with a "shots" list')
    shot = next((s for s in shots if isinstance(s, dict) and s.get("id") == sid), None)
    if shot is None:
        raise ProjectError(f"{sid} is not in {folders.PROMPTS}/shots.json")
    edits = shot.get("edits") or {}
    if not isinstance(edits, dict):
        raise ProjectError(f'"edits" for {sid} in {folders.PROMPTS}/shots.json must be an object of name: instruction')
    if name not in edits:
        have = ", ".join(sorted(edits)) or "none"
        raise ProjectError(f"{sid} has no edit named {name!r}; available names: {have}")
    text = edits[name]
    if not isinstance(text, str):
        raise ProjectError(f"{sid} edit {name!r} in {folders.PROMPTS}/shots.json must be a string instruction")
    return text


def _resolve_refs(root: Path, refs, rec) -> list:
    """Each ref as an existing image path: a file path, or a name under 02_references/ without ".png"."""
    refs = list(refs)
    if len(refs) > rec.max_images:
        raise ProjectError(f"{rec.family} takes at most {rec.max_images} reference images; got {len(refs)}")
    base = (root / folders.REFERENCES).resolve()
    out = []
    for r in refs:
        p = Path(r)
        p = p if p.is_absolute() else root / p
        if not p.is_file():
            p = base / (r if r.endswith(".png") else r + ".png")
        if not p.is_file():
            raise ProjectError(f"no reference image {r!r}: give a path or a name under {folders.REFERENCES}/ without .png")
        found = video_inputs.classify_path(root, p)
        if found and found[0] == "set":
            raise ProjectError(f"{r}: a set reference makes {rec.family} drift; send characters and props, not {folders.LOCATIONS_DIR}/")
        if found:
            raise ProjectError(f"{r} is {found[1]}; send characters and props to a video model, not an image made for review")
        out.append(p)
    return out


def _ref_name(root: Path, p: Path) -> str:
    base = (root / folders.REFERENCES).resolve()
    rp = p.resolve()
    return rp.with_suffix("").relative_to(base).as_posix() if rp.is_relative_to(base) else p.name


class EditPlan(NamedTuple):
    res: str            # the resolution the edit is made at
    usd: "float | None"  # the estimate; None when `problem` says why there is none
    note: str           # a note to print (the resolution was changed), else ""
    problem: str        # why the edit cannot be made as asked, else ""
    pad_to: "int | None" = None  # the whole seconds the copy that is sent is held up to, when the clip is just short


def edit_plan(cfg, seconds: float, res=None, row_res=None) -> EditPlan:
    """The resolution and the estimated price of a restyle-model edit of a clip `seconds` long. The dry run, the real
    call and the Known flaws block all read it, so the numbers cannot differ. The model, its resolutions, clip window
    and prices come from the restyle model's record (`video_models.restyle_record`). `res` is what was asked for;
    `row_res` is the source take's resolution (None for a clip given with --src). Free: nothing is read or sent.

    A clip up to PAD_S short of whole seconds is priced, and sent, at the next whole second (`pad_to`).

    The resolution is `res`, else the source take's, else the record's cheap one; a take the restyle model has no
    resolution for (another model's) is edited at the record's cheap one. `problem` is set, not raised, when the clip
    is not whole seconds or lies outside the model's window."""
    rec, note = video_models.restyle_record(cfg), ""
    if res is None and row_res is not None and row_res not in rec.resolutions:
        note = (f"note: {rec.family} has no {row_res}, so the edit is made at {rec.test_res}; "
                f"pass --res {rec.keeper_res} for a keeper")
        res = rec.test_res
    res = res or row_res or rec.test_res
    pad_to = None
    if abs(seconds - round(seconds)) > 0.1:
        if math.ceil(seconds) - seconds > PAD_S + 1e-6:
            return EditPlan(res, None, note, f"the clip is {seconds:.2f} s; a {rec.family} edit takes whole seconds: "
                                             "cut it to whole seconds first")
        pad_to = math.ceil(seconds)
    if not rec.min_s <= round(pad_to or seconds) <= rec.max_s:  # a take of another model can run longer
        return EditPlan(res, None, note, f"the clip is {seconds:g} s, but a {rec.family} edit takes a clip of "
                                         f"{rec.min_s}-{rec.max_s} s: edit a whole-second cut of it with --src, or make a retake")
    return EditPlan(res, spend.estimate_edit(cfg, pad_to or seconds, res), note, "", pad_to)


def _record_path(root, name: str) -> Path:
    return Path(root) / edit_compare.RECORDS / f"{name}.json"


def _id_name(interaction_id: str) -> str:
    return "id_" + hashlib.sha1(interaction_id.encode("utf-8")).hexdigest()[:16]  # an id may not suit a file name


def _file_under_id(root, lost: dict, interaction_id: str) -> None:
    """File the record of the call that is out (`lost`) under the id `--recover` will be given."""
    try:
        records.write_json(_record_path(root, _id_name(interaction_id)), {**lost, "id": interaction_id})
        _record_path(root, "call_" + lost["item"]).unlink(missing_ok=True)
    except (OSError, ProjectError) as e:  # the call is paid: go on, and say what a recovery would now miss
        print(f"warn  the edit's record was not filed under {interaction_id} ({e}), so --recover would not trim it or "
              "note its source")


def lost_edit(root, sid: str, interaction_id: str) -> "dict | None":
    """The record of the edit that was sent as `interaction_id`; None when the film holds none."""
    try:
        data = json.loads(_record_path(root, _id_name(interaction_id)).read_text(encoding="utf-8"))
        if data["id"] != interaction_id:
            return None
        of = data["sid"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if of != sid:
        raise ProjectError(f"{interaction_id} is an edit of {of}, not of {sid}: story-shorts shot {of} --recover "
                           f"{interaction_id} --res {data['res']}")
    return data


def drop_record(root, interaction_id: "str | None") -> None:
    """Remove the record filed under `interaction_id`: its take is saved, and the row says it all."""
    if interaction_id:
        try:
            _record_path(root, _id_name(interaction_id)).unlink(missing_ok=True)
        except OSError:
            pass  # a spent record does no harm


def saved_edit(root, sid: str, interaction_id: str) -> "str | None":
    """The take of `sid` that already is the edit sent as `interaction_id`, or None."""
    named = re.compile(rf"(?:, id |recovered from ){re.escape(interaction_id)}(?![\w-])")
    return next((t.take for t in takes(root, sid) if "edit of " in t.notes and named.search(t.notes)), None)


def take_notes(lost: dict) -> str:
    """What a take's notes say of the edit it is: its source, the carried cut points and the start of what was asked."""
    return f"edit of {lost['take']}{lost['carried']}: {without_cut_points(lost['asked'])[:60]}"


def run_edit(root, sid, take, *, instruction=None, named=None, dry_run=False, video=None,
             src=None, refs=(), res=None, retry_shape=0) -> str:
    """Edit take `take` of shot `sid`; returns the new take id ('' for a dry run).

    With `src` the source clip is that file and `take` is only a label for the log. `refs` are up to 6 images
    (paths, or names under 02_references/). `res` overrides the result resolution (default: the source take's,
    or 360p with `src`). `retry_shape` reruns an edit that comes back in the wrong shape, that many times, inside the
    worst case the dry run quotes. Raises ProjectError when the source or a reference is missing, or the edit call fails.
    One run of a shot pays at a time (take_gate.paying)."""
    with take_gate.paying(root, [sid], dry_run):
        return _run_edit(root, sid, take, instruction=instruction, named=named, dry_run=dry_run, video=video, src=src,
                         refs=refs, res=res, retry_shape=retry_shape)


def _run_edit(root, sid, take, *, instruction, named, dry_run, video, src, refs, res, retry_shape) -> str:
    root = Path(root)
    cfg = load_config(root)
    check_retry(retry_shape, "edit")
    shot_fields.refuse_edit_only(root, sid)  # before --src pays for a take no row could hold
    if (instruction is None) == (named is None):
        raise ProjectError("give either an instruction or --named NAME")
    rec = video_models.restyle_record(cfg)
    if res is not None and res not in rec.resolutions:
        raise ProjectError(f"--res must be {' or '.join(rec.resolutions)}, not {res!r}")
    ref_paths = _resolve_refs(root, refs, rec)
    row, row_res = None, None
    if src is not None:
        src = Path(src)
        src = src if src.is_absolute() else root / src
        if not src.is_file():
            raise ProjectError(f"no clip {src}")
    else:
        row = next((t for t in takes(root, sid) if t.take == take), None)
        if row is None:
            raise ProjectError(f"{sid} has no take {take} in {folders.PROMPTS}/{sid}.md")
        src = root / folders.GENERATIONS / f"{sid}_{take}_{row.res}.mp4"
        if not src.is_file():
            raise ProjectError(f"the clip for {sid} {take} is missing: expected {folders.GENERATIONS}/{src.name}")
        row_res = row.res
    text = (_named(root, sid, named) if named else instruction).strip()
    if not text:
        raise ProjectError("the edit instruction is empty")
    if not text.endswith(KEEP):
        text = f"{text} {KEEP}"
    if video is None and cfg.backend == "gflow":
        raise ProjectError("video edits need the api backend")
    seconds = media.clip_duration(src)
    plan = edit_plan(cfg, seconds, res, row_res)
    try:
        if plan.pad_to is None:  # a restyle model that takes whole seconds only refuses edit inputs that are not
            video_models.input_seconds(rec, src)
    except ProjectError:
        if row is not None and row.res not in rec.resolutions:
            family = (video_models.video_model(cfg.models["video"]).family
                      if video_models.restyle_model(cfg) != cfg.models["video"] else "the take")
            raise ProjectError(f"{family}'s clip is not a whole number of seconds; {rec.family} edits need that") from None
        raise
    if plan.problem:
        raise ProjectError(f"{sid} {take}: {src.name}: {plan.problem}")
    res, est, sent_s = plan.res, plan.usd, plan.pad_to or seconds
    if plan.note:
        print(plan.note)
    if plan.pad_to:
        print(f"note: {src.name} is {seconds:.2f} s, so the copy that is sent holds its last frame up to "
              f"{plan.pad_to} s, and the result is trimmed back to {seconds:.2f} s")
    take_gate.first_checks(root, [sid], dry_run)
    for line in prompt_checks.edit_text_warnings(root, sid, text, named or ""):  # advice, before the estimate and the call
        print(line)
    print(f"{sid} {take}: editing {src.name} ({seconds:.2f}s, {res}) with {video_models.restyle_model(cfg)}: {text}")
    for p in ref_paths:
        print(f"  ref  {_ref_name(root, p)}")
    if dry_run:
        lines = [(f"{sid} {take} edit {res} {sent_s:.1f}s", est)]
        if retry_shape:  # the worst case, shown as part of the total
            lines.append(spend.retry_line(f"{sid} {take} edit {res} {sent_s:.1f}s", est, retry_shape))
        print(spend.format_estimate(lines, root, cfg))
        print("dry run: nothing sent")
        return ""

    video = video or video_backend_for(video_models.restyle_cfg(cfg), root)  # a missing key stops here, before any spend
    spend.check_worst_case(root, cfg, est * (1 + retry_shape), retry_shape)  # nothing is paid if the reruns could pass the cap
    audio = wants_audio(root, sid)
    results = root / folders.GENERATIONS / (RAW if plan.pad_to else "")  # a padded result is trimmed from here
    results.mkdir(parents=True, exist_ok=True)
    # The source's cut points go first and the snippet is defused ("trim 3s" -> "trim: 3s"), so the first
    # trim/head match in the notes is always the carried one and the edit can replace the source safely.
    carried = ""
    if row is not None:
        carried = (f", trim {row.trim:g}s" if row.trim is not None else "") + (f", head {row.head:g}s" if row.head is not None else "")
        shot = parse_shot(root, sid)
        if shot.route == "blender":  # the edit has no "trim to" of its own: keep the source's, when it was cut to one
            length, trimmed = planned_length(root, shot, row)
            carried += f", trim to {length:g}s" if trimmed else ""
    else:
        carried = f", src {src.relative_to(root).as_posix() if src.is_relative_to(root) else src.name}"
    if ref_paths:
        carried += ", refs " + ", ".join(_ref_name(root, p) for p in ref_paths)
    facts = {"sid": sid, "res": res, "take": take, "carried": carried, "asked": text,
             "source": src.relative_to(root).as_posix() if src.is_relative_to(root) else str(src),
             "seconds": seconds if plan.pad_to else None}

    def call(n):
        if n:
            outcomes.check_stop(root, [sid])
        with held_take(root, sid) as tid:  # a kept wrong-shape video is counted, so a rerun gets a new id
            target = results / f"{sid}_{tid}_{res}.mp4"
            print(f"{sid}: sending the edit to the {cfg.backend} backend (this can take a few minutes)", flush=True)
            item = f"{sid}_{tid}_{res}"
            with spend.reserve(root, cfg, est, item):
                lost = {**facts, "item": item}
                records.write_json(_record_path(root, "call_" + item), lost)  # before anything is paid
                video.on_id = lambda iid: _file_under_id(root, lost, iid)
                try:
                    video_inputs.guard(root, ref_paths)
                    cost = video.edit(sent, text, res, target, ref_paths, audio=audio)
                    if cost is None and (iid := getattr(video, "last_id", None)):
                        _file_under_id(root, lost, iid)
                finally:  # with an id the record is filed under it; without one --recover has nothing to use it on
                    video.on_id = None
                    _record_path(root, "call_" + item).unlink(missing_ok=True)
                if cost is None:
                    record_billed_failure(root, "edit", item, video)
                    return None
                result = conformance.check_video(target, cfg.aspect, sent_s, audio=audio, task="edit",
                                                 model=rec, res=res)
                spend.record(root, "edit", item, cost,  # money before the row
                             result.detail(f"{cfg.backend}, edit of {take}{shape_note(video)}"),
                             extra={**result.fields("edit", video_models.restyle_model(cfg), res), "retry": n,
                                    **stored_requests.spend_extra(video)})
        if result.refused:
            if stored_requests.forget(root, cfg, video):  # before the file is moved
                drop_record(root, getattr(video, "last_id", None))  # fetching it again would give the same shape
            keep_wrong_shape(root, f"{sid} {tid}", target, result.refused, cfg.aspect)
        return Attempt(tid, cost, result.refused)

    with tempfile.TemporaryDirectory() as tmp:
        sent = media.hold_to(src, Path(tmp) / src.name, plan.pad_to) if plan.pad_to else src
        got, used = retry_shape_loop(retry_shape, sid, call)
    if got is None:
        raise ProjectError(f"{sid}: the edit of {take} failed; no take was logged")
    tid, cost, size = got.tid, got.cost, got.size
    target = results / f"{sid}_{tid}_{res}.mp4"
    if size:
        raise ProjectError(f"{sid}: the edit of {take} came back {size}, not the film's {cfg.aspect}"
                           + (f" after {used} rerun(s)" if retry_shape else "") + "; no take was logged")
    if plan.pad_to:
        raw, target = target, root / folders.GENERATIONS / target.name
        trim_back(root, sid, tid, raw, target, seconds)
    notes = f"{take_notes(facts)}, {cfg.backend} US${cost:.3f}{shape_note(video)}{id_note(video)}"
    append_take(root, sid, tid, res, notes)
    if stored_requests.forget(root, cfg, video):
        drop_record(root, getattr(video, "last_id", None))
    print(f"saved  {target.relative_to(root).as_posix()}  (US${cost:.3f})", flush=True)
    edit_compare.record(root, sid, tid, target, src, take, text)
    print(f"next: story-shorts check-clip {sid} --take {tid} --dry-run (it compares the edit with its source)")
    return tid


def register(sub) -> None:
    p = sub.add_parser("edit", help="Edit a take with the restyle model (Omni by default); the result is a new take and costs money.")
    p.add_argument("shot", help="shot id, e.g. S04")
    p.add_argument("take", help="the take to edit, e.g. T04")
    p.add_argument("instruction", nargs="?", help="what to change (a short instruction)")
    p.add_argument("--named", metavar="NAME", help='use the instruction in shots.json under the shot\'s "edits"')
    p.add_argument("--dry-run", action="store_true", help="print the estimate and send nothing")
    p.add_argument("--src", metavar="PATH", help="edit this clip instead of the take's (whole seconds); TAKE is then a label")
    p.add_argument("--ref", action="append", default=[], metavar="NAME",
                   help=f"reference image (repeatable, up to the restyle model's cap): a path, or a name under {folders.REFERENCES}/ without .png")
    resolutions = sorted({r for rec in model_table.VIDEO_MODELS.values() if "restyle" in rec.roles for r in rec.resolutions})
    p.add_argument("--res", choices=resolutions,
                   help="result resolution, one the restyle model makes (default: the source take's, or its cheap one with --src)")
    p.add_argument("--retry-shape", type=int, default=0, metavar="N",
                   help=f"rerun an edit that comes back in the wrong shape, up to N times (0 to {RETRY_MAX}); the dry run "
                        "quotes the worst case")


def run(args) -> int:
    if not re.fullmatch(SHOT_ID, args.shot):
        raise ProjectError(f"{args.shot!r} is not a shot id (expected something like S01 or S10a)")
    if not args.src and not re.fullmatch(r"T\d+", args.take):
        raise ProjectError(f"{args.take!r} is not a take id (expected something like T04)")
    run_edit(find_root(), args.shot, args.take, instruction=args.instruction, named=args.named, dry_run=args.dry_run,
             src=args.src, refs=args.ref, res=args.res, retry_shape=args.retry_shape)
    return 0
