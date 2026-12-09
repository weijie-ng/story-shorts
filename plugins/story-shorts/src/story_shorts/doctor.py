"""`story-shorts doctor`: check the machine and the project setup."""
import importlib.util
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from story_shorts import __version__, video_models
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
        if cfg is not None and any(video_models.on_openrouter(cfg.models[k]) for k in ("image", "video")):  # a model on OpenRouter
            try:
                load_key(root, "OPENROUTER_API_KEY")
                ok = True
            except ProjectError:
                ok = False
            checks.append(Check("OPENROUTER_API_KEY", ok, "add OPENROUTER_API_KEY=... to the project's .env file"))
        checks.append(_stage_table_check(root))
        checks.append(_layout_check(root))
    return checks


PROBE_SECONDS = 3  # the shortest clip Omni takes
PROBE_RES = "360p"  # the cheapest edit
PROBE_LINE = "Ready."
PROBE_TTS_SECONDS = 12  # a guess at how long the short line runs, for the estimate only
_PROBE_SIZE = {"9:16": (360, 640), "16:9": (640, 360)}  # 360p in the film's shape, even sides for h264
HW_PROBE_SECONDS = 2  # the shortest clip HappyWan takes
HW_PROBE_RES = "480p"  # the cheapest
HW_PROBE_PROMPT = "A small orange square slides slowly to the right on a plain dark ground. No speech."
_HW_FRAME_SIZE = {"9:16": (480, 854), "16:9": (854, 480)}  # 480p in the film's shape
_CHANGED = "the request the API accepts may have changed; check for a story-shorts update"


def _probe_clip(aspect: str, out: Path) -> Path:
    """A 3 s clip in the film's shape at 360p: a bright square moving across a plain ground."""
    from story_shorts import media

    w, h = _PROBE_SIZE[aspect]
    media._ffmpeg(["-f", "lavfi", "-i", f"color=c=0x303a44:s={w}x{h}:r=24:d={PROBE_SECONDS}",
                   "-f", "lavfi", "-i", f"color=c=0xf0b030:s={w // 5}x{w // 5}:r=24:d={PROBE_SECONDS}",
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


def _omni_probe(root: Path, cfg, video, tmp: Path) -> Check:
    """One Omni edit of the synthetic clip, as a clay restyle sends it. Its spend line is written first, before
    anything that can fail, since the call is paid either way."""
    from story_shorts import shot, spend
    from story_shorts.backends import video_backend_for

    name = f"omni edit ({video_models.edit_model(cfg)}, {PROBE_SECONDS} s at {PROBE_RES})"
    item = f"omni-edit-probe_{PROBE_RES}"
    try:
        video = video or video_backend_for(video_models.omni_cfg(cfg), root)
        clip = _probe_clip(cfg.aspect, tmp / "probe.mp4")
    except Exception as e:
        return Check(name, False, f"{e}; {_CHANGED}")
    out = tmp / "probe_edit.mp4"
    try:
        with spend.reserve(root, cfg, spend.estimate_edit(cfg, PROBE_SECONDS, PROBE_RES), item):
            try:
                cost = video.edit(clip, "Restyle as a flat paper cut-out; keep the shape and the motion.", PROBE_RES, out)
            except Exception as e:  # a call can raise after it was billed
                shot.record_billed_failure(root, "doctor", item, video, recover_hint=False)
                return Check(name, False, f"{e}{_billed_note(video)}; {_CHANGED}")
            if cost is None:
                shot.record_billed_failure(root, "doctor", item, video, recover_hint=False)
                return Check(name, False, f"no video came back (the message above has the API's error)"
                                          f"{_billed_note(video)}; {_CHANGED}")
            spend.record(root, "doctor", item, cost, f"{cfg.backend}, probe{shot.shape_note(video)}")
    except ProjectError as e:  # the cap refused the call: nothing was paid
        return Check(name, False, str(e))
    try:
        size = shot.wrong_shape(out, cfg.aspect)
    except Exception:
        size = "unreadable"
    if size == "unreadable":
        return Check(name, False, f"the video came back {size}, not {cfg.aspect}; {_CHANGED}")
    if size:  # the API took the request, and an edit's output shape varies from call to call
        return Check(name, False, f"the video came back {size}, not {cfg.aspect}. The API accepted the request; an "
                                  "Omni edit sometimes comes back in the wrong shape (about 3 in 7 at 360p in "
                                  "testing), so one wrong shape does not show a change")
    return Check(name, True, "")


def _happywan_probe(root: Path, cfg, video, tmp: Path) -> Check:
    """One short HappyWan clip from a first frame, as a Frames shot sends it (so the frame_images form is proved
    too). Its spend line is written first, before anything that can fail, since the call is paid either way."""
    from story_shorts import shot, spend
    from story_shorts.backends import ROLES_ONE, video_backend_for

    name = f"happywan ({cfg.models['video']}, {HW_PROBE_SECONDS} s at {HW_PROBE_RES})"
    item = f"happywan-probe_{HW_PROBE_RES}"
    try:
        video_models.video_model_for(cfg, "frames")
    except ProjectError as e:  # backend = "gflow" runs Omni only: no call, no spend
        return Check("happywan probe", False, str(e))
    try:
        video = video or video_backend_for(cfg, root)
        from PIL import Image

        frame = tmp / "probe_frame.png"
        Image.new("RGB", _HW_FRAME_SIZE[cfg.aspect], (48, 58, 68)).save(frame)
    except Exception as e:
        return Check(name, False, f"{e}; {_CHANGED}")
    out = tmp / "probe_happywan.mp4"
    try:
        with spend.reserve(root, cfg, spend.estimate_video(cfg, HW_PROBE_SECONDS, HW_PROBE_RES), item):
            try:
                cost = video.generate(HW_PROBE_PROMPT, [frame], ROLES_ONE, HW_PROBE_RES, HW_PROBE_SECONDS, out)
            except Exception as e:  # a call can raise after it was billed
                shot.record_billed_failure(root, "doctor", item, video, recover_hint=False)
                return Check(name, False, f"{e}{_billed_note(video)}; {_CHANGED}")
            if cost is None:
                shot.record_billed_failure(root, "doctor", item, video, recover_hint=False)
                return Check(name, False, f"no video came back (the message above has the API's error)"
                                          f"{_billed_note(video)}; {_CHANGED}")
            spend.record(root, "doctor", item, cost, f"{cfg.backend}, probe{shot.shape_note(video)}")
    except ProjectError as e:  # the cap refused the call: nothing was paid
        return Check(name, False, str(e))
    try:
        size = shot.wrong_shape(out, cfg.aspect)
    except Exception:
        size = "unreadable"
    if size:
        return Check(name, False, f"the video came back {size}, not {cfg.aspect}; {_CHANGED}")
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


def live_probes(root: Path, *, video=None, tts=None, happywan=None) -> list[Check]:
    """The paid probes: an Omni edit and a TTS line, each a Check; a film on HappyWan adds a short HappyWan clip
    first (`video` is the Omni backend, `happywan` the HappyWan one). Backends are injectable so tests reach no API.
    Files go in a temporary folder that is removed afterwards."""
    import tempfile

    cfg = load_config(root)
    with tempfile.TemporaryDirectory(prefix="story-shorts-doctor-") as d:
        tmp = Path(d)
        probes = [_happywan_probe(root, cfg, happywan, tmp)] if video_models.on_openrouter(cfg.models["video"]) else []
        if cfg.backend == "api":
            probes.append(_omni_probe(root, cfg, video, tmp))
        else:
            probes.append(Check(f"omni edit probe does not apply to the {cfg.backend} backend", True, ""))
        return probes + [_tts_probe(root, cfg, tts, tmp)]


def live_estimate(root: Path) -> str:
    """The cost gate's text for `doctor --live --dry-run`."""
    from story_shorts import spend

    cfg = load_config(root)
    lines = []
    if cfg.backend == "api":
        if video_models.on_openrouter(cfg.models["video"]):
            lines.append((f"happywan probe, {HW_PROBE_SECONDS} s at {HW_PROBE_RES} ({cfg.models['video']})",
                          spend.estimate_video(cfg, HW_PROBE_SECONDS, HW_PROBE_RES)))
        lines.append((f"omni edit probe, {PROBE_SECONDS} s at {PROBE_RES} ({video_models.edit_model(cfg)})",
                      spend.estimate_edit(cfg, PROBE_SECONDS, PROBE_RES)))
    lines.append((f"tts probe, one short line ({cfg.models['tts']})", PROBE_TTS_SECONDS * cfg.prices["tts_per_s"]))
    return spend.format_estimate(lines, root, cfg)


def register(sub) -> None:
    p = sub.add_parser("doctor", help="Check uv, ffmpeg, Blender, Python packages, API key and project files.")
    p.add_argument("--live", action="store_true",
                   help="also make small paid calls (an Omni edit, one TTS line, and a 2 s HappyWan clip when the film uses "
                        "HappyWan) to check the requests still work")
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
    if dry and not live:
        raise ProjectError("--dry-run belongs to the paid probes; use `story-shorts doctor --live --dry-run`")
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
            print(live_estimate(root))
            print("dry run: nothing sent")
        else:
            checks += live_probes(root)
    for c in checks:
        print(f"✓ {c.name}" if c.ok else f"✗ {c.name}: {c.fix}")
    return 0 if not skipped and all(c.ok for c in checks) else 1
