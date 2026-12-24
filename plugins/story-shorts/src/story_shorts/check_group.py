"""`story-shorts check-clip G01`: the check of one grouped take (one call that holds several shots, cut apart after).

Each piece is also checked as an ordinary take of its shot (check_clip). This check is for what only the whole take
shows: whether each cut landed where it was planned, whether the light and colour hold across each cut, whether each
character looks the same early and late, and whether positions and screen direction hold across each cut.

Free flags: each cut that landed off its plan, and the tone change across each cut (look_light.compare_takes, which
owns the limits and the rule that a planned change is not a flaw). Then one review of the whole group take (about
US$0.01). The report goes to qc/groups/<group>_<run>.json and .md."""
import json
import re
from pathlib import Path

from story_shorts import characters, folders, look_light, media, spend, video_models
from story_shorts.check_clip import _one_line, adjusted_verdict, look_light_text
from story_shorts.project import ProjectError, load_config, load_key
from story_shorts.review import (Flag, GeminiReviewer, ReviewFailed, dense_times, jpeg, needs_review, print_dry_run,
                                 kept_issue_flags, stills_at, video_seconds, write_report)
from story_shorts import shotfile
from story_shorts.shotfile import GROUPS_DIR, parse_group

KIND = "groups"
GROUP_CATEGORIES = ["identity", "look", "light", "position", "screen_direction", "other"]
SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["keep", "fix", "reject"]},
        "score": {"type": "number"},
        "summary": {"type": "string"},
        "issues": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "t": {"type": "number"},
                "category": {"type": "string", "enum": GROUP_CATEGORIES},
                "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                "what": {"type": "string"},
                "between": {"type": "string"},  # the two shots a cut-related issue lies between, e.g. "S02/S03"
            },
            "required": ["t", "category", "severity", "what"],
        }},
    },
    "required": ["verdict", "score", "summary", "issues"],
}
# No limits of its own for the light and colour jump at a cut: [checks] light_step_medium and light_step_high and
# look_light.PROVISIONAL_LOOK_CHROMA decide, and the group check follows them when they are calibrated.
MAX_REFERENCES = 8  # the group's attach images in one review
EDGE_S = 0.5  # the stills of a shot are this far in from its first and last frame
_SIDECAR = re.compile(r"^(G\d+[a-z0-9]*)_(R\d+)_")


def _folder(root) -> Path:
    return Path(root) / folders.GENERATIONS / GROUPS_DIR


def _sidecars(root, gid: str) -> list:
    """The sidecar files of group `gid`, oldest run first."""
    found = [p for p in _folder(root).glob(f"{gid}_R*_*.json")]
    return sorted(found, key=lambda p: int(re.sub(r"\D", "", p.name.split("_")[1]) or 0))


def _sidecar_of(root, gid: str, run: "str | None") -> tuple:
    """(path, data) of run `run` of group `gid` (the newest run when None)."""
    files = _sidecars(root, gid)
    if run:
        want = shotfile.canon_run(run)
        files = [p for p in files if shotfile.canon_run(p.name.split("_")[1]) == want]
    if not files:
        raise ProjectError(f"no run {run} of group {gid} to check" if run else f"no run of group {gid} to check: "
                           f"run story-shorts shot {gid} first")
    path = files[-1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path.name} is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path.name}: expected a JSON object")
    return path, data


def pending_runs(root, local_only: bool) -> list:
    """[(group id, run)] of every group run that has a sidecar and no report (see review.needs_review for what counts
    as no report). Groups in id order, runs oldest first."""
    out = []
    folder = _folder(root)
    for p in sorted(folder.glob("G*_R*_*.json")) if folder.is_dir() else []:
        m = _SIDECAR.match(p.name)
        if m and needs_review(Path(root) / "qc" / KIND / f"{m.group(1)}_{m.group(2)}.json", local_only):
            out.append((m.group(1), m.group(2)))
    return out


def _spec(root) -> dict:
    from story_shorts import check_clip

    return check_clip._spec(root)


def _piece_clips(root, sidecar: dict) -> list:
    """[(piece dict, clip path)] in the group's order."""
    res = sidecar.get("res", "")
    return [(p, Path(root) / folders.GENERATIONS / f"{p['shot']}_{p['take']}_{res}.mp4")
            for p in sidecar.get("pieces", []) if isinstance(p, dict)]


def timing_flags(cuts: list, tol: float) -> list:
    """A medium `timing` flag for each cut that was not found or landed more than `tol` s from its plan."""
    flags = []
    for c in cuts:
        a, b, planned = c.get("after"), c.get("before"), c.get("planned_s")
        if not c.get("found"):
            flags.append(Flag("timing", "medium", f"no cut found near its plan: the cut between {a} and {b} was planned "
                              f"at {planned:g} s, so the pieces are split at the plan and may hold the wrong frames",
                              planned))
            continue
        found = c.get("found_s")
        off = round(found - planned, 3)
        if abs(off) > tol:
            when = "after" if off > 0 else "before"
            flags.append(Flag("timing", "medium", f"the cut between {a} and {b} landed at {found:g} s, "
                              f"{abs(off):g} s {when} its plan ({planned:g} s)", found))
    return flags


def cut_flags(root, spec: dict, sidecar: dict, clips: list, notes: list) -> list:
    """The `light` and `look` flags at each cut, from look_light.compare_takes on the two neighbouring pieces."""
    flags = []
    for i, c in enumerate(sidecar.get("cuts", [])):
        if i + 1 >= len(clips):
            break
        (pa, clip_a), (pb, clip_b) = clips[i], clips[i + 1]
        a, b = pa["shot"], pb["shot"]
        missing = [p.name for p in (clip_a, clip_b) if not p.is_file()]
        if missing:
            notes.append(f"light and colour at the cut between {a} and {b} not measured: {', '.join(missing)} is missing")
            continue
        at = c.get("found_s")
        try:
            cmp = look_light.compare_takes(root, spec, a, clip_a, b, clip_b, at=at, where=f"at the cut between {a} and {b}")
        except ProjectError as e:
            notes.append(f"light and colour at the cut between {a} and {b} not measured: {_one_line(e)}")
            continue
        flags += cmp.flags
        s = cmp.shift
        notes.append(f"cut {a}/{b}: tone shift dL {s['dL']:+.1f}, da {s['da']:+.1f}, db {s['db']:+.1f}, chroma "
                     f"{s['chroma']:.1f}; planned by the colour script or a light state: {cmp.planned or 'no'}")
    return flags


def _shot_times(start: float, end: float, video_s: float) -> list:
    """Where to take the stills of a shot: 0.5 s in, the middle and 0.5 s before its end, inside the clip, no repeats."""
    last = max(video_s - 0.05, 0.0)
    times = []
    for t in (start + EDGE_S, (start + end) / 2, end - EDGE_S):
        t = round(min(max(t, start), last), 2)
        if t not in times:
            times.append(t)
    return times


def _fmt(t: float) -> str:
    return f"{t:.2f}".rstrip("0").rstrip(".")


def build_prompt(gf, sidecar: dict, layout: list, looks: dict, have_sheets: bool, resolution: str = "a") -> str:
    """The review prompt of a group take. `looks`: {shot id: ShotLook} of the members whose look was read."""
    pieces = [p for p in sidecar.get("pieces", []) if isinstance(p, dict)]
    ids = [p["shot"] for p in pieces]
    cuts = sidecar.get("cuts", [])
    cut_lines = "\n".join(
        f"- {c.get('after')} to {c.get('before')}: planned at {c.get('planned_s'):g} s, "
        + (f"found at {c.get('found_s'):g} s" if c.get("found") else "not found by measurement") for c in cuts)
    first = ids[0] if ids else ""
    last = ids[-1] if ids else ""
    legend = "\n".join(f"{i}. {text}" for i, text in enumerate(layout, 1))
    seen = looks.get(first)
    look_text = look_light_text(seen)
    for sid in ids[1:]:
        look = looks.get(sid)
        if look is None or seen is None:
            continue
        mood, state = look.mood or None, look.states[0] if look.states else None
        if (mood, state) != (seen.mood or None, seen.states[0] if seen.states else None):
            look_text += f' Shot {sid} has mood key "{mood or "none"}" and light state "{state or "none"}".'
    sheets = ("\n\nThe images labelled CHARACTER MODEL SHEETS show each character's true design: head-to-body "
              "proportions, limb length, shapes, colours and wardrobe. A character who differs from the sheet is identity "
              "drift even when the references show the same change, because the references can be off-model too. Report "
              "it as high when a viewer would see a different character." if have_sheets else "")
    return f"""You are the script supervisor of a short film. The images attached before this text are, in order:
{legend}

This is ONE generated take that holds {len(ids)} shots ({', '.join(ids)}) with hard cuts between them. The cuts, as planned and as measured:
{cut_lines or '- (none)'}
The group prompt it was generated from (the STYLE and LIGHTING lines are the intended look and light for the whole take; a time range changes them only where it says so):
{gf.prompt}

Compare the shots with each other, not only with the references. Study the stills of each shot in time order, and the close-ups on each side of every cut.

IDENTITY. A video model drifts most late in a long take and after a cut. Check each character early and late: compare the first shot's stills ({first}) with the last shot's stills ({last}) and each against the model sheet. Report a changed face, costume, colours or proportions (category identity), high when a viewer would see another character.

{look_text}
Report a departure at a cut that the group's own text does not plan (category look or light).

POSITION AND SCREEN DIRECTION. Across each cut, check where each character and prop is, which way each faces, and which side of the frame each enters from. A character who moves across a cut keeps screen direction unless the prompt plans a change. Report a prop or character that is somewhere else after the cut without a reason (category position) and a reversed direction (category screen_direction). For an issue that lies across a cut, give the two shots in "between", for example "S02/S03", and the time of the cut.{sheets}

The images labelled REFERENCES are what the take was generated from. They can be wrong themselves: judge only the take's stills, and never report something seen only in a reference.

This is {resolution} take watched on a phone. Ignore details too small to read at that size unless clearly wrong. Severity: "high" = a viewer notices it on the first watch and it breaks the story or the world; "medium" = noticeable on a second look; "low" = a nitpick.

Report only real problems you can see, each with the time in seconds in the whole take. Answer as JSON only:
{{"verdict": "keep" | "fix" | "reject", "score": 0-10, "summary": "one sentence", "issues": [{{"t": seconds, "category": one of {GROUP_CATEGORIES}, "severity": "high" | "medium" | "low", "what": "the problem", "between": "S02/S03 (only for an issue across a cut)"}}]}}
Verdict: "keep" only when no issue is high. "fix" when a retake or a trim of one piece would remove every high issue. "reject" when a high issue runs through the whole take."""


def _images(root, spec, gf, sidecar, clip, video_s, notes, extra) -> tuple:
    """(images, layout, looks, sheets): the stills, close-ups, references, model sheets and look images of the review."""
    images, layout, plain = [], [], []
    pieces = [p for p in sidecar.get("pieces", []) if isinstance(p, dict)]
    shot_stills = []
    for p in pieces:
        start, end = float(p.get("from_s", 0.0)), float(p.get("to_s", video_s))
        for t in _shot_times(start, end, video_s):
            shot_stills.append((p["shot"], start, end, t))
            plain.append(t)
    for (sid, start, end, t), (_, data) in zip(shot_stills, stills_at(clip, [s[3] for s in shot_stills])):
        images.append(data)
        layout.append(f"GROUP {sid} ({_fmt(start)}-{_fmt(end)} s) at {t:.1f} s")
    cuts = sidecar.get("cuts", [])
    for c in cuts:
        at = c.get("found_s", c.get("planned_s"))
        close, _ = dense_times([at], video_s, exclude=plain)
        for t, data in stills_at(clip, close):
            images.append(data)
            layout.append(f"CUT between {c.get('after')} and {c.get('before')}: close-up frame at {t:.2f} s "
                          "(a few frames apart, around the cut)")
    shown = []
    for name in list(gf.frames) + list(gf.attach):
        path = Path(root) / name
        if path.is_file() and path not in shown:
            shown.append(path)
    for r in shown[:MAX_REFERENCES]:
        images.append(jpeg(r, 512))
        layout.append(f"REFERENCES this group was generated from: {r.name}")
    if len(shown) > MAX_REFERENCES:
        notes.append(f"reference images: {len(shown) - MAX_REFERENCES} left out (at most {MAX_REFERENCES} are sent)")
    sheets = []
    for p in pieces:
        for s in characters.shot_model_sheets(root, spec, p["shot"], gf.prompt):
            if s not in sheets:
                sheets.append(s)
    for r in sheets[:characters.MAX_SHEETS]:
        images.append(jpeg(r, 768))
        layout.append(f"CHARACTER MODEL SHEETS (each character's true design): {r.parent.name}/{r.name}")
    if len(sheets) > characters.MAX_SHEETS:
        notes.append(f"model sheets: {len(sheets) - characters.MAX_SHEETS} left out (at most {characters.MAX_SHEETS} are sent)")
    extra["model_sheets"] = [Path(r).relative_to(root).as_posix() for r in sheets[:characters.MAX_SHEETS]]
    looks, shown_look = {}, []
    for p in pieces:
        try:
            looks[p["shot"]] = look_light.shot_look(root, spec, p["shot"])
        except ProjectError as e:
            notes.append(f"look and light context of {p['shot']} not read: {_one_line(e)}")
    style_done, moods, keys = False, set(), set()
    for look in looks.values():
        items = []
        if look.style_image is not None and not style_done:
            style_done = True
            items.append((look.style_image, 512, "STYLE FRAME (the film's base look, no characters): style-frame.png"))
        if look.mood_image is not None and look.mood_image not in moods:
            moods.add(look.mood_image)
            items.append((look.mood_image, 512, f"MOOD KEY image ({look.mood}): {look.mood_image.name}"))
        if look.colour_key is not None and look.colour_key not in keys:
            keys.add(look.colour_key)
            items.append((look.colour_key, 768, "LOCATION COLOUR KEYS (the same view in each light state, left to "
                          f"right: {', '.join(look.state_order)}): {look.colour_key.parent.name}/{look_light.COLOUR_KEYS_IMAGE}"))
        for path, size, text in items:
            if Path(path).is_file():
                images.append(jpeg(path, size))
                layout.append(text)
                shown_look.append(Path(path).relative_to(root).as_posix())
    extra["look"] = {"images": shown_look}
    return images, layout, looks, sheets


def check_group(root, gid: str, run: "str | None" = None, *, local_only: bool = False, reviewer=None,
                dry_run: bool = False) -> list:
    """Check one run of group `gid` (the newest when `run` is None); returns the .md report paths ([] for a dry run)."""
    root = Path(root)
    path, sidecar = _sidecar_of(root, gid, run)
    run = sidecar.get("run") or path.name.split("_")[1]
    item = f"{gid}_{run}"
    cfg = load_config(root)
    clip = root / sidecar.get("clip", "")
    if dry_run:
        print_dry_run("check-clip", [f"{item}  (group take {clip.name})"], 0 if local_only else 1,
                      cfg.prices["review_call"], root=root, cfg=cfg)
        return []
    if not clip.is_file():
        raise ProjectError(f"the group take {sidecar.get('clip')} is missing")
    media.require_ffmpeg()
    if not local_only and reviewer is None:
        reviewer = GeminiReviewer(load_key(root), cfg.models["review"])  # a missing key stops before any work
    spec = _spec(root)
    gf = parse_group(root, gid)
    caps = video_models.video_model_for(cfg, "frames")
    cuts = [c for c in sidecar.get("cuts", []) if isinstance(c, dict)]
    sidecar = {**sidecar, "cuts": cuts}
    notes = []
    video_s = video_seconds(clip)
    clips = _piece_clips(root, sidecar)
    flags = timing_flags(cuts, caps.cut_tol_s)
    flags += cut_flags(root, spec, sidecar, clips, notes)
    extra = {"clip": sidecar.get("clip"), "cuts": cuts, "pieces": sidecar.get("pieces", []), "notes": notes}
    qc = root / "qc" / KIND
    if not local_only:
        images, layout, looks, sheets = _images(root, spec, gf, sidecar, clip, video_s, notes, extra)
        res = sidecar.get("res", "")
        prompt = build_prompt(gf, sidecar, layout, looks, bool(sheets), f"a {res}" if res else "a")
        billed = review_ok = False
        price = cfg.prices["review_call"]
        with spend.reserve(root, cfg, price, f"{item} review"):  # held to the spend line
            try:
                review = reviewer.review(images, prompt, SCHEMA)
                billed = True
                tokens = getattr(reviewer, "last_usage", None)
                if tokens is not None:
                    extra["review_tokens"] = tokens
                issues = review.get("issues", [])
                if not isinstance(issues, list):
                    raise ValueError("issues is not a list")
                parsed = []
                for i in issues:
                    what = str(i.get("what", ""))
                    if i.get("between"):
                        what = f"(between {i['between']}) {what}"
                    parsed.append(Flag(str(i.get("category", "other")), str(i.get("severity", "low")), what,
                                       i.get("t") if isinstance(i.get("t"), (int, float)) else None))
            except Exception as e:  # network, quota, or a reply that is not what was asked for
                billed = billed or (isinstance(e, ReviewFailed) and e.billed)
                reason = str(e)[:200] or type(e).__name__
                extra["review"] = {"verdict": "error", "summary": f"review failed: {reason}", "issues": [], "billed": billed}
                notes.append(f"review failed: {reason}")
            else:
                review["model"] = cfg.models["review"]
                review_ok = True
            if billed:  # money first
                spend.record(root, "check-clip", item, price, "group review call")
        if review_ok:
            extra["review"] = review
            local_high = sum(1 for f in flags if f.severity == "high")
            flags += parsed
            high = sum(1 for f in flags if f.severity == "high")
            verdict, why = adjusted_verdict(review.get("verdict"), local_high, high - local_high)
            extra["adjusted_verdict"], extra["verdict_change_reason"] = verdict, why
            extra["summary"] = f"{verdict} {review.get('score', '?')}/10 - {review.get('summary', '')}"
    kept = ()  # the flags of a paid review kept by a free re-measure: they count towards the suggested fix
    if local_only:  # a free re-measure keeps the verdict a paid review gave this run
        try:
            old = json.loads((qc / f"{item}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = None
        if isinstance(old, dict) and isinstance(old.get("review"), dict):
            for key in ("review", "adjusted_verdict", "verdict_change_reason", "summary", "review_tokens"):
                if key in old:
                    extra[key] = old[key]
            kept = kept_issue_flags(old)
            notes.append("the stored review verdict is kept; only the free measures were redone")
    md = write_report(root, KIND, item, flags, extra, kept)
    print(f"{item}  ({clip.name}, {len(clips)} pieces, {len(cuts)} cuts)")
    if extra.get("summary"):
        print(f"  {extra['summary']}")
    for f in flags:
        print(f"  [{f.severity}] {f.category}: {f.text}")
    for n in notes:
        print(f"  {n}")
    return [md]
