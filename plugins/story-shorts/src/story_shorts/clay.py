"""`story-shorts clay <shot>`: render a shot's value-coded clay pass, encode it, pad it to whole seconds and
record it; clay approval.

From the layout's blocking at `03_blender/shots/<shot>/<shot>.blend` and the greys and
colours in `03_blender/clay-values.json`, headless Blender renders one flat grey or colour per element
(render_clay.py) into `clay/frames/`. The drawings are encoded to H.264 at 24 fps, held two frames each on twos, then the last frame is
held until the clip is whole seconds, because Omni only takes whole seconds. That padded `<shot>_clay.mp4` is
what Omni receives; `clay.json` records its real length so the restyled take can be trimmed back to it.

The render writes `clay/progress.json`; a clay command that was cut off is taken up again, keeping its finished
drawings.

Approval hashes the mp4 (`approve <shot>:clay`). The clay is stale when the mp4's bytes differ from the approved
ones; re-rendered identical pixels encode to identical bytes and stay approved.
"""
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

from story_shorts import blender, clay_values, folders, progress, records, shot_fields
from story_shorts.approvals import (_input_hash, _read_json, _sha256, character_keys, record_inputs, render_state,
                                    review_reasons)
from story_shorts.media import FPS, clip_frames, encode_images, pad_to_whole_seconds, require_ffmpeg
from story_shorts.project import ProjectError, find_root, load_config

SHOTS = folders.BLENDER_SHOTS
CLAY_RES = "720p"  # the keeper resolution; a 360p test take is made from the same clay
SCRIPT = Path(__file__).resolve().parent / "blender_scripts" / "render_clay.py"
GUIDE = (255, 64, 64)  # 2.39 guide lines on the contact sheet
TILE_LONG = 240  # contact sheet tile, long side in pixels
_SID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


@dataclass(frozen=True)
class ClayPaths:
    blend: Path
    dir: Path
    mp4: Path
    json: Path
    sheet: Path

    @property
    def frames(self) -> Path:
        return self.dir / "frames"

    @property
    def progress(self) -> Path:
        return self.dir / progress.FILE


def clay_paths(root, sid: str) -> ClayPaths:
    if not _SID.match(sid):
        raise ProjectError(f"{sid!r} is not a shot id; use letters, digits, - and _ (for example S04)")
    shot = Path(root) / SHOTS / sid
    clay = shot / "clay"
    return ClayPaths(shot / f"{sid}.blend", clay, clay / f"{sid}_clay.mp4", clay / "clay.json",
                     clay / f"{sid}_clay_sheet.png")


@dataclass(frozen=True)
class StillsPaths:
    dir: Path
    first: Path
    last: Path
    json: Path


def stills_paths(root, sid: str) -> StillsPaths:
    """The camera-only blocking's two drawings, beside the shot's clay folder and never inside it."""
    stills = clay_paths(root, sid).blend.parent / "stills"
    return StillsPaths(stills, stills / f"{sid}_first.png", stills / f"{sid}_last.png", stills / "stills.json")


def _rel(root, path: Path) -> str:
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _load(root, p: ClayPaths) -> dict | None:
    try:
        return _read_json(p.json)
    except ProjectError as e:
        raise ProjectError(f"{_rel(root, p.json)}: {e}") from None


def _update(root, p: ClayPaths, change) -> dict:
    """Apply `change(old)` to clay.json as it is on disk now ({} when there is none) and write what it returns,
    under the file's lock, so a render and an approval running together keep each other's fields."""
    _load(root, p)  # a clay.json that is not valid JSON is named, never replaced
    try:
        return records.update_json(p.json, change, default={}, kind=dict)
    except OSError as e:
        raise ProjectError(f"could not write {_rel(root, p.json)} ({e}); the new version is in {p.json.name}.part") from None


# ---------------------------------------------------------------- state and approval

def clay_state(root, sid: str) -> str:
    """"missing" (no clay yet), "unapproved", "stale" (the mp4 changed since approval), "review" (the mp4 is the
    approved one, but a rule or file it was built from changed since) or "approved"."""
    p = clay_paths(root, sid)
    data = _load(root, p)
    return render_state(root, data, p.mp4, _inputs_of(data))


# Recorded by an earlier version, no longer: their effect reaches a clay only through the stand-in .blend and the
# shot's .blend, which are recorded. A record that still holds one of these keys is read without it.
SHARED_SCRIPTS = (f"{folders.STANDINS}/build_standin.py", f"{folders.BLENDER_LOCATIONS}/build_set.py")


def _inputs_of(data) -> object:
    """The `inputs` record of a clay.json, without the keys that are no longer recorded (SHARED_SCRIPTS)."""
    record = (data or {}).get("inputs")
    if not isinstance(record, dict):
        return record
    return {k: h for k, h in record.items() if k not in SHARED_SCRIPTS}


def build_script_keys(root, sid: str) -> list[str]:
    """The scripts a clay is built from, as recorded inputs: every .py in the shot's own folder (each is the source
    of that folder's .blend). The shared stand-in and set scripts are not: see SHARED_SCRIPTS."""
    root = Path(root)
    shot = clay_paths(root, sid).dir.parent
    return [_rel(root, f) for f in sorted(shot.glob("*.py"))] if shot.is_dir() else []


def _is_script(root, sid: str, key: str) -> bool:
    """True for a .py in the shot's own folder."""
    shot = _rel(root, clay_paths(root, sid).dir.parent)
    return key.endswith(".py") and key.startswith(shot + "/") and "/" not in key[len(shot) + 1:]


def _is_build_file(root, sid: str, key: str) -> bool:
    """True for the shot's .blend and the scripts in the shot's folder: the inputs whose change a clay render may
    clear. The .blend settles with an identical render; a script only once the .blend was rebuilt (`unbuilt_scripts`
    keeps it until then)."""
    return key == _rel(root, clay_paths(root, sid).blend) or _is_script(root, sid, key)


def unbuilt_scripts(root, sid: str) -> list[str]:
    """The shot's scripts that changed since the approval, in the record's order."""
    record = _inputs_of(_load(root, clay_paths(root, sid)))
    return [k for k, h in (record.items() if isinstance(record, dict) else [])
            if isinstance(k, str) and _is_script(root, sid, k) and _input_hash(root, k) != h]


def clay_review(root, sid: str, route: bool = False) -> list[str]:
    """Why shot `sid`'s approved clay needs another look, in words a user can act on:
    "S04 clay: Moving in 02_references/characters/mira/character.md changed since the approval". Empty when the
    clay has no input record (approved before inputs were recorded) or nothing changed. With `route` a changed rule
    ends with what clears it (`status` prints these; `shot` and `clay` say it once, below the lines)."""
    record = _inputs_of(_load(root, clay_paths(root, sid)))
    own = {}
    for k in (record if isinstance(record, dict) else {}):
        if isinstance(k, str) and _is_script(root, sid, k):
            own[k] = (f"{k} changed since the approval; run the shot's build script again to rebuild the shot's "
                      f".blend, the way layout runs it (`story-shorts blender run <the build script> -- {sid}`), "
                      f"then render the clay again with `story-shorts clay {sid}`; an identical render clears it, "
                      "a different one needs approving again")
        elif isinstance(k, str) and _is_build_file(root, sid, k):
            own[k] = (f"{k} changed since the approval; render the clay again with `story-shorts clay {sid}` "
                      "(an identical render clears this, a different one needs approving again)")
    return [f"{sid} clay: {r}" for r in
            review_reasons(root, record, own, f"{sid}:clay" if route else None)]


def blend_only_review(root, sid: str) -> bool:
    """True when only the shot's .blend and the scripts in its folder changed, so no rule or reference needs the
    reviewer: an identical render settles the .blend, and a script once the .blend was rebuilt from it."""
    record = _inputs_of(_load(root, clay_paths(root, sid)))
    if not isinstance(record, dict):
        return False
    changed = [k for k, h in record.items() if isinstance(k, str) and _input_hash(root, k) != h]
    return bool(changed) and all(_is_build_file(root, sid, k) for k in changed)


def _shot_dirs(root) -> list[str]:
    shots = Path(root) / SHOTS
    if not shots.is_dir():
        return []
    return sorted(d.name for d in shots.iterdir()
                  if d.is_dir() and _SID.match(d.name) and (d / "clay" / "clay.json").is_file())


def review_clay(root) -> list[str]:
    """`clay_review` for every shot whose approved clay needs review, for `status`."""
    return [line for sid in _shot_dirs(root) if clay_state(root, sid) == "review"
            for line in clay_review(root, sid, route=True)]


def _shot_character_names(root, sid: str) -> list[str]:
    """The folder names of shot `sid`'s characters, found by characters.shot_characters as check-clip finds them."""
    from story_shorts import characters
    from story_shorts.check_clip import _spec
    from story_shorts.shotfile import parse_shot

    root = Path(root)
    try:
        prompt = parse_shot(root, sid).prompt
    except ProjectError:  # no prompt file: the shot's row in shots.json still lists its characters
        prompt = ""
    return [d.name for d in characters.shot_characters(root, _spec(root), sid, prompt)]


def clay_inputs(root, sid: str) -> dict:
    """What shot `sid`'s clay is built from, with sha256s: the rule sections and the stand-in of each of the shot's
    characters (found by characters.shot_characters, as check-clip finds them), the shot's .blend and the scripts in
    the shot's folder (build_script_keys). The two shared scripts (build_standin.py, build_set.py) are not recorded:
    their effect is in the stand-in .blend and the shot's .blend."""
    from story_shorts import characters

    root = Path(root)
    keys = (character_keys(root, [Path(root) / characters.CHARACTERS / n for n in _shot_character_names(root, sid)],
                          standins=True)
            + [_rel(root, clay_paths(root, sid).blend)] + build_script_keys(root, sid))
    return record_inputs(root, keys)


def stale_clay(root) -> list[str]:
    """Shots whose clay changed after it was approved, sorted."""
    return [sid for sid in _shot_dirs(root) if clay_state(root, sid) == "stale"]


def approve_clay(root, sid: str, override: str | None = None) -> str:
    """Record the sha256 of the clay mp4 as approved in clay.json.

    The clay checks (clay_check.gate) can refuse: a shot with `clay_checks` needs a fresh measurement, and must-fix
    flags refuse unless `override` (the user's reason) accepts them; the flag ids and the reason are recorded as
    `check_override`. A shot without `clay_checks` is never refused by the checks: its flags are printed."""
    from story_shorts import clay_check

    shot_fields.refuse_edit_only(root, sid)
    p = clay_paths(root, sid)
    data = _load(root, p)
    digest = _sha256(p.mp4)
    if data is None or digest is None:
        if stills_paths(root, sid).json.is_file():
            raise ProjectError(f"{sid} has only stills, which are not a clay and are never approved; a clay comes "
                               f"from story-shorts clay {sid} (without --stills)")
        raise ProjectError(f"{sid} has no clay yet; run story-shorts clay {sid}")
    if data.get("sha256") and digest != data["sha256"]:
        raise ProjectError(f"{_rel(root, p.mp4)} changed after the clay render, so clay.json no longer describes it; "
                           f"run story-shorts clay {sid} again")
    result = clay_check.gate(root, sid, override)
    if result.refuse:
        raise ProjectError(result.message)
    for line in result.warnings:
        print(f"warn  {line}")
    inputs = clay_inputs(root, sid)
    override_record = clay_check.override_record(result, override) if override and result.overridden else None

    def approve(cur: dict) -> None:
        cur["approved_hash"] = digest
        cur["inputs"] = inputs
        if override_record is not None:
            cur["check_override"] = override_record
        else:
            cur.pop("check_override", None)

    _update(root, p, approve)
    return f"approved {sid}:clay: {_rel(root, p.mp4)}"


# ---------------------------------------------------------------- render

def contact_sheet(images, out: Path, *, letterbox: str | None = None) -> Path:
    """Every drawing as a labelled tile; 2.39 guide lines on each tile when the film is letterboxed."""
    images = [Path(i) for i in images]
    with Image.open(images[0]) as first:
        w, h = first.size
    scale = TILE_LONG / max(w, h)
    tw, th = round(w * scale), round(h * scale)
    cols = 12 if h > w else 8
    rows = -(-len(images) // cols)
    sheet = Image.new("RGB", (cols * tw, rows * th), (16, 16, 16))
    draw = ImageDraw.Draw(sheet)
    bar = round((th - tw / 2.39) / 2) if letterbox else 0
    for i, path in enumerate(images):
        x, y = (i % cols) * tw, (i // cols) * th
        with Image.open(path) as im:
            sheet.paste(im.convert("RGB").resize((tw, th), Image.LANCZOS), (x, y))
        if bar > 0:
            draw.line([(x, y + bar), (x + tw - 1, y + bar)], fill=GUIDE)
            draw.line([(x, y + th - 1 - bar), (x + tw - 1, y + th - 1 - bar)], fill=GUIDE)
        draw.text((x + 3, y + 3), path.stem.split("_")[-1].lstrip("0") or "0", fill=(255, 220, 0))
    sheet.save(out)
    return Path(out)


def _unfinished(sid: str, p: ClayPaths) -> bool:
    """True when the last render of this clay was cut off or failed, so its drawings are kept for the next one (the
    render itself drops them when what they were made from changed). That includes drawings Blender finished after
    the command itself was stopped: no clay.json was written after them. A render still running is refused."""
    record = progress.read(p.progress)
    if not record:
        return False
    if record.get("state") == "done":
        return not p.json.is_file() or p.json.stat().st_mtime < record.get("updated", 0)
    refuse_running(record, f"the clay render of {sid}")
    return True


def refuse_running(record: "dict | None", render: str) -> None:
    """Refuse to start `render` while its progress.json `record` says a process is still at it."""
    if record and record.get("state") == "running" and not progress.is_interrupted(record):
        raise ProjectError(f"{render} is still running (process {record.get('pid')}, {record.get('frames_done')} of "
                           f"{record.get('frames_total')} frames done); wait for it, or stop that process first")


def _clear_frames(frames: Path, keep_drawings: bool = False) -> None:
    if frames.is_dir():
        drawings = [] if keep_drawings else frames.glob("clay_*.png")
        for old in [*drawings, frames / "render.json", frames / "measure.json", frames / "measure-spec.json"]:
            old.unlink(missing_ok=True)


def _write_measure_spec(root, sid: str, frames: Path) -> Path:
    """`frames/measure-spec.json`: the characters to measure and the exclude globs of the shot's `clay_checks`.
    A problem reading either is printed and never stops the render: the measurement then lacks it."""
    from story_shorts import clay_check

    names: list[str] = []
    exclude: list[str] = []
    try:
        names = _shot_character_names(root, sid)
        raw = clay_check.shot_intents_raw(root, sid)
        if isinstance(raw, dict) and isinstance(raw.get("exclude"), list):
            exclude = [g for g in raw["exclude"] if isinstance(g, str) and g.strip()]
    except ProjectError as e:
        print(f"warn  {sid}: the clay measurement cannot read the shot's characters ({e})")
    frames.mkdir(parents=True, exist_ok=True)
    path = frames / "measure-spec.json"
    path.write_text(json.dumps({"characters": names, "exclude": exclude}, indent=1), encoding="utf-8")
    return path


def _record_measurement(root, sid: str, p: ClayPaths, data: dict) -> None:
    """Store `frames/measure.json` as qc/clay/<sid>.json, bound to the clay just written. No measure.json (a render
    that did not measure) writes nothing. A measurement error or a malformed `clay_checks` is a printed warning:
    the render is never thrown away."""
    from story_shorts import clay_check

    try:
        measure = _read_json(p.frames / "measure.json")
    except ProjectError as e:
        measure = {"error": str(e)}
    if not isinstance(measure, dict):
        return
    _report, warning = clay_check.record_measurement(
        root, sid, measure, clay_sha256=data["sha256"], blend_sha256=_sha256(p.blend))
    if warning:
        print(f"warn  {warning}")


def clay_kind(data: dict | None) -> str:
    """"colour" when a clay.json record says so; no record, no key or any other value reads "grey"."""
    return "colour" if isinstance(data, dict) and data.get("clay_kind") == "colour" else "grey"


def _values_file(root) -> Path:
    """The clay values file, checked; a ProjectError names what is wrong with it."""
    values = Path(root) / clay_values.VALUES
    problems = clay_values.check_spec(clay_values.load(values))
    if problems:
        raise ProjectError(f"{clay_values.VALUES}: " + "; ".join(problems))
    return values


def _clear_stills(p: StillsPaths) -> None:
    """Remove an earlier pair, so a failed render never leaves it looking current."""
    for f in (p.first, p.last, p.json):
        f.unlink(missing_ok=True)


def run_stills(root, sid: str, *, runner=None) -> StillsPaths:
    """Render the first and last frame of shot `sid`'s camera in the clay look: a camera-only blocking for a
    `frames` shot, still camera or moving. No encode, no measurement, no clay.json: these are never a clay."""
    root = Path(root)
    blend = clay_paths(root, sid).blend
    s = stills_paths(root, sid)
    if not blend.is_file():
        raise ProjectError(f"{_rel(root, blend)} not found; build the shot's camera-only blocking first "
                           "(layout skill, stage 9)")
    values = _values_file(root)
    cfg = load_config(root)
    _clear_stills(s)
    args = ["--out", s.dir.resolve(), "--aspect", cfg.aspect, "--res", CLAY_RES, "--values", values.resolve(),
            "--stills", sid]
    kw = {} if runner is None else {"runner": runner}
    code = blender.run_blender(root, SCRIPT, blend.resolve(), args, **kw)
    if code != 0:
        raise ProjectError(f"the stills render of {sid} failed (Blender exit code {code}); "
                           "see Blender's message above")
    if not (s.first.is_file() and s.last.is_file() and isinstance(_read_json(s.json), dict)):
        raise ProjectError(f"the stills render of {sid} wrote no stills to {_rel(root, s.dir)}")
    return s


def run_clay(root, sid: str, *, ones: bool = False, runner=None) -> Path:
    """Render, encode, pad and record the clay of shot `sid`; returns the padded mp4."""
    root = Path(root)
    p = clay_paths(root, sid)
    if not p.blend.is_file():
        raise ProjectError(f"{_rel(root, p.blend)} not found; block the shot in Blender first")
    values = _values_file(root)
    cfg = load_config(root)
    require_ffmpeg()  # before a render that can take minutes
    _clear_frames(p.frames, keep_drawings=_unfinished(sid, p))
    spec_file = _write_measure_spec(root, sid, p.frames)
    args = ["--out", p.frames.resolve(), "--aspect", cfg.aspect, "--res", CLAY_RES, "--values", values.resolve(),
            "--measure-spec", spec_file.resolve(), "--progress", p.progress.resolve()]
    if ones:
        args.append("--ones")
    kw = {} if runner is None else {"runner": runner}
    code = blender.run_blender(root, SCRIPT, p.blend.resolve(), args, **kw)
    if code != 0:
        raise ProjectError(f"the clay render of {sid} failed (Blender exit code {code}); see Blender's message above")
    info = _read_json(p.frames / "render.json")
    images = sorted(p.frames.glob("clay_*.png"))
    if info is None or not images:
        raise ProjectError(f"the clay render of {sid} wrote no drawings to {_rel(root, p.frames)}")
    frames = int(info["frames"])
    real, new = p.dir / f"{sid}_clay_real.mp4", p.dir / f"{sid}_clay_new.mp4"
    try:  # encode beside the old clay and swap at the end, so a failed encode leaves approved clay untouched
        encode_images(images, real, hold=int(info["step"]), frames=frames)
        encoded = clip_frames(real)
        if encoded != frames:
            raise ProjectError(f"the clay of {sid} encoded to {encoded} frames, not {frames}")
        real_s, padded_s = pad_to_whole_seconds(real, new)
        try:
            os.replace(new, p.mp4)
        except OSError as e:  # Windows: the old clay is open in a player
            raise ProjectError(f"could not replace {_rel(root, p.mp4)} ({e}); close anything that has it open "
                               "and run the clay command again") from None
    finally:
        real.unlink(missing_ok=True)
        new.unlink(missing_ok=True)
    contact_sheet(images, p.sheet, letterbox=cfg.letterbox)
    sha = _sha256(p.mp4)
    data = _update(root, p, lambda old: _rendered_record(root, sid, p, old, real_s, padded_s, frames, info, sha))
    _record_measurement(root, sid, p, data)
    return p.mp4


def _rendered_record(root, sid: str, p: ClayPaths, old: dict, real_s, padded_s, frames, info: dict, sha) -> dict:
    """The clay.json of a fresh render: the render's own fields, with the approval of `old` that still holds."""
    data = {"shot": sid, "real_s": real_s, "padded_s": padded_s, "fps": FPS, "frames": frames,
            "renderer": info["renderer"], "lighting": info.get("lighting", "studio"),
            "clay_kind": clay_kind(info), "sha256": sha}
    if old.get("approved_hash"):
        data["approved_hash"] = old["approved_hash"]
        if "inputs" in old:  # the record goes with the approval it belongs to, so the two never disagree
            data["inputs"] = old["inputs"]
            if data["sha256"] == old["approved_hash"] and isinstance(data["inputs"], dict):
                # The same clay came out of this .blend, frame for frame; Blender writes new bytes on every save,
                # so record the .blend as it is now. A script is recorded as it is now only when the .blend changed
                # too (the script was run): this render never runs a script, so with the .blend as it was, the
                # script's change has not reached the clay. Every other input still needs the reviewer.
                blend = _rel(root, p.blend)
                rebuilt = blend in data["inputs"] and _input_hash(root, blend) != data["inputs"][blend]
                mine = [k for k in data["inputs"] if isinstance(k, str) and (
                    k == blend or (rebuilt and _is_script(root, sid, k)))]
                data["inputs"] = {**data["inputs"], **record_inputs(root, mine)}
                if "check_override" in old:  # the same clay, so the user's acceptance of its flags still holds
                    data["check_override"] = old["check_override"]
    return data


# ---------------------------------------------------------------- CLI

def register(sub) -> None:
    p = sub.add_parser("clay", help="Render a shot's value-coded clay pass from its Blender blocking (free, headless).")
    p.add_argument("shot", help=f"the shot id, e.g. S04 (renders {folders.BLENDER_SHOTS}/S04/S04.blend)")
    p.add_argument("--ones", action="store_true", help="render every frame, for fast action (default: on twos)")
    p.add_argument("--stills", action="store_true",
                   help="render only the shot camera's first and last frame (a camera-only blocking for a frames "
                        "shot: no clay, no measurement, nothing to approve)")


def run(args) -> int:
    from story_shorts import clay_check

    root = find_root()
    shot_fields.refuse_edit_only(root, args.shot)
    if args.stills:
        return _run_stills(root, args)
    mp4 = run_clay(root, args.shot, ones=args.ones)
    p = clay_paths(root, args.shot)
    data = _read_json(p.json) or {}
    print(f"Clay {args.shot}: {_rel(root, mp4)} ({data.get('real_s', 0):.2f} s, padded to {data.get('padded_s')} s; "
          f"{data.get('renderer')}, {data.get('lighting')} lighting, on {'ones' if args.ones else 'twos'})")
    print(f"Contact sheet: {_rel(root, p.sheet)}")
    must = _print_checks(root, args.shot)
    bad = _intent_problem(root, args.shot)
    approve = (f"Fix the shot's clay_checks first ({bad}); approve refuses until then." if bad else
               f"Fix {must} must-fix first (the blocking, a size, a turn or a shared grey or colour), then render again with "
               f"`story-shorts clay {args.shot}`." if must else
               f"Check the sheet against the camera plan; after the user's yes: story-shorts approve {args.shot}:clay")
    state = clay_state(root, args.shot)
    if state == "approved":
        print("Identical to the approved clay: still approved.")
        late = len(clay_check.uncovered_now(root, args.shot))
        if late:
            print(f"The approval predates {late} of the must-fix flags above: it stands, but have the reviewer "
                  "look at them.")
    elif state == "review":
        print("Identical to the approved clay, but it was built from inputs that changed:")
        for line in clay_review(root, args.shot):
            print(f"  {line}")
        scripts = unbuilt_scripts(root, args.shot)
        if scripts:
            print(f"The .blend was not rebuilt from the changed script ({', '.join(scripts)}), so this render "
                  "shows nothing of the change: run the shot's build script again to rebuild the .blend, the way "
                  f"layout runs it (`story-shorts blender run <the build script> -- {args.shot}`), then render the "
                  f"clay again with `story-shorts clay {args.shot}`.")
        if must or bad:
            print(approve)
        elif not blend_only_review(root, args.shot):
            print(f"Have the reviewer check it against the change; after the user's yes: story-shorts approve {args.shot}:clay")
    else:
        if state == "stale":
            print("This replaces approved clay; it needs approving again.")
        print(approve)
    return 0


def _shot_seconds(root, sid: str) -> "float | None":
    """The `dur` in seconds of shot `sid`'s row in shots.json, or None when there is no row, no plain-seconds dur
    or no readable shots.json (the length warning is advice; it never fails the render)."""
    from story_shorts.check_clip import _spec

    try:
        rows = _spec(root)["shots"]
    except ProjectError:
        return None
    for row in rows:
        if isinstance(row, dict) and row.get("id") == sid:
            m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*s?\s*", str(row.get("dur", "")))
            return float(m.group(1)) if m else None
    return None


def _run_stills(root, args) -> int:
    if args.ones:
        raise ProjectError("--stills renders the first and last frame only; leave out --ones")
    sid = args.shot
    s = run_stills(root, sid)
    info = _read_json(s.json) or {}
    first, last = info.get("frames", [1, 1])
    with Image.open(s.first) as im:
        width, height = im.size
    print(f"Stills {sid}: frame {first} and frame {last} of the shot camera, {width} x {height} "
          f"({info.get('renderer')}, {info.get('lighting')} lighting)")
    print(f"  {_rel(root, s.first)}")
    print(f"  {_rel(root, s.last)}")
    at = info.get("camera_at") or [None, None]
    if info.get("camera_moves"):
        print(f"The camera moves between the two frames: {tuple(at[0])} at frame {first}, "
              f"{tuple(at[1])} at frame {last}.")
    else:
        print(f"The camera is the same at frame {first} and frame {last}, so the two stills match. "
              "If the shot should move the camera, key the move in the .blend and render again.")
    seconds = _shot_seconds(root, sid)
    count = last - first + 1
    want = round(seconds * FPS) if seconds is not None else None
    if want and count != want:
        print(f"warn  {sid}: the blocking runs frames {first} to {last} ({count} frames); the shot is {seconds:g} s, "
              f"{want} frames; the last still is not the frame the restyle model will hold. "
              f"Set frame_end to {first + want - 1} and render again.")
    print("These are not a clay: nothing is measured or approved, and `story-shorts shot` never reads them. "
          "Attach them to the frame jobs (camera skill, \"Frames from the shot camera\").")
    return 0


def _intent_problem(root, sid: str) -> "str | None":
    """The ProjectError text when the shot's `clay_checks` is malformed, else None."""
    from story_shorts import clay_check

    try:
        clay_check.shot_intents(root, sid)
    except ProjectError as e:
        return str(e)
    return None


def _print_checks(root, sid: str) -> int:
    """Print what the measurement found (one line per character, then the check flags); returns the number of
    must-fix flags. Prints nothing when the render was not measured."""
    from story_shorts import clay_check

    try:
        report = clay_check.load_report(root, sid)
    except ProjectError:
        return 0
    if not report or report.get("measured") is not True:
        return 0
    for line in clay_check.character_lines(report):
        print(line)
    checks = report.get("checks") or {}
    flags = checks.get("flags", [])
    must = [f for f in flags if f.get("severity") == clay_check.HIGH]
    if checks.get("error"):
        return 0  # the malformed clay_checks message was printed with the render
    print(f"Clay checks {sid}: {len(must)} must-fix, {len(flags) - len(must)} should-fix "
          f"({_rel(root, clay_check.qc_path(root, sid))})")
    for f in flags:
        print(f"  {'must-fix' if f.get('severity') == clay_check.HIGH else 'should-fix'}: {f['message']}")
        if f.get("fix"):
            print(f"    Fix: {f['fix']}")
    for note in checks.get("notes", []):
        print(f"  note: {note}")
    return len(must)
