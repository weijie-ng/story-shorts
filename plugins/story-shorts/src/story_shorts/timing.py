"""`story-shorts timing`: the recorded narration lengths to 01_story/timing.json (the shortest each shot can be).

For each shot: every line's start_s (its offset, or where its anchor puts it) and end_s (start + recorded length),
and min_s, the whole seconds that fit the last line plus a short tail, never under 3. A shot over 15 s is warned
about: split it. So is a line that will not fit its slot (see narration_place), before the check for recordings,
so a rewritten line is reported before it is recorded."""
import json
import math
from pathlib import Path

from story_shorts import folders, narration_place
from story_shorts.narrate import VO_DIR, _load_narration, line_hash
from story_shorts.project import ProjectError, find_root

TIMING_FILE = f"{folders.STORY}/timing.json"


def shot_timings(narration: dict, takes: dict, *, tail_s: float = narration_place.TAIL_S, min_s: int = 3,
                 max_s: int = 15) -> dict:
    shots: dict = {}
    missing = []
    for x in narration["lines"]:
        t = takes.get(x["id"])
        if not t or t.get("text_sha1") != line_hash(x):
            missing.append(x["id"])
            continue
        start = float(x.get("offset_s", 0.0))
        shots.setdefault(x.get("shot", ""), []).append(
            {"id": x["id"], "start_s": round(start, 2), "end_s": round(start + t["dur_s"], 2)})
    if missing:
        raise ProjectError(f"no up-to-date recording for {', '.join(missing)}: run `story-shorts narrate` first")
    out = {}
    for shot, lines in shots.items():
        need = max(min_s, math.ceil(max(x["end_s"] for x in lines) + tail_s))
        out[shot] = {"lines": lines, "min_s": need}
    return {"tail_s": tail_s, "shots": out}


def _limits(root: Path, default: int) -> "tuple[callable, object]":
    """(shot id -> the longest clip its route makes, the film's Frames model record). A Frames shot on a HappyWan
    film runs longer than `default`, and an edit-only shot, which no model makes, has no limit. The route comes
    from 05_prompts/shots.json (the default route is blender); the lookup raises KeyError for a shot with no route
    yet (the file is still the template at stage 4) and gives `default` when the file or config is unreadable."""
    from story_shorts import shot_fields, video_models
    from story_shorts.project import load_config

    try:
        cfg = load_config(root)
        frames = video_models.video_model_for(cfg, "frames")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ProjectError):
        return (lambda shot: default), None
    try:
        spec = json.loads((root / folders.PROMPTS / "shots.json").read_text(encoding="utf-8"))
        defaults = spec.get("defaults") or {}
        routes = {s["id"]: {**defaults, **s}.get("route", "blender") for s in spec["shots"]}
        edit_only = {s["id"] for s in spec["shots"] if shot_fields.is_edit_only(s)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return (lambda shot: default), frames

    def lookup(shot):
        if shot in edit_only:
            return math.inf
        return video_models.video_model_for(cfg, routes[shot]).max_s
    return lookup, frames


def run_timing(root, *, max_s: int = 15) -> Path:
    root = Path(root)
    limit, frames = _limits(root, max_s)
    narration = _load_narration(root)
    takes_path = root / VO_DIR / "takes.json"
    try:
        takes = json.loads(takes_path.read_text(encoding="utf-8")) if takes_path.exists() else {}
    except ValueError:
        raise ProjectError(f"{VO_DIR}/takes.json is not valid JSON; fix or remove it") from None
    for line in narration_place.report(root, narration["lines"], takes):
        print(line)
    result = shot_timings({**narration, "lines": narration_place.resolve(root, narration["lines"], takes)}, takes,
                          max_s=max_s)
    for shot, s in result["shots"].items():
        planned = True
        try:
            top = limit(shot)
        except (KeyError, ProjectError):  # a shot not in shots.json, or a config that stops a Frames route
            top, planned = max_s, False
        if s["min_s"] > top:
            more = (f", or plan it on the frames route ({frames.family} runs a frames shot up to {frames.max_s} s)"
                    if not planned and frames and top < s["min_s"] <= frames.max_s else "")
            print(f"warn  {shot}: needs {s['min_s']} s, more than {top} s: split the shot{more}")
    path = root / TIMING_FILE
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {TIMING_FILE} ({len(result['shots'])} shots)")
    return path


def register(sub) -> None:
    sub.add_parser("timing", help=f"Write {folders.STORY}/timing.json: the shortest each shot can be, from the recorded narration.")


def run(args) -> int:
    run_timing(find_root())
    return 0
