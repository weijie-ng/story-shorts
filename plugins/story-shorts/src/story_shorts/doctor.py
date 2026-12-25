"""`story-shorts doctor`: check the machine and the project setup."""
import importlib.util
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from story_shorts import __version__, comfy, gitignore, model_table, shot_fields, spend, video_inputs, video_models
from story_shorts.project import ProjectError, find_root, load_config, load_key

_IMPORTS = (
    ("google.genai", "pip install google-genai"),
    ("PIL", "pip install pillow"),
    ("numpy", "pip install numpy"),
    ("cv2", "pip install opencv-python-headless"),
)


@dataclass
class Check:
    name: str
    ok: bool
    fix: str
    warn: bool = False  # optional, but this film needs it and does not have it: a mark, never a failure


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _stage_table_check(root: Path) -> Check:
    """The table must have the current stages. The older-table message is for a table that can be read and whose
    rows are not the current stages. Any other fault (no file, a row that cannot be read, an unknown status word in
    a current table) shows the error `status` prints."""
    from story_shorts.status import OLD_TABLE, _read_production, parse_production, table_matches

    name = f"stage table matches story-shorts {__version__}"
    try:
        return Check(name, table_matches(_read_production(root)), OLD_TABLE)
    except ProjectError as e:
        try:
            older = not table_matches(parse_production((root / "production.md").read_text(encoding="utf-8"),
                                                       check_status=False))
        except (ProjectError, OSError, UnicodeDecodeError):
            older = False  # the file is missing or the table itself cannot be read
        return Check(name, False, OLD_TABLE if older else str(e))


def _layout_check(root: Path) -> Check:
    from story_shorts import migrate

    problem = migrate.layout_report(root)
    return Check(f"folder names match story-shorts {__version__}", not problem, problem)


def _gitignore_checks(root: Path) -> list[Check]:
    """What the film's git would take and should not. Marks, never a failure: what is in git is the user's."""
    lines = gitignore.missing(root)
    if not lines:
        checks = [Check(".gitignore keeps the API key and real people's photos and checks out of git", True, "")]
    else:
        fix = gitignore.unreadable(root) or ("add them, or run `story-shorts migrate`, which with no folder to rename "
                                           "changes only .gitignore")
        checks = [Check(f".gitignore lacks {len(lines)} line(s) ({fix}):\n"
                        + "\n".join(f"    {line}" for line in lines), True, "", warn=True)]
    if paths := gitignore.tracked(root):
        checks.append(Check(gitignore.tracked_message(paths), True, "", warn=True))
    return checks


def _blender_check(root: Path | None) -> Check:
    from story_shorts import blender

    fix = "install Blender 5.2 or newer, or set [blender] path in story-shorts.toml"
    ok = False
    try:
        cfg = load_config(root) if root is not None else None
        ok = blender.blender_version(blender.find_blender(cfg)) >= (5, 2)
    except Exception:
        pass
    return Check("blender >= 5.2", ok, fix)


def _face_checks(root: Path) -> list[Check]:
    """face_hooks' lines, the ones about something missing marked: the face models, and what a real person lacks."""
    from story_shorts import face_hooks  # lazy: nothing for a film with no face to check

    lines = face_hooks.doctor_checks(root)
    if not lines:
        return []
    from story_shorts import faces, film_facts

    missing, people = faces.model_problems(), film_facts.real_people(root)
    return [Check(name, ok, fix, warn=bool(missing) if name.startswith("face models") else name.split(":")[0] in people)
            for name, ok, fix in lines]


def run_checks(root: Path | None) -> list[Check]:
    checks = [Check(f"python >= 3.10 ({sys.executable})", sys.version_info >= (3, 10), "install Python 3.10 or newer"),
              Check("uv", shutil.which("uv") is not None,
                    "install uv (https://docs.astral.sh/uv/getting-started/installation/); the plugin's "
                    "story-shorts command runs through it")]
    for tool in ("ffmpeg", "ffprobe"):
        checks.append(Check(tool, shutil.which(tool) is not None, f"install ffmpeg (it provides {tool}) and put it on PATH"))
    for mod, fix in _IMPORTS:
        checks.append(Check(f"import {mod}", _has_module(mod), fix))
    checks.append(_blender_check(root))
    if root is not None:
        try:
            load_key(root)
            key = Check("GEMINI_API_KEY", True, "")
        except ProjectError:
            key = Check("GEMINI_API_KEY", False, "add GEMINI_API_KEY=... to the project's .env file")
        checks.append(key)
        try:
            cfg = load_config(root)
        except ProjectError:
            cfg = None
        if cfg is not None:
            try:
                keys = model_table.keys_for(cfg.models)  # the key of every backend the film's models name
                notes = model_table.unrecorded_notes(cfg.models)
            except model_table.UnknownModel as e:  # a "/" video model with no record
                keys, notes = [], []
                checks.append(Check("[models] video", False, str(e)))
            if shot_fields.has_driver_shot(root):  # only then: a film with none needs no key for the driver model
                try:
                    driver = video_models.driver_record(cfg)
                    keys += [k for k in [driver.key_env] if k not in keys]
                    if driver.edit_needs_url:
                        from story_shorts import source_host

                        checks.append(Check(*source_host.doctor_line()))
                except ProjectError as e:
                    checks.append(Check("[models] driver", False, str(e)))
            checks += [Check(note, True, "") for note in notes]  # said, so a typo is visible
            for key_env in keys:
                if key_env == "GEMINI_API_KEY":
                    continue  # checked above: the TTS and the review need it whatever the models are
                try:
                    load_key(root, key_env)
                    ok = True
                except ProjectError:
                    ok = False
                checks.append(Check(key_env, ok, f"add {key_env}=... to the project's .env file"))
        checks.append(_stage_table_check(root))
        checks.append(_layout_check(root))
        checks += _gitignore_checks(root)
        checks += _face_checks(root)
    checks += [Check(line, True, "") for line in comfy.doctor_lines(root)]  # optional: never a failure
    return checks


PROBE_LINE = "Ready."
PROBE_TTS_SECONDS = 12  # a guess at how long the short line runs, for the estimate only
IMAGE_PROBE_PROMPT = "A small orange square on a plain dark ground. No text."
GEN_PROBE_PROMPT = "A small orange square slides slowly to the right on a plain dark ground. No speech."
_CHANGED = "the request the API accepts may have changed; check for a story-shorts update"


def restyle_probe(rec) -> tuple:
    """(seconds, resolution) of the restyle probe: the restyle model's shortest clip at its cheap resolution."""
    return rec.min_s, rec.test_res


def frames_probe(rec) -> tuple:
    """(seconds, resolution) of the frames probe: the film's video model's shortest clip at its cheap resolution."""
    return rec.min_s, rec.test_res


def image_probe_size(model: str) -> str:
    """The size of the image probe: the cheapest size the image model's record lists pixel sizes for, so the probe can
    check (or measure) what the record lists; with no pixel list, the cheapest size it prices ("1K" for a model with none)."""
    rec = model_table.image_model(model)
    listed = {s: rec.sizes[s] for s in rec.sizes_px if s in rec.sizes} or rec.sizes
    if listed:
        return min(listed, key=listed.get)
    return next(iter(rec.sizes_px), "1K")  # a pixel list with no prices: its first size, billed at the flat price


def _probe_clip(aspect: str, out: Path, seconds: int, res: str) -> Path:
    """A clip of `seconds` in the film's shape at `res`: a bright square moving across a plain ground."""
    from story_shorts import media

    w, h = _probe_size(aspect, res)
    media._ffmpeg(["-f", "lavfi", "-i", f"color=c=0x303a44:s={w}x{h}:r=24:d={seconds}",
                   "-f", "lavfi", "-i", f"color=c=0xf0b030:s={w // 5}x{w // 5}:r=24:d={seconds}",
                   "-filter_complex", f"[0][1]overlay=x='t*{w // 4}':y='{h // 2}+{h // 6}*sin(3*t)'",
                   "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(out)])
    return out


def _billed_note(video) -> str:
    """". The call was billed (US$x, interaction <id>)" (or "no interaction id" in place of the id) to append to a
    probe's failure text when a paid call gave no video, or "" when nothing was billed. The spend line is written by
    record_billed_failure."""
    billed = getattr(video, "billed", None)
    if not billed:
        return ""
    iid = getattr(video, "last_id", None)
    return f". The call was billed (US${billed:.3f}, {'interaction ' + str(iid) if iid else 'no interaction id'})"


def _restyle_probe(root: Path, cfg, video, tmp: Path) -> Check:
    """One restyle-model edit of the synthetic clip, as a clay restyle sends it. Its spend line is written first, before
    anything that can fail, since the call is paid either way."""
    from story_shorts import conformance, shot, spend, stored_requests
    from story_shorts.backends import video_backend_for

    if cfg.backend != "api":
        return _not_applicable("restyle", cfg)
    rec = video_models.restyle_record(cfg)
    seconds, res = restyle_probe(rec)
    family = rec.family.lower()
    name = f"{family} edit ({video_models.restyle_model(cfg)}, {seconds} s at {res})"
    item = f"{family}-edit-probe_{res}"
    try:
        video = video or video_backend_for(video_models.restyle_cfg(cfg), root)
        clip = _probe_clip(cfg.aspect, tmp / "probe.mp4", seconds, res)
    except Exception as e:
        return Check(name, False, f"{e}; {_CHANGED}")
    out = tmp / "probe_edit.mp4"
    try:
        with spend.reserve(root, cfg, spend.estimate_edit(cfg, seconds, res), item):
            try:
                cost = video.edit(clip, "Restyle as a flat paper cut-out; keep the shape and the motion.", res, out)
            except Exception as e:  # a call can raise after it was billed
                shot.record_billed_failure(root, "doctor", item, video, recover_hint=False)
                return Check(name, False, f"{e}{_billed_note(video)}; {_CHANGED}")
            if cost is None:
                shot.record_billed_failure(root, "doctor", item, video, recover_hint=False)
                return Check(name, False, f"no video came back (the message above has the API's error)"
                                          f"{_billed_note(video)}; {_CHANGED}")
            spend.record(root, "doctor", item, cost, f"{cfg.backend}, probe{shot.shape_note(video)}",
                         extra=stored_requests.spend_extra(video))
            stored_requests.forget(root, cfg, video)
    except ProjectError as e:  # the cap refused the call: nothing was paid
        return Check(name, False, str(e))
    try:
        result = conformance.check_video(out, cfg.aspect, model=rec, res=res)
        size = result.refused
    except Exception:
        result, size = None, "unreadable"
    if size == "unreadable":
        return Check(name, False, f"the video came back {size}, not {cfg.aspect}; {_CHANGED}")
    if size:  # the API took the request, and an edit's output shape varies from call to call
        return Check(name, False, f"the video came back {size}, not {cfg.aspect}. The API accepted the request; an "
                                  f"{rec.family} edit sometimes comes back in the wrong shape, so one wrong shape does "
                                  "not show a change")
    _print_px_note(rec, res, cfg.aspect, result)
    return Check(name, True, "")


def _probe_size(aspect: str, res: str) -> tuple:
    """(width, height) of `res` in the film's shape, even sides: 480p in 9:16 is 480x854."""
    short = int(res.rstrip("p"))
    long = round(short * 16 / 9 / 2) * 2
    return (short, long) if aspect == "9:16" else (long, short)


def _frames_probe(root: Path, cfg, video, tmp: Path) -> Check:
    """One shortest, cheapest clip from the film's video model (Omni or another) from a first frame, as a Frames shot sends it
    (so the frame_images form is proved too). Its spend line is written first, before anything that can fail, since the call is paid either way."""
    from story_shorts import conformance, shot, spend, stored_requests
    from story_shorts.backends import ROLES_ONE, video_backend_for

    try:
        caps = video_models.video_model_for(cfg, "frames")
    except ProjectError as e:  # backend = "gflow" with a model that is not Omni: no call, no spend
        return Check("frames probe", False, str(e))
    if cfg.backend != "api":
        return _not_applicable("frames", cfg)
    seconds, res = frames_probe(caps)
    family = caps.family.lower()
    name = f"{family} frames ({cfg.models['video']}, {seconds} s at {res})"
    item = f"{family}-probe_{res}"
    try:
        video = video or video_backend_for(cfg, root)
        from PIL import Image

        frame = tmp / "probe_frame.png"
        Image.new("RGB", _probe_size(cfg.aspect, res), (48, 58, 68)).save(frame)
    except Exception as e:
        return Check(name, False, f"{e}; {_CHANGED}")
    out = tmp / "probe_generation.mp4"
    try:
        with spend.reserve(root, cfg, spend.estimate_video(cfg, seconds, res), item):
            try:
                video_inputs.guard(root, [frame])
                cost = video.generate(GEN_PROBE_PROMPT, [frame], ROLES_ONE, res, seconds, out)
            except Exception as e:  # a call can raise after it was billed
                shot.record_billed_failure(root, "doctor", item, video, recover_hint=False)
                return Check(name, False, f"{e}{_billed_note(video)}; {_CHANGED}")
            if cost is None:
                shot.record_billed_failure(root, "doctor", item, video, recover_hint=False)
                return Check(name, False, f"no video came back (the message above has the API's error)"
                                          f"{_billed_note(video)}; {_CHANGED}")
            spend.record(root, "doctor", item, cost, f"{cfg.backend}, probe{shot.shape_note(video)}",
                         extra=stored_requests.spend_extra(video))
            stored_requests.forget(root, cfg, video)
    except ProjectError as e:  # the cap refused the call: nothing was paid
        return Check(name, False, str(e))
    try:
        result = conformance.check_video(out, cfg.aspect, model=caps, res=res)
        size = result.refused
    except Exception:
        result, size = None, "unreadable"
    if size:
        return Check(name, False, f"the video came back {size}, not {cfg.aspect}; {_CHANGED}")
    _print_px_note(caps, res, cfg.aspect, result)
    return Check(name, True, "")


def _print_px_note(rec, label: str, aspect: str, result) -> None:
    """After a probe measured a result (an image at a size label, a video at a resolution): say when the record's list
    of sizes does not cover what came back, and print the entry that would record it. A note, never a failure: the list
    is the record's to correct. Says nothing for a record with no pixel list at all (a legacy name)."""
    measured = result.got.get("size") if result is not None else None
    if not measured or getattr(rec, "legacy", False):
        return
    listed = model_table.listed_px(rec, label, aspect)
    if listed and not result.got.get("size_unverified") and "size" not in result.off:
        return  # the record lists this size and the result is one of them
    if listed:
        print(f"note: the {label} {aspect} result came back {measured}; the record lists "
              f"{' or '.join(f'{a}x{b}' for a, b in listed)} ({rec.px_source}).")
    else:
        print(f"note: the record lists no {label} {aspect} size; the probe measured {measured}.")
    w, h = measured.split("x")
    print(f"      To record it, set in model_table.py: sizes_px[{label!r}][{aspect!r}] = (({w}, {h}),)")


def _image_probe(root: Path, cfg, images, tmp: Path) -> Check:
    """One image from the film's image model at the cheapest size its record lists pixel sizes for, as an image job sends it. Its spend line is written first,
    before the image is read, since the call is paid either way. A shape that is not the film's fails the line: the job
    sets the shape, so a miss means the request changed."""
    import io

    from story_shorts import conformance
    from story_shorts.backends import image_backend_for

    model = cfg.models["image"]
    size = image_probe_size(model)
    name = f"image ({model}, {size})"
    try:
        images = images or image_backend_for(model, root)
    except Exception as e:
        return Check(name, False, f"{e}; {_CHANGED}")
    try:
        with spend.reserve(root, cfg, spend.estimate_image(cfg, model, size), "image-probe"):
            try:
                data, usd = images.generate(model, [], IMAGE_PROBE_PROMPT, cfg.aspect, size)
            except Exception as e:  # nothing came back, so nothing is known to be billed
                return Check(name, False, f"{e}; {_CHANGED}")
            try:
                from PIL import Image

                with Image.open(io.BytesIO(data)) as img:
                    w, h = img.size
            except Exception as e:  # billed, and not an image
                spend.record(root, "doctor", "image-probe", usd, f"{model}, probe; billed, the result was not an image")
                return Check(name, False, f"the result was not a readable image ({type(e).__name__}); {_CHANGED}")
            spend.record(root, "doctor", "image-probe", usd, f"{model}, probe, {w}x{h}")
    except ProjectError as e:  # the cap refused the call: nothing was paid
        return Check(name, False, str(e))
    rec = model_table.image_model(model)
    result = conformance.check_image(w, h, cfg.aspect, rec, size)
    if "shape" in result.off:
        return Check(name, False, f"the image came back {w}x{h}, not {cfg.aspect}; the job sets the shape, so the "
                                  f"request may have changed; check for a story-shorts update")
    _print_px_note(rec, size, cfg.aspect, result)
    return Check(name, True, "")


def _tts_probe(root: Path, cfg, tts, tmp: Path) -> Check:
    """One short line spoken in the film's TTS model and default voice."""
    from story_shorts import spend
    from story_shorts.backends import tts_backend_for
    from story_shorts.narrate import DEFAULT_VOICE

    model = cfg.models["tts"]
    name = f"tts ({model}, voice {DEFAULT_VOICE})"
    try:
        tts = tts or tts_backend_for(cfg, root)
    except Exception as e:
        return Check(name, False, f"{e}; {_CHANGED}")
    try:
        with spend.reserve(root, cfg, PROBE_TTS_SECONDS * cfg.prices["tts_per_s"], "tts-probe"):
            try:
                cost = tts.speak(PROBE_LINE, DEFAULT_VOICE, "neutral", tmp / "probe.wav")
            except Exception as e:  # the backend's own ProjectError too: the request may have changed
                return Check(name, False, f"{e}; {_CHANGED}")
            spend.record(root, "doctor", "tts-probe", cost, f"{model}, one short line")
    except ProjectError as e:  # the cap refused the call: nothing was paid
        return Check(name, False, str(e))
    return Check(name, True, "")


def _not_applicable(route: str, cfg) -> Check:
    """The line of a route whose probe does not run on this backend (Google Flow takes no API call)."""
    return Check(f"{route} probe does not apply to the {cfg.backend} backend", True, "")


@dataclass(frozen=True)
class Probe:
    """One paid route's probe. `run(root, cfg, backend, tmp)` makes the call and returns its Check; `estimate(cfg)` is
    the dry run's (label, US$), or None when the probe does not run on this backend. The dry run and the real run
    read the same table, so they cannot list different calls."""
    run: Callable
    estimate: Callable
    what: str  # what it sends, for the --route help
    always: bool = False  # a film always uses this route, whatever its shots (a shot's route adds the others)


def _restyle_estimate(cfg):
    if cfg.backend != "api":
        return None
    rec = video_models.restyle_record(cfg)
    seconds, res = restyle_probe(rec)
    return (f"{rec.family.lower()} edit probe, {seconds} s at {res} ({video_models.restyle_model(cfg)})",
            spend.estimate_edit(cfg, seconds, res))


def _frames_estimate(cfg):
    if cfg.backend != "api":
        return None
    caps = video_models.video_model(cfg.models["video"])
    seconds, res = frames_probe(caps)
    return (f"{caps.family.lower()} frames probe, {seconds} s at {res} ({cfg.models['video']})",
            spend.estimate_video(cfg, seconds, res))


def _image_estimate(cfg):
    model, size = cfg.models["image"], image_probe_size(cfg.models["image"])
    return f"image probe, one {size} image ({model})", spend.estimate_image(cfg, model, size)


def _tts_estimate(cfg):
    return f"tts probe, one short line ({cfg.models['tts']})", PROBE_TTS_SECONDS * cfg.prices["tts_per_s"]


# The paid routes a film can use, each with its one probe. conformance.TASK_ROUTE names a route for every task, and
# tests/test_conformance.py fails when a route has no probe here: a new paid route joins in one row.
PROBES = {
    "restyle": Probe(_restyle_probe, _restyle_estimate, "an edit of a short synthetic clip, as a clay restyle sends it"),
    "frames": Probe(_frames_probe, _frames_estimate, "the shortest clip of the film's video model from a first frame"),
    "image": Probe(_image_probe, _image_estimate, "one image at the cheapest size the film's image model lists pixel sizes for", always=True),
    "tts": Probe(_tts_probe, _tts_estimate, "one short line in the film's TTS model", always=True),
}


def film_routes(root: Path) -> list:
    """The routes of PROBES the film uses, in PROBES order: a shot's route (`blender` restyles, `frames` makes a clip from
    frames, and so does a grouped shot) from 05_prompts/shots.json, and always the image and TTS routes. A film with no
    shots yet, or a shots.json that cannot be read, could use any route, so every route is listed."""
    from story_shorts import look_light

    spec = look_light.read_spec(root)
    shots = [look_light.merged(spec, sid) for sid in look_light.order(spec)]  # skips an item that is not a shot
    if not shots:
        return list(PROBES)
    used = {r for r, probe in PROBES.items() if probe.always}
    for shot in shots:
        if shot_fields.is_edit_only(shot):  # made in the cut: no model is called for it
            continue
        route = "frames" if shot.get("group") else shot.get("route", "blender")
        if isinstance(route, str) and route in video_models.ROUTE_ROLE:  # a route no table names is the prompts check's to refuse
            used.add(video_models.ROUTE_ROLE[route])
    return [r for r in PROBES if r in used]


def _routes(root: Path, route: "str | None") -> list:
    if route is None:
        return film_routes(root)
    if route not in PROBES:
        raise ProjectError(f"--route {route!r} is not a route; use one of {', '.join(PROBES)}")
    return [route]


def live_probes(root: Path, *, route: "str | None" = None, **backends) -> list[Check]:
    """The paid probes of the routes the film uses (`route` names one instead), each a Check. A backend is injectable
    per route, by the route's name (`image=...`), so tests reach no API. Files go in a temporary folder that is
    removed afterwards."""
    import tempfile

    unknown = sorted(set(backends) - set(PROBES))
    if unknown:
        raise TypeError(f"live_probes has no route {unknown[0]!r}; the routes are {', '.join(PROBES)}")
    cfg = load_config(root)
    with tempfile.TemporaryDirectory(prefix="story-shorts-doctor-") as d:
        return [PROBES[r].run(root, cfg, backends.get(r), Path(d)) for r in _routes(root, route)]


def live_estimate(root: Path, route: "str | None" = None) -> str:
    """The cost gate's text for `doctor --live --dry-run`: the same routes, from the same table, as `live_probes`."""
    from story_shorts import spend

    cfg = load_config(root)
    lines = [e for e in (PROBES[r].estimate(cfg) for r in _routes(root, route)) if e is not None]
    return spend.format_estimate(lines, root, cfg)


def register(sub) -> None:
    p = sub.add_parser("doctor", help="Check uv, ffmpeg, Blender, Python packages, API key and project files.")
    p.add_argument("--live", action="store_true",
                   help="also make small paid calls to check the requests still work: one for each route the film uses "
                        f"({', '.join(PROBES)}); see --route")
    p.add_argument("--route", choices=list(PROBES),
                   help="with --live: probe only this route. " + "; ".join(f"{r}: {p.what}" for r, p in PROBES.items()))
    p.add_argument("--dry-run", action="store_true", help="with --live: print the planned calls and the estimate; send nothing")


def _skip_reason(root: Path | None, checks: list[Check], basics: bool = True) -> str:
    """Why the probes cannot run ("" when they can): no film folder, or a failed key, ffmpeg or ffprobe check.
    A dry run sends nothing, so it needs only the film folder (`basics=False`)."""
    if root is None:
        return "this is not a film folder"
    if not basics:
        return ""
    failed = [c.name for c in checks if not c.ok and c.name in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "ffmpeg", "ffprobe")]
    return "fix " + ", ".join(failed) + " first" if failed else ""


def run(args) -> int:
    live, dry = getattr(args, "live", False), getattr(args, "dry_run", False)
    route = getattr(args, "route", None)
    if (dry or route) and not live:
        given = " ".join(([("--dry-run")] if dry else []) + ([f"--route {route}"] if route else []))
        flags = " and ".join(f for f in ("--dry-run" if dry else "", "--route" if route else "") if f)
        raise ProjectError(f"{flags} belongs to the paid probes; use `story-shorts doctor --live {given}`")
    try:
        root = find_root(layout=False)
    except ProjectError:
        root = None
    checks = run_checks(root)
    skipped = False
    if live:
        why = _skip_reason(root, checks, basics=not dry)
        if why:
            print(f"live checks skipped: {why}")
            skipped = True  # no probe ran, so it is not a pass; the check lines below are still printed
        elif dry:
            print(live_estimate(root, route))
            print("dry run: nothing sent")
        else:
            checks += live_probes(root, route=route)
    for c in checks:
        print(f"{'!' if c.warn else '✓'} {c.name}" if c.ok else f"✗ {c.name}: {c.fix}")
    return 0 if not skipped and all(c.ok for c in checks) else 1
