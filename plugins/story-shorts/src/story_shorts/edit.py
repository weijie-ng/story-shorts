"""`story-shorts edit`: send a take through Omni's video editing and log the result as a new take."""
import json
import re
from pathlib import Path

from story_shorts import conformance, folders, media, prompt_checks, spend, video_inputs, video_models
from story_shorts.backends import video_backend_for
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.check_clip import planned_length
from story_shorts.shot import id_note, keep_wrong_shape, next_free_take, record_billed_failure, shape_note
from story_shorts.shotfile import SHOT_ID, append_take, parse_shot, takes

KEEP = "Keep everything else the same."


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


MAX_REFS = video_models.OMNI.max_images


def _resolve_refs(root: Path, refs) -> list:
    """Each ref as an existing image path: a file path, or a name under 02_references/ without ".png"."""
    refs = list(refs)
    if len(refs) > MAX_REFS:
        raise ProjectError(f"Omni takes at most {MAX_REFS} reference images; got {len(refs)}")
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
            raise ProjectError(f"{r}: a set reference makes Omni drift; send characters and props, not {folders.LOCATIONS_DIR}/")
        if found:
            raise ProjectError(f"{r} is {found[1]}; send characters and props to a video model, not an image made for review")
        out.append(p)
    return out


def _ref_name(root: Path, p: Path) -> str:
    base = (root / folders.REFERENCES).resolve()
    rp = p.resolve()
    return rp.with_suffix("").relative_to(base).as_posix() if rp.is_relative_to(base) else p.name


def run_edit(root, sid, take, *, instruction=None, named=None, dry_run=False, video=None,
             src=None, refs=(), res=None) -> str:
    """Edit take `take` of shot `sid`; returns the new take id ('' for a dry run).

    With `src` the source clip is that file and `take` is only a label for the log. `refs` are up to 6 images
    (paths, or names under 02_references/). `res` overrides the result resolution (default: the source take's,
    or 360p with `src`). Raises ProjectError when the source or a reference is missing, or the edit call fails."""
    root = Path(root)
    cfg = load_config(root)
    if (instruction is None) == (named is None):
        raise ProjectError("give either an instruction or --named NAME")
    if res is not None and res not in video_models.OMNI.resolutions:
        raise ProjectError(f"--res must be 360p or 720p, not {res!r}")
    ref_paths = _resolve_refs(root, refs)
    row = None
    if src is not None:
        src = Path(src)
        src = src if src.is_absolute() else root / src
        if not src.is_file():
            raise ProjectError(f"no clip {src}")
        res = res or "360p"
    else:
        row = next((t for t in takes(root, sid) if t.take == take), None)
        if row is None:
            raise ProjectError(f"{sid} has no take {take} in {folders.PROMPTS}/{sid}.md")
        src = root / folders.GENERATIONS / f"{sid}_{take}_{row.res}.mp4"
        if not src.is_file():
            raise ProjectError(f"the clip for {sid} {take} is missing: expected {folders.GENERATIONS}/{src.name}")
        if res is None and row.res not in video_models.OMNI.resolutions:  # a 480p HappyWan take
            print(f"note: Omni has no {row.res}, so the edit is made at {video_models.OMNI.test_res}; "
                  f"pass --res {video_models.OMNI.keeper_res} for a keeper")
            res = video_models.OMNI.test_res
        res = res or row.res
    text = (_named(root, sid, named) if named else instruction).strip()
    if not text:
        raise ProjectError("the edit instruction is empty")
    if not text.endswith(KEEP):
        text = f"{text} {KEEP}"
    if video is None and cfg.backend == "gflow":
        raise ProjectError("video edits need the api backend")
    try:
        media.whole_seconds(src)  # Omni refuses edit inputs that are not whole seconds
    except ProjectError:
        if row is not None and row.res not in video_models.OMNI.resolutions:
            family = video_models.video_model(cfg.models["video"]).family if video_models.on_openrouter(cfg.models["video"]) else "the take"
            raise ProjectError(f"{family}'s clip is not a whole number of seconds; Omni edits need that") from None
        raise
    seconds = media.clip_frames(src) / media.FPS
    omni = video_models.OMNI
    if not omni.min_s <= round(seconds) <= omni.max_s:  # a HappyWan take can run 2 to 45 s
        raise ProjectError(f"{sid} {take}: {src.name} is {seconds:g} s, but an Omni edit takes a clip of "
                           f"{omni.min_s}-{omni.max_s} s: edit a whole-second cut of it with --src, or make a retake")
    est = spend.estimate_edit(cfg, seconds, res)
    for line in prompt_checks.edit_text_warnings(root, sid, text, named or ""):  # advice, before the estimate and the call
        print(line)
    print(f"{sid} {take}: editing {src.name} ({seconds:.2f}s, {res}) with {video_models.edit_model(cfg)}: {text}")
    for p in ref_paths:
        print(f"  ref  {_ref_name(root, p)}")
    if dry_run:
        print(spend.format_estimate([(f"{sid} {take} edit {res} {seconds:.1f}s", est)], root, cfg))
        print("dry run: nothing sent")
        return ""

    video = video or video_backend_for(video_models.omni_cfg(cfg), root)  # a missing key stops here, before any spend
    tid = next_free_take(root, sid)
    target = root / folders.GENERATIONS / f"{sid}_{tid}_{res}.mp4"
    print(f"{sid}: sending the edit to the {cfg.backend} backend (this can take a few minutes)", flush=True)
    item = f"{sid}_{tid}_{res}"
    with spend.reserve(root, cfg, est, item):
        cost = video.edit(src, text, res, target, ref_paths)
        if cost is None:
            record_billed_failure(root, "edit", item, video)
            raise ProjectError(f"{sid}: the edit of {take} failed; no take was logged")
        result = conformance.check_video(target, cfg.aspect, seconds)
        size = result.refused
        spend.record(root, "edit", item, cost,  # money before the row
                     result.detail(f"{cfg.backend}, edit of {take}{shape_note(video)}"),
                     extra=result.fields("edit", video_models.edit_model(cfg), res))
    if size:
        keep_wrong_shape(root, f"{sid} {tid}", target, size, cfg.aspect)
        raise ProjectError(f"{sid}: the edit of {take} came back {size}, not the film's {cfg.aspect}; "
                           "no take was logged")
    # The source's cut points go first and the snippet is defused ("trim 3s" -> "trim: 3s"), so the first
    # trim/head match in the notes is always the carried one and the edit can replace the source safely.
    extra = ""
    if row is not None:
        extra = (f", trim {row.trim:g}s" if row.trim is not None else "") + (f", head {row.head:g}s" if row.head is not None else "")
        shot = parse_shot(root, sid)
        if shot.route == "blender":  # the edit has no "trim to" of its own: keep the source's planned length
            extra += f", trim to {planned_length(root, shot, row)[0]:g}s"
    else:
        extra = f", src {src.relative_to(root).as_posix() if src.is_relative_to(root) else src.name}"
    if ref_paths:
        extra += ", refs " + ", ".join(_ref_name(root, p) for p in ref_paths)
    snippet = re.sub(r"\b(trim|head)\b(?=\s+(?:at\s+)?\d)", r"\1:", text, flags=re.I)[:60]
    notes = f"edit of {take}{extra}: {snippet}, {cfg.backend} US${cost:.3f}{shape_note(video)}{id_note(video)}"
    append_take(root, sid, tid, res, notes)
    print(f"saved  {target.relative_to(root).as_posix()}  (US${cost:.3f})", flush=True)
    return tid


def register(sub) -> None:
    p = sub.add_parser("edit", help="Edit a take with Omni; the result is a new take and costs money.")
    p.add_argument("shot", help="shot id, e.g. S04")
    p.add_argument("take", help="the take to edit, e.g. T04")
    p.add_argument("instruction", nargs="?", help="what to change (a short instruction)")
    p.add_argument("--named", metavar="NAME", help='use the instruction in shots.json under the shot\'s "edits"')
    p.add_argument("--dry-run", action="store_true", help="print the estimate and send nothing")
    p.add_argument("--src", metavar="PATH", help="edit this clip instead of the take's (whole seconds); TAKE is then a label")
    p.add_argument("--ref", action="append", default=[], metavar="NAME",
                   help=f"reference image (repeatable, up to 6): a path, or a name under {folders.REFERENCES}/ without .png")
    p.add_argument("--res", choices=["360p", "720p"], help="result resolution (default: the source take's, or 360p with --src)")


def run(args) -> int:
    if not re.fullmatch(SHOT_ID, args.shot):
        raise ProjectError(f"{args.shot!r} is not a shot id (expected something like S01 or S10a)")
    if not args.src and not re.fullmatch(r"T\d+", args.take):
        raise ProjectError(f"{args.take!r} is not a take id (expected something like T04)")
    run_edit(find_root(), args.shot, args.take, instruction=args.instruction, named=args.named, dry_run=args.dry_run,
             src=args.src, refs=args.ref, res=args.res)
    return 0
