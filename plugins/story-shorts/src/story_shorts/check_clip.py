"""`story-shorts check-clip`: continuity check of generated takes, before one is kept.

Two passes per take: free local measurements (length, 9:16 or 16:9, audio, frozen head or tail where the plan does
not hold one, motion, sudden jumps, dissolves, things that appear or vanish in place, how closely the first frame matches the previous shot), then a
Gemini review of stills taken every half second, with close-ups around any jump, dissolve or pop (about US$0.01 per
clip; a high issue that sparse stills get wrong is checked once more on close-ups). Reports go to qc/clips/<shot>_<take>.json and .md,
and the verdict is added to the take's row in 05_prompts/<shot>.md."""
import bisect
import json
import re
import subprocess
import tempfile
import warnings
from pathlib import Path
from typing import NamedTuple

from story_shorts import (alignment, clay, clip_review, conformance, driver_files, edit_compare, edit_ops, face_hooks,
                          folders, look_light, media, shot_fields, spend)
from story_shorts.characters import shot_model_sheets
from story_shorts.check_cuts import label
from story_shorts.clay_compare import clay_drift
from story_shorts.project import ProjectError, find_root, load_config, load_key
from story_shorts.props import HERO, prop_locked, shot_props
from story_shorts.review import (Flag, GeminiReviewer, ReviewFailed, dense_times, imread, imwrite, jpeg, needs_review,
                                 kept_issue_flags, print_dry_run, stills, stills_at, video_seconds, write_report)
from story_shorts import records, shotfile
from story_shorts.shotfile import GROUP_ID, SHOT_ID, TRIMMED_TO, parse_shot, takes, takes_on_disk, wants_audio

KIND = "clips"
CATEGORIES = ["object_permanence", "identity", "scale", "set_continuity", "look", "light",
              "logic_physics", "anatomy", "prompt", "rules", "motion", "eyeline", "lens_look", "collateral",
              "prop_design", "other"]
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
                "category": {"type": "string", "enum": CATEGORIES},
                "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                "what": {"type": "string"},
                "who": {"type": "string"},  # lens_look: the character, from "t" to "t_end"
                "t_end": {"type": "number"},
            },
            "required": ["t", "category", "severity", "what"],
        }},
    },
    "required": ["verdict", "score", "summary", "issues"],
}

# Edge match (the mean over samples every 0.5 s, at 360p) was set from three samples of a real clay and its Omni
# restyles: a good restyle of a rack-focus test scored 0.42 (the blur wipes the edges for a moment), the first
# usable restyle of a 4.5 s shot 0.58, and the same clay against a restyle of a different shot 0.06. Field results
# overlap: a restyle that was kept in the film scored 0.34 and one that redrew the whole shot scored 0.39, so no
# threshold separates them. There is no labelled set of takes to calibrate on, so the numbers stay as they were,
# and the flag is a reason to compare the take with the clay, not a verdict. The offset limit sits above the
# rack-focus test's 0.21 s.
EDGE_CORR_MEDIUM = 0.30
EDGE_CORR_HIGH = 0.20
OFFSET_FLAG_S = 0.30


def layout_timing_flags(drift: dict) -> list:
    """Flags for a take's drift from its clay (see clay_compare.clay_drift)."""
    flags, mean = [], drift["mean_edge_corr"]
    if mean is None:  # every sample was blank: no layout judgement
        pass
    elif mean < EDGE_CORR_HIGH:
        flags.append(Flag("layout", "high", f"layout differs from the clay (edge match {mean:.2f}): "
                          "compare the take with the clay"))
    elif mean < EDGE_CORR_MEDIUM:
        flags.append(Flag("layout", "medium", f"layout drifted from the clay (edge match {mean:.2f}): "
                          "compare the take with the clay"))
    if abs(drift["offset_s"]) > OFFSET_FLAG_S:
        flags.append(Flag("timing", "medium", f"motion is {drift['offset_s']:+.2f}s off the clay's timing "
                          "(positive: later)"))
    return flags


def _spec(root: Path) -> dict:
    f = Path(root) / folders.PROMPTS / "shots.json"
    if not f.is_file():
        return {"shots": []}
    try:
        spec = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ProjectError(f"{folders.PROMPTS}/shots.json is not valid JSON: {e}") from None
    if not isinstance(spec, dict) or not isinstance(spec.get("shots"), list):
        raise ProjectError(f'{folders.PROMPTS}/shots.json: expected an object with a "shots" list')
    return spec


def _previous_id(sid: str, spec: dict, shot) -> "str | None":
    """The shot this one follows: the one it is chained from, else the one before it in shots.json."""
    if shot.chain_from:
        return shot.chain_from
    order = [s.get("id") for s in spec["shots"] if isinstance(s, dict)]
    if sid in order and order.index(sid) > 0:
        return order[order.index(sid) - 1]
    return None


PREV_KEPT = "kept take"
PREV_NEWEST = "newest take not yet kept"
PREV_OLDER = "older take not yet kept"  # a newer take was on disk but could not be read
PREV_END = "designed end frame"


class Previous(NamedTuple):
    """The picture the previous shot is compared with: an image file, the file it came from, its kind (PREV_*)
    and, for a take, its take id."""
    image: Path
    name: str
    kind: str
    take: str = ""


def _take_end(clip: Path, take, out: Path) -> Path:
    """Write to `out` the last picture of the take, at its trim."""
    return media.cut_frame(clip, take.trim, out) if take.trim is not None else media.last_frame(clip, out)


def _last_frame_of(clip: Path, take, qc: Path) -> Path:
    qc.mkdir(parents=True, exist_ok=True)
    return _take_end(clip, take, qc / f"{clip.stem}_last.png")


def _one_line(text, limit: int = 100) -> str:
    """`text` on one line (ffmpeg's errors run over several), cut to `limit` characters."""
    return " ".join(str(text).split())[:limit]


def _take_number(take: str) -> int:
    """The number in a take id (T04 is 4); 0 when there is none."""
    digits = re.sub(r"\D", "", take or "")
    return int(digits) if digits else 0


def _retimed_edit(root: Path, sid: str, notes: "list | None") -> "dict | None":
    """The "edit" of shot `sid` when it picks or reorders the frames of a take, so that the cut does not end on the
    take's own last picture; else None."""
    edit = shot_fields.shot_entry(root, sid).get("edit")
    if not isinstance(edit, dict):
        return None
    try:
        edit_ops.check_edit(edit, sid)
    except ProjectError as e:  # `cut` refuses it; the take's own end is the best that can be shown
        if notes is not None:
            notes.append(f"previous shot: {_one_line(e)}")
        return None
    return edit if edit_ops.retimes(edit) else None


def _last_shown(clip: Path, take, edit: dict, sid: str, out: Path) -> Path:
    """Write to `out` the last picture the cut shows of shot `sid`, made from `clip` by its `edit`."""
    source = edit.get("from")
    first, end = (edit_ops.frame_range(source["start_s"], source["end_s"]) if source
                  else edit_ops.take_range(media.film_frames(clip), take.trim, take.head))
    positions = edit_ops.plan(first, end, edit).positions()
    if not positions:
        raise ProjectError(f'{sid}: its "edit" leaves no frames')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    media.film_still(clip, int(positions[-1] + 0.5), out)
    if not out.is_file():  # ffmpeg writes nothing, and says nothing, for a time past the end
        raise ProjectError(f'{sid}: its "edit" ends on a frame that {clip.name} does not have')
    return out


def chain_picture(root: Path, prev_id: str, clip: Path, take, out: Path) -> Path:
    """Write to `out` the picture a shot chained to `prev_id` starts from: the last one the cut shows of `clip`, the
    take `take` it is made from. A paid call starts from it, so a malformed "edit" is refused, not passed over."""
    edit = shot_fields.shot_entry(root, prev_id).get("edit")
    if isinstance(edit, dict) and edit_ops.retimes(edit):
        edit_ops.check_edit(edit, f"{folders.PROMPTS}/shots.json: {prev_id}")
        return _last_shown(clip, take, edit, prev_id, out)
    return _take_end(clip, take, out)


def previous_picture(root: Path, prev_id: str, qc: Path, notes: "list | None" = None) -> "Previous | None":
    """The last picture of shot `prev_id`, best first: its kept take (at its trim); else its newest take that is on
    disk (at that row's trim when it has one); else its designed end frame (a frames-route shot with an end frame
    that exists); else None. The kept take alone is not enough: while takes are being tested none is kept yet.
    A take whose frame cannot be read (a file `story-shorts shot` could not probe) is skipped, with a line in
    `notes`, and the next candidate is tried. A take used because a newer one could not be read is an older take
    (PREV_OLDER), not the newest; so is one used because the kept take, which is newer, could not be read.
    An edit-only shot has no take of its own: the take its "from" names stands for it, else its source shot's takes as
    above. Where a shot's "edit" picks or reorders frames, the picture is the last one the cut shows."""
    source, named = shot_fields.take_source(root, prev_id)
    edit = _retimed_edit(root, prev_id, notes)
    candidates = []
    clip, take = shotfile.named_take(root, source, named)
    if clip:
        candidates.append((clip, take, PREV_KEPT))
    if named is None:
        candidates += [(c, t, PREV_NEWEST) for c, t in takes_on_disk(root, source) if not (clip and c == clip)]
    newer_unreadable, failed_kept = False, 0
    for clip, take, kind in candidates:
        try:
            older = kind == PREV_NEWEST and (newer_unreadable or failed_kept > _take_number(take.take))
            image = (_last_shown(clip, take, edit, prev_id, qc / f"{prev_id}_{clip.stem}_last.png") if edit
                     else _last_frame_of(clip, take, qc))
            return Previous(image, clip.name, PREV_OLDER if older else kind, take.take)
        except ProjectError as e:
            newer_unreadable = newer_unreadable or kind == PREV_NEWEST
            if kind == PREV_KEPT:  # a kept take newer than the fallback makes the fallback an older one
                failed_kept = _take_number(take.take)
            if notes is not None:
                notes.append(f"previous shot: {clip.name} is unreadable ({_one_line(e)}), tried the next picture")
    try:
        prev = parse_shot(root, prev_id)
    except ProjectError:
        return None
    end = prev.chain_end if prev.chain_from else (prev.frames[1] if len(prev.frames) > 1 else None)
    if prev.route == "frames" and end and (Path(root) / end).is_file():
        return Previous(Path(root) / end, Path(end).name, PREV_END)
    return None


def planned_length(root, shot, row) -> tuple:
    """(seconds, trimmed): how long a take should be, and whether it was cut to exactly that length.

    A restyle of a Blender shot's clay is trimmed to the clay's real length, which its notes record ("trim to 4.5s";
    the clay's clay.json when they only say "clay restyle"), so it should be exactly that long. Any other take of a
    Blender shot (one added by hand, say) is planned at the clay's length and was not cut to it. A driver take keeps
    its driver render's length. Any other take is planned at the shot's length."""
    if shot.route == "blender":
        m = TRIMMED_TO.search(row.notes) if row else None
        if m:
            return float(m.group(1)), True
        try:
            real = float(json.loads(clay.clay_paths(root, shot.id).json.read_text(encoding="utf-8"))["real_s"])
            return real, bool(row) and "clay restyle" in row.notes
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if shot.route == "driver" and (seconds := driver_files.seconds(root, shot.id)):
        return seconds, False
    return shot.duration, False


def driver_behind(root, sid: str, take: str, clip: Path):
    """The files of the driver take `take` (the file `clip`) was made from (driver_files.sent_paths): the one its row
    names, else the one behind the take it is an edit or a fix of. None when the film cannot say."""
    rows = {t.take: t for t in takes(root, sid)}
    seen: set = set()
    while take in rows and take not in seen:
        seen.add(take)
        if digest := driver_files.sent_digest(rows[take].notes):
            return driver_files.sent_paths(root, sid, digest)
        edit = edit_compare.load(root, sid, take, clip)
        if edit is None:
            break
        take, clip = edit.take, edit.source
    return None


STILL = 0.6  # mean grey-level change per frame below this reads as frozen
# A step is a jump when it is above JUMP_FLOOR and JUMP_RATIO times the mean step in the JUMP_WINDOW_S either side
# of it (the step itself left out). The neighbours, not the clip's median, say what normal is here: a cut in a
# busy clip stands out, and fast motion that moves on alternate frames (0, 14, 0, 14) does not.
JUMP_FLOOR = 12.0
JUMP_RATIO = 4.0
JUMP_WINDOW_S = 0.375
MAX_JUMP_FLAGS = 5
# Pop check, advisory: something appears or vanishes in place between two frames, which the whole-frame jump rule and
# the half-second stills can both miss. The frame is cut into 8x8 blocks of grey levels (at 180x320). A block is hot in
# a step when it changes by more than POP_STEP and by POP_RATIO times its own largest change in the POP_WINDOW steps
# either side. A step is a sharp change when at least POP_MOVE_BLOCKS blocks are hot and fewer than POP_HOT_MAX of all
# blocks (more is a cut or a flash, which the jump rule has). A sharp change is a pop only when all its hot blocks form
# ONE 8-connected cluster of at least POP_MIN_CLUSTER blocks and no other sharp change lies within POP_ISOLATION_S
# either side. The flag is `medium`: a reason to look at a zoom of the patch, never a verdict.
# Calibration, one film's 83 real takes (24 fps, much of it animated on twos, so every pose change is a sharp step
# with calm frames around it and the leading edge of a limb looks like something appearing). The first rule (2 hot
# blocks, a clip with more than 4 such steps counted as busy) flagged 52 steps in 32 of the 83 takes and missed the
# pop reported in #17, because that take has six such steps and the busy rule dropped them all. The isolated candidates
# (2+ hot blocks, no other such step within 0.25 s) were labelled from frame strips, two labels corrected by eye (the split
# is approximate): of 87, 62 were movement, 11 camera moves, 7 light changes, 3 other and 4 real pops. The 4 pops were exactly the steps whose hot blocks formed
# one cluster of 5 or more blocks; no movement candidate did, and steps inside a run of movement that formed such a
# cluster (small parts of a figure or a prop moving) were all movement, hence the isolation rule. The new rule flags 4 steps in 4 takes, all
# pops. The thresholds come from one film: a pop within 0.25 s of other sharp change is missed (common in takes that
# move on twos), and it can be raised by a light over one area, a glint or a quick hand.
# On a moving camera the raw change of every block is the move itself, so the rule above sees a patch only where the
# camera is nearly still. The aligned pop path (`find_aligned_pops`) runs the same rule, with the same constants, on the
# change that is left once `alignment` has taken the camera move out of each step. It is read only for a step whose own
# fit exists and where the camera moved (at least alignment.MOVE_PX) in a step within POP_WINDOW of it; a pop that the
# raw rule found (within a step), at a cut or in a step the fit could not follow is left to the others, and its
# findings carry "aligned": True and the step's move, so the zoom image shows the frame before moved onto the frame
# after. Calibration, on 114 real takes of one 9:16 film (36 moved the camera, the fit followed 91% of the steps): it
# found nothing false in them (the raw rule found 4 steps in the same takes). A patch of 5x5 blocks (a fifth of the
# frame's width) was injected into real moving takes, from one frame on, taken from 6 and from 24 frames earlier of
# the same take, at crf 20 and 28 (62 places in 32 takes each): the aligned rule found 1 of 62 at crf 20 and 1 of 62 at
# crf 28 from 6 frames, and 1 and 0 from 24 frames; the raw rule found 0 of 62 from 6 frames and 13 and 14 of 62 from
# 24 frames. A take is textured and grainy, so the move leaves a residual in every block that a patch of a few grey
# levels does not stand out from, and a picture only 6 frames on is nearly the same picture. That is far under what a
# flag needs, so the aligned pop path is only reported (MEASURES["pop_aligned"]["flags"] is False): its findings are in
# the report's `aligned_pop_regions` and in a note, with no Flag, until it has been calibrated on takes with real pops.
POP_STEP = 25.0
POP_RATIO = 4.0
POP_WINDOW = 3
POP_HOT_MAX = 0.4
POP_MOVE_BLOCKS = 2  # hot blocks that make a step a sharp change
POP_MIN_CLUSTER = 5  # blocks in the one cluster that makes a sharp change a pop
POP_ISOLATION_S = 0.25  # no other sharp change this close either side
MAX_POP_FLAGS = 3
POP_ZOOM_MIN = 96  # the zoom crop is at least this wide (and high) on the 180-wide analysis grid
POP_ZOOM_WIDTH = 768  # the before/after pair is about this wide
# Set snap check, advisory.
# The flag is `medium`: a reason to step through every frame around it at full frame rate, never a verdict, and it never
# turns `keep` into `fix`. Two paths look for it. Neither is calibrated well enough to raise a flag yet, so both only
# report (MEASURES["snap"] and MEASURES["snap_aligned"]): the candidates are in the report's `snap_regions` and
# `aligned_snap_regions`, in a note and in a before/after crop of the band (`_write_snap_crops` writes one for every
# candidate of either path), and a take gets no `snap` flag.
# The band path follows a sideways or vertical camera move (a truck, a pan, a tilt, a pedestal). It finds a row of set
# pieces that changes layout in one frame: the match of a band of the frame with the frame before, after the move is
# taken out, falls to 0.90 or less where the frames around it match at 0.90 or better, in two adjacent bands (or by
# 0.40 or more in one); or the move steps by 4 px of 360 (1.1% of the width) once in a move that is smooth on both
# sides. How it decides: per band of the frame (9 across it for a sideways move, 5 down it for a vertical one) it takes a
# 1-D profile, removes slow changes of light, and finds from each frame to the next how far the band moved: the best
# shift of each of 6 segments, and the shift that at least 3 segments agree on (so a character, still or moving,
# covering a few of them cannot pull it). The match is the third best of the 6 segments' correlations at that shift.
# The aligned path follows any camera move: a dolly, a push-in, a zoom, a crane arc, a roll, a pan with parallax. It
# fits the move of each step with a general model (a similarity of the whole frame: shift, uniform scale and rotation,
# no shear, see `alignment.fit_step`; the dominant depth layer wins, so a character is an outlier and parallax is a steady residual) and takes it out of the
# change from one frame to the next. Kind `aligned`: blocks of what is left that change by more than ALIGN_STEP grey
# levels and by POP_RATIO times that block's own change in the POP_WINDOW steps either side (hot blocks; one redraw
# is two steps, in and out, read together), joined across ALIGN_JOIN block, form one band that holds ALIGN_MAIN of
# them and spans at least ALIGN_SPAN of the frame's width or height, with at least ALIGN_MIN_BLOCKS hot blocks, and no
# other sharp change lies in that part of the frame within POP_ISOLATION_S. Kind `move`: the fitted move itself steps
# by ALIGN_MOVE_PX of 360 (any corner of the frame) off the median of the steps around it, which are smooth (within
# ALIGN_STEADY_PX), and the next step does not make it up. It is judged only where the camera moves (the steps around
# it move the corners by SNAP_MOVE_MIN px or more), and a step the fit could not follow (a blank wall, a blur) is
# counted in the report's `unfit_steps` and not judged.
# It can miss a snap on a still camera (`pop` covers it), in a whip pan or a blurred move, a change of one small patch,
# a snap within 0.1 s of a `pop` or 2 steps of a `jump` (a cut), a snap with another sharp change in the same part of
# the frame within POP_ISOLATION_S, a change on a dissolve, a redraw that changes the picture by under ALIGN_STEP, and
# any step the fit could not follow.
# It can be raised by a character or prop entering across most of a band, a light change over a band, a nearer piece
# entering at the edge of a dolly, a figure that fills the frame and moves (the fit follows it), and a one-frame hitch
# in the camera move that the next frame does not make up.
# Calibration of the band path. It was first set from one measurement (the match of 0.82 against 0.97 to 1.00 in the
# issue) and from synthetic clips encoded as H.264. On a synthetic truck at 4 px a frame, 720x1280 scaled to 360x640,
# H.264 crf 20, keyframes every 12 frames or at the default distance: the match of a smooth move never fell under 0.98
# and no step fell more than 0.01 under its neighbours (on a still axis 0.05); one rearranged row fell 0.51 in its
# band. A slow pan of a test pattern with a changing clock fell 0.29 in one band, hence SNAP_DROP_ALONE. At crf 30 and
# above the low-contrast bands (under 7 grey levels after the high-pass) dip by 0.3 to 0.4 here and there, and one
# band can be flagged: a poorly compressed take can raise a false snap.
# It was then measured on 114 real takes of one 9:16 film (65 at 360x640 and 48 at 720x1280 on a bit rate of 0.07 to
# 0.30 bits a pixel a frame, median 0.12 to 0.14: no more compressed than a crf 20 re-encode of the same pictures, so
# the compression above was not the cause). It judged 52 of them as a moving camera and raised 91 snaps in 35 of those,
# 18 in 6 of the 8 moving takes that the cuts use or that were kept, every one of them kind `match` but one. Of 24
# of them looked at frame by frame (before and after crops of the band), all 24 were a character or a prop moving
# inside the band while the camera moved (a take on twos moves a figure every other frame, so a figure that fills a
# band is a different picture from one frame to the next); none was a set that redrew. A redraw was injected into 52
# of the moving takes (one frame, the middle 30% of the frame's height replaced from a frame 6 or 24 steps away, at
# crf 20 and 28): the band path found 14 to 19 of 52 and raised 76 to 79 other snaps in the same 52 takes. Raising
# SNAP_DROP and SNAP_DROP_ALONE to 0.3 and 0.6 left 47 to 49 others and 11 to 16 found; to 0.5 and 0.8, 35 to 39 others
# and 7 to 15 found. No limit separates the two, because what the band path sees (a band that stops matching) is
# what a figure crossing it does too. So the band path only reports, whatever its limits.
# The aligned path was set on synthetic clips (a textured set of three depth layers under a dolly, a zoom, a push-in
# off centre, a crane arc and a pan, at H.264 crf 20 and 28: every redraw found, and nothing found on the same moves
# with nothing redrawn) and then measured on 114 real takes of one 9:16 film. The fit followed 91% of the steps (12 of
# the takes had under 70 of every 100 steps fitted) and 36 takes moved the camera. In those 36 the aligned path
# reported nothing (no false report). A redraw was injected into real moving takes (one frame, the middle 30% of the
# frame's height replaced by the same rows of another frame of the take, at crf 20 and 28, 62 places in 32 takes): the
# aligned path found 26 of 62 at crf 28 when the rows came from 24 frames away and 8 of 62 when they came from 6 frames
# away (a slow move shows nearly the same picture a few frames on, so that is a small change). That is too few for a
# flag, so the aligned path is only reported
# (MEASURES["snap_aligned"]["flags"] is False): its candidates are in the report's `aligned_snap_regions` and in a note,
# with no Flag, until it has been calibrated on takes with real snaps. Neither path has been: the film had no real
# redraw of the set to measure them on, so what they find in real takes is false alarms and the figures above are all
# the measure there is.
SNAP_BAND = 96  # rows (or columns) of a band, on a frame resized to 360x640
SNAP_BAND_STEP = 64
SNAP_MAX_SHIFT_FRAC = 0.1  # the largest shift tried: this fraction of the profile
SNAP_HIPASS = 31  # samples of the moving average taken off a profile
SNAP_MIN_STD = 2.0  # a band flatter than this (grey levels, after the high-pass) is a blank wall: not judged
SNAP_SEGMENTS = 6
SNAP_CLUSTER_TOL = 1  # px: segments this close to the modal shift agree with it
SNAP_CLUSTER_MIN = 0.6  # the median correlation the agreeing segments need
SNAP_MOVE_MIN = 0.5  # px of 360: the camera moves where most bands agree on a shift and its mean over 11 steps is this large
SNAP_REF_MIN = 0.90  # the frames around a step must match at least this well
SNAP_MATCH_MAX = 0.90
SNAP_DROP = 0.10  # a step's match must be this far under its neighbours'
SNAP_DROP_ALONE = 0.40  # the drop that is enough in one band
SNAP_SHARP = 0.7  # a frame sharper than this fraction of its neighbours is not a blur
SNAP_SHIFT_STEP = 4.0  # px of 360: a step of the move that far from both sides is a snap
SNAP_NEIGHBOURS = 5  # steps either side that make the reference
MAX_SNAP_FLAGS = 3
ALIGN_STEP = 15.0  # grey levels: a block of what is left after the move is hot above this (and POP_RATIO x its own change around)
ALIGN_JOIN = 1  # blocks: hot blocks this close (a row of separate pieces) are one band
ALIGN_MAIN = 0.7  # the band holds at least this share of all the step's hot blocks (the rest is stray)
ALIGN_SPAN = 0.5  # an aligned snap is a band across at least this fraction of the frame's width or height
ALIGN_MIN_BLOCKS = 6  # hot blocks in that band
ALIGN_MOVE_PX = 4.0  # px of 360: a step of the fitted move that far from the median of its neighbours is a snap
ALIGN_STEADY_PX = 1.0  # the steps around it must lie within this of their median (one a side may not)
# Tone check, advisory.
# The flag is `medium`: a reason to step through the frames, never a verdict, and it never turns `keep` into `fix`.
# It finds an exposure or colour jump over the whole frame in one frame, on a still or a moving camera: the mean of
# the frame (and of its 3x3 cells) in brightness, or in red-against-green or blue-against-green, steps by TONE_STEP
# grey levels or more, by TONE_RATIO times the median step around it, with at least TONE_CELLS of the 9 cells moving
# the same way (so a patch that changes is a `pop`, not a tone change). A step within 2 steps of a `jump` (a cut) or
# 0.1 s of a `pop` is left to those measures. A blip that goes back one frame later is one flag.
# It misses a slow ramp or fade (every step is small), a jump under TONE_STEP, and a change in one part of the frame.
# It can be raised by a flash, a light switching on in a lit set, or a change of what fills the frame.
# Whole-frame means do not move under compression: steady synthetic clips at H.264 crf 20, 30 and 38, still and on a
# truck, raised none. The first limit (6 grey levels) came from synthetic clips; it was then measured on 114 real takes
# of one 9:16 film (62 judged to have a still camera, 52 a moving one). At 6 grey levels and 4 times the median step it
# raised nothing in the 114. At 4 and 4 it raised 2, in 2 rejected takes: an exposure step of 4.5 and a red-against-green
# step of 4.2, both a light that changes in the shot, a real change of light. The next candidates (3 to 3.7) were a
# figure moving over most of the frame, so a limit under 4 adds noise; the ratio of 4 (or 3) changes nothing here.
# Steps of 4, 6 and 9 grey levels were added from one frame to the end of 38 real takes, as an exposure step and as a
# red-only step (red-against-green moves by the same amount), and encoded at H.264 crf 20 and 28. A limit of 6 found 17
# to 19 of 38 exposure steps of 6 (none of the red ones) and 37 of 38 of 9; a limit of 4 found all the exposure and red
# steps of 6 (33 to 38 of 38 for red at crf 28), all of 9, and 13 to 15 of 38 exposure steps of 4 (none to one red one).
# Compression made no difference to a step of 6 or more. So 4 is the least limit that raised nothing false in the
# takes the cuts use, and it finds what is 6 or more. The real takes' bit rate (0.07 to 0.30 bits a pixel a frame,
# median 0.12 to 0.14) is no more compressed than a crf 20 re-encode of the same pictures. One film is a small sample:
# a lamp switching on or a strobe will be flagged, and that is a reason to look.
TONE_STEP = 4.0
TONE_RATIO = 4.0
TONE_WINDOW = 4  # steps either side that make the reference
TONE_CELLS = 7
MAX_TONE_FLAGS = 3
# Dissolve check, advisory.
# The flag is `medium`: a reason to step through the frames, not a verdict, and it never turns `keep` into `fix`.
# It finds a cross-fade of about 0.3 to 1 s between two clearly different pictures (30 or more grey levels apart) on a
# still camera; at 40 grey levels it finds one up to about 1.5 s, and at 60 up to about 2.5 s.
# It can miss a cross-fade between similar pictures (the same palette or the same set), a cross-fade slower than
# about half a second between a darker and a brighter picture, a slower fade, a ghost that fades in and out again,
# and a fade on a moving shot.
# It can be raised when there is no dissolve by a pan over a high-contrast picture, a fade or a brightness change on a
# moving shot, and a strong light change in one picture.
# The thresholds were set on synthetic clips; the window lengths were checked on one film's 62 real takes (one real
# dissolve, found by the 0.5, 0.75 and 1.0 s windows and missed by the 0.3 s one alone; no window flagged any of the
# other 61).
# How it decides: over each window of DISSOLVE_WINDOWS_S the frames at the two ends differ by at least DISSOLVE_ENDS
# grey levels and are different pictures (correlation under DISSOLVE_CORR), and every frame between is close to the
# straight blend of the two (the residual under DISSOLVE_RESIDUAL of the ends' difference) in a steady ramp
# (DISSOLVE_RAMP). On the 0.5 s and longer windows a change in which nearly every pixel moves the same
# way (the "light" limit of DISSOLVE_TIGHT, DISSOLVE_LIGHT) is a fade or a light change of one picture, which a long
# window sees on a moving shot as two pictures, so it is not a blend; the 0.3 s window has no such rule. A stretch
# found by any window is a candidate; candidates that overlap or touch are one dissolve.
# A hard cut is not a blend. There is no test of the ends' edges: over 0.3 s a half-finished fade still holds most of
# its first picture's edges, so such a test clears every real fade slower than about 0.35 s (it was tried, and
# removed). The longer windows take stricter limits (DISSOLVE_TIGHT) because a slow pan of a high-contrast picture is
# close to a blend over a longer stretch: on the test pictures a pan of 1 or 2 px a frame is flagged by no window, and
# one of 3 or 4 px a frame by the 0.3 s window alone (a known false flag, as before).
DISSOLVE_WINDOWS_S = (0.3, 0.5, 0.75, 1.0)
DISSOLVE_LIGHT = 0.85  # the ends' mean shift over their mean difference: above this, nearly every pixel moved the same way
DISSOLVE_TIGHT = {0.5: {"residual": 0.15, "light": DISSOLVE_LIGHT},
                  0.75: {"residual": 0.16, "ramp": 0.12, "light": DISSOLVE_LIGHT},
                  1.0: {"residual": 0.16, "ramp": 0.10, "light": DISSOLVE_LIGHT}}
DISSOLVE_ENDS = 20.0
DISSOLVE_CORR = 0.8
DISSOLVE_RESIDUAL = 0.2
DISSOLVE_RAMP = 0.15  # no frame's blend weight may be further than this from a steady ramp
DISSOLVE_MIN_STD = 8.0
MAX_DISSOLVE_FLAGS = 3

# The image measures of a take, declared once. A new measure joins this table, and tests/test_check_clip.py fails when a
# category `local_checks` raises from the picture is not in it, when a constant it names is missing from this module, or
# when the reviewer skill's bullet does not give the figures and the basis it declares. Each entry: `category`, the
# Flag category it raises; `constants`, every constant it owns; `quoted`, the ones whose value the skill's bullet gives, each with the phrase (`{}` for the value) that states it there;
# `basis`, the words the bullet uses for what the numbers were measured on; `real`, whether any real takes were used;
# `flags`, False while the measure is only reported (its findings go to the report's `local` metrics, named in
# `reported_in`, and no Flag is raised, because it has not been calibrated well enough to raise one); `bullet`, the skill's bullet that describes it.
# The other flags of `local_checks` are not image measures: they read the file (its length, shape, frame rate, sound track)
# or a plain statistic of the frames (motion, a frozen head or tail), have no calibrated limit, and are declared in
# FILE_FLAGS below, so that no flag category is outside both tables.
MEASURES = {
    "jump": {"category": "jump", "bullet": "jump", "real": False, "flags": True,
             "basis": "No calibration figures were recorded",
             "constants": ["JUMP_FLOOR", "JUMP_RATIO", "JUMP_WINDOW_S", "MAX_JUMP_FLAGS"],
             "quoted": {"JUMP_FLOOR": "a step above {} grey levels",
                       "JUMP_RATIO": "at least {} times the steps around it"}},
    "dissolve": {"category": "dissolve", "bullet": "dissolve", "real": True, "flags": True,
                 "basis": "one film's 62 real takes",
                 "constants": ["DISSOLVE_WINDOWS_S", "DISSOLVE_LIGHT", "DISSOLVE_TIGHT", "DISSOLVE_ENDS", "DISSOLVE_CORR",
                               "DISSOLVE_RESIDUAL", "DISSOLVE_RAMP", "DISSOLVE_MIN_STD", "MAX_DISSOLVE_FLAGS"],
                 "quoted": {}},
    "pop": {"category": "pop", "bullet": "pop", "real": True, "flags": True, "basis": "one film's 83 takes",
            "constants": ["POP_STEP", "POP_RATIO", "POP_WINDOW", "POP_HOT_MAX", "POP_MOVE_BLOCKS", "POP_MIN_CLUSTER",
                          "POP_ISOLATION_S", "MAX_POP_FLAGS"],
            "quoted": {"POP_WINDOW": "calm in the {} frames before and after",
                       "POP_MIN_CLUSTER": "{} or more of the 8-by-8-pixel blocks"}},
    "snap": {"category": "snap", "bullet": "snap", "real": True, "flags": False, "reported_in": "snap_regions",
             "basis": "114 real takes of one 9:16 film",
             "constants": ["SNAP_BAND", "SNAP_BAND_STEP", "SNAP_MAX_SHIFT_FRAC", "SNAP_HIPASS", "SNAP_MIN_STD",
                           "SNAP_SEGMENTS", "SNAP_CLUSTER_TOL", "SNAP_CLUSTER_MIN", "SNAP_MOVE_MIN", "SNAP_REF_MIN",
                           "SNAP_MATCH_MAX", "SNAP_DROP", "SNAP_DROP_ALONE", "SNAP_SHARP", "SNAP_SHIFT_STEP",
                           "SNAP_NEIGHBOURS", "MAX_SNAP_FLAGS"],
             "quoted": {"SNAP_MATCH_MAX": "to {} or less", "SNAP_DROP": "falls {} or more below its neighbours",
                       "SNAP_DROP_ALONE": "(or by {} or more in one)", "SNAP_SHIFT_STEP": "the move steps by {} px of 360"}},
    "snap_aligned": {"category": "snap", "bullet": "snap", "real": True, "flags": False,
                     "constants": ["ALIGN_STEP", "ALIGN_JOIN", "ALIGN_MAIN", "ALIGN_SPAN", "ALIGN_MIN_BLOCKS", "ALIGN_MOVE_PX",
                                   "ALIGN_STEADY_PX"],
                     "quoted": {"ALIGN_STEP": "changes by more than {} grey levels",
                                "ALIGN_SPAN": "a band across at least {} of the frame's width or height",
                                "ALIGN_MIN_BLOCKS": "(at least {} blocks of the small frame)",
                                "ALIGN_MOVE_PX": "the fitted move stepping by {} px of 360"},
                     "basis": "114 real takes of one 9:16 film", "reported_in": "aligned_snap_regions"},
    "pop_aligned": {"category": "pop", "bullet": "pop", "real": True, "flags": False,
                    "constants": ["POP_STEP", "POP_RATIO", "POP_WINDOW", "POP_HOT_MAX", "POP_MOVE_BLOCKS",
                                  "POP_MIN_CLUSTER", "POP_ISOLATION_S", "MAX_POP_FLAGS"],
                    "quoted": {}, "basis": "114 real takes of one 9:16 film", "reported_in": "aligned_pop_regions"},
    "tone": {"category": "tone", "bullet": "tone", "real": True, "flags": True, "basis": "114 real takes of one 9:16 film",
             "constants": ["TONE_STEP", "TONE_RATIO", "TONE_WINDOW", "TONE_CELLS", "MAX_TONE_FLAGS"],
             "quoted": {"TONE_STEP": "a step of {} grey levels or more",
                       "TONE_RATIO": "at least {} times the median step around it",
                       "TONE_CELLS": "with at least {} of the 9 cells moving the same way"}},
}

# The flags `local_checks` raises from the file's own properties, not from a measure of the picture's change (so not in
# MEASURES): each category and what it is read from. `fps` and `audio` are probes of the file (ffprobe, volumedetect);
# `audio` is raised only for a shot that wants sound (`audio_wanted`), and `fps` against the film's frame rate.
FILE_FLAGS = {"length": "the clip's duration against the plan", "shape": "the frame's aspect",
              "fps": "the frame rate the file reports", "audio": "the sound track's presence and level",
              "motion": "the frame difference of the clip's busiest half second", "frozen": "a run of unchanged frames at the head or tail"}


def find_jumps(d, fps: float, *, floor: float = JUMP_FLOOR, ratio: float = JUMP_RATIO,
               window_s: float = JUMP_WINDOW_S) -> list:
    """Times (s) of the sudden jumps in `d`, the mean grey-level change from each frame to the next."""
    import numpy as np

    w = max(2, round(window_s * fps))
    out = []
    for i, x in enumerate(d):
        if x <= floor:
            continue
        around = np.concatenate([d[max(0, i - w):i], d[i + 1:i + 1 + w]])
        if x > ratio * (float(around.mean()) if len(around) else 0.0):
            out.append(round((i + 1) / fps, 2))
    return out


def find_pop_regions(blocks, fps: float) -> list:
    """The pops in a clip, in time order: [{"t": seconds, "step": i, "box": (r0, c0, r1, c1)}]. `blocks`: for each step
    from one frame to the next, the mean grey-level change in each 8x8 block (an array of shape steps x rows x
    columns). `box` is the cluster's bounding box in block units, rows and columns r0..r1 and c0..c1 with r1 and c1
    EXCLUSIVE. `t` is the first frame that shows the change, round((i + 1) / fps, 2); frame i is the one before and
    frame i + 1 the one after. The first and last steps are not judged. See POP_MOVE_BLOCKS for the rule; more than
    MAX_POP_FLAGS pops keeps the ones with the biggest clusters."""
    import cv2
    import numpy as np

    blocks = np.nan_to_num(np.asarray(blocks, dtype=np.float32))  # (a block the warp left empty is no change)
    n = len(blocks)
    sharp = {}
    for i in range(1, n - 1):
        step = blocks[i]
        if not (step > POP_STEP).any():
            continue
        around = np.concatenate([blocks[max(0, i - POP_WINDOW):i], blocks[i + 1:i + 1 + POP_WINDOW]])
        hot = (step > POP_STEP) & (step > POP_RATIO * around.max(axis=0))
        if POP_MOVE_BLOCKS <= int(hot.sum()) < POP_HOT_MAX * hot.size:
            sharp[i] = hot
    near = round(POP_ISOLATION_S * fps)
    found = []
    for i, hot in sharp.items():
        if any(j != i and abs(j - i) <= near for j in sharp):
            continue
        count, _, stats, _ = cv2.connectedComponentsWithStats(hot.astype(np.uint8), connectivity=8)
        if count != 2 or stats[1, cv2.CC_STAT_AREA] < POP_MIN_CLUSTER:
            continue
        x, y, w, h = (int(stats[1, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH,
                                                  cv2.CC_STAT_HEIGHT))
        found.append((int(stats[1, cv2.CC_STAT_AREA]), {"t": round((i + 1) / fps, 2), "step": i,
                                                          "box": (y, x, y + h, x + w)}))
    found.sort(key=lambda f: -f[0])
    return sorted((r for _, r in found[:MAX_POP_FLAGS]), key=lambda r: r["step"])


def find_aligned_pops(blocks, fits, fps: float, jumps=(), pop_times=()) -> list:
    """The pops of a clip during a camera move, in time order, the ones `find_pop_regions` cannot see on the raw change
    (the move itself changes every block): the same list of {"t", "step", "box"}, each with "aligned": True and the
    step's "matrix" (the camera move, a 2x3 list, for `pop_zoom`). `blocks`: the change of each 8x8 block of each step
    once the move is taken out (`alignment.aligned_blocks`); `fits`: the `alignment.Fit` of each step. The rule is
    `find_pop_regions`'s, run on those blocks, and a step is kept only where its own fit exists and the camera moved
    (at least alignment.MOVE_PX) in a step within POP_WINDOW of it: elsewhere the raw rule has seen the same
    picture. A pop within 1 step of a `pop_times` time (the raw pops), or within 2 steps of a `jumps` time (a cut) is left to
    those measures."""
    import numpy as np

    n = len(fits)
    if len(blocks) != n or n < 3:
        return []
    moved = [f.matrix is not None and alignment.move_px(f.matrix) >= alignment.MOVE_PX for f in fits]
    near_jump = {round(t * fps) - 1 + k for t in jumps for k in range(-2, 3)}
    out = []
    for r in find_pop_regions(blocks, fps):
        i = r["step"]
        if fits[i].matrix is None or not any(moved[max(0, i - POP_WINDOW):i + POP_WINDOW + 1]):
            continue
        if i in near_jump or any(abs(r["t"] - p) <= 1.5 / fps for p in pop_times):
            continue
        out.append({**r, "aligned": True, "matrix": np.asarray(fits[i].matrix, dtype=float).tolist()})
    return out


def _pop_size(region) -> int:
    r0, c0, r1, c1 = region["box"]
    return (r1 - r0) * (c1 - c0)


def find_tone_jumps(tones, fps: float, jumps=(), pop_times=(), *, step: float = TONE_STEP, ratio: float = TONE_RATIO,
                    window: int = TONE_WINDOW, cells: int = TONE_CELLS) -> list:
    """The exposure or colour jumps of a clip, in time order: [{"t": seconds, "step": i, "kind": "exposure" or
    "colour", "change": grey levels}]. `tones`: for each frame, the mean B, G, R of its 3x3 cells (frames x 3 x 3 x 3).
    `t` is the first frame that shows the change, as for `find_pop_regions`. See TONE_STEP for the rule; `step`, `ratio`,
    `window` and `cells` stand in for TONE_STEP, TONE_RATIO, TONE_WINDOW and TONE_CELLS (a calibration sweeps them)."""
    import numpy as np

    tones = np.asarray(tones, dtype=np.float32)
    n = len(tones) - 1
    if n < 2 * window + 1:
        return []
    b, g, r = tones[..., 0], tones[..., 1], tones[..., 2]
    series = {"exposure": 0.114 * b + 0.587 * g + 0.299 * r, "colour red": r - g, "colour blue": b - g}
    found = {}
    for name, signal in series.items():
        d = np.diff(signal.reshape(len(tones), 9), axis=0)  # (steps, 9)
        glob = d.mean(axis=1)
        for i in range(1, n - 1):
            if abs(glob[i]) < step:
                continue
            around = np.abs(np.concatenate([glob[max(0, i - window):i], glob[i + 1:i + 1 + window]]))
            if abs(glob[i]) < ratio * max(float(np.median(around)), 0.5):
                continue
            same = (np.sign(d[i]) == np.sign(glob[i])) & (np.abs(d[i]) >= abs(glob[i]) / 3)
            if int(same.sum()) < cells:
                continue
            if i not in found or abs(glob[i]) > found[i][1]:
                found[i] = (name.split()[0], float(abs(glob[i])))
    near_jump = {round(t * fps) - 1 + k for t in jumps for k in range(-2, 3)}
    out, last = [], -9
    for i in sorted(found):
        t = round((i + 1) / fps, 2)
        if i in near_jump or any(abs(t - p) <= 0.1 for p in pop_times):
            continue
        if i - last <= 2 and out:  # a blip and its return, or a two-frame change: one flag, the bigger step
            if found[i][1] > out[-1]["change"]:
                out[-1].update(t=t, step=i, kind=found[i][0], change=round(found[i][1], 1))
        else:
            out.append({"t": t, "step": i, "kind": found[i][0], "change": round(found[i][1], 1)})
        last = i
    out.sort(key=lambda r: -r["change"])
    return sorted(out[:MAX_TONE_FLAGS], key=lambda r: r["step"])


def find_pops(blocks, fps: float) -> list:
    """Times (s) of things that appear or vanish in place: the `t` of each of `find_pop_regions`."""
    return [r["t"] for r in find_pop_regions(blocks, fps)]


def _highpass(p):
    """`p` (frames, L) with its SNAP_HIPASS-sample moving average removed (slow light changes drop out)."""
    import numpy as np

    k = SNAP_HIPASS
    padded = np.pad(p, ((0, 0), (k // 2, k // 2)), mode="reflect")
    c = np.cumsum(np.pad(padded, ((0, 0), (1, 0))), axis=1, dtype=np.float64)
    return (p - (c[:, k:] - c[:, :-k]) / k).astype(np.float32)


def _segment_corr(a, b, S: int):
    """corr[step, segment, shift + S]: the Pearson correlation of each of SNAP_SEGMENTS segments of the centre of
    `a` (steps x L, the frames before) with the windows of `b` (the frames after) from -S to +S samples away.
    NaN where the segment (or a window) is flat."""
    import numpy as np
    from numpy.lib.stride_tricks import sliding_window_view

    n, L = a.shape
    m = (L - 2 * S) // SNAP_SEGMENTS
    wins = sliding_window_view(b, m, axis=1)  # (steps, L - m + 1, m)
    out = np.full((n, SNAP_SEGMENTS, 2 * S + 1), np.nan, dtype=np.float32)
    for j in range(SNAP_SEGMENTS):
        seg = a[:, S + j * m:S + (j + 1) * m]
        seg = seg - seg.mean(axis=1, keepdims=True)
        sn = np.sqrt((seg * seg).sum(axis=1))
        w = wins[:, j * m:j * m + 2 * S + 1, :]
        w = w - w.mean(axis=2, keepdims=True)
        wn = np.sqrt((w * w).sum(axis=2))
        corr = np.einsum("nsl,nl->ns", w, seg) / np.maximum(wn * sn[:, None], 1e-6)
        corr[(sn < 1.0 * np.sqrt(m))[:, None] | (wn < 1e-3)] = np.nan
        out[:, j] = corr
    return out


def _cluster(corr, S: int, floor: float = SNAP_CLUSTER_MIN, need: int = 3):
    """(shift, quality) per step from `corr` of `_segment_corr`: `shift` is the median best shift of the segments
    that agree (the modal one and those within SNAP_CLUSTER_TOL px), NaN unless at least `need` agree, their median
    correlation (`quality`) is at least `floor` and no other cluster of the same size disagrees."""
    import numpy as np

    n = len(corr)
    ok = ~np.isnan(corr).all(axis=2)
    best = np.where(ok, np.nanargmax(np.where(np.isnan(corr), -2.0, corr), axis=2), 0) - S
    top = np.take_along_axis(corr, (best + S)[:, :, None], axis=2)[:, :, 0]
    near = (np.abs(best[:, :, None] - best[:, None, :]) <= SNAP_CLUSTER_TOL) & ok[:, :, None] & ok[:, None, :]
    count = near.sum(axis=2) * ok  # (steps, candidate)
    lead = count.argmax(axis=1)
    most = count[np.arange(n), lead]
    gap = np.abs(best - best[np.arange(n), lead][:, None])
    tie = ((count == most[:, None]) & (gap > 2 * SNAP_CLUSTER_TOL)).any(axis=1)
    members = near[np.arange(n), lead] & ok
    shift = np.where(members, best, np.nan).astype(np.float64)
    quality = np.where(members, top, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # a step with no agreeing segment is all NaN
        shift, quality = np.nanmedian(shift, axis=1), np.nanmedian(quality, axis=1)
    bad = (most < need) | tie | ~(quality >= floor)
    return np.where(bad, np.nan, shift), np.where(bad, np.nan, quality)


def _around(x, i: int, k: int = SNAP_NEIGHBOURS):
    import numpy as np

    return np.concatenate([x[max(0, i - k):i], x[i + 1:i + 1 + k]])


def _nanmedian(x) -> float:
    import numpy as np

    x = np.asarray(x, dtype=np.float64)
    x = x[~np.isnan(x)]
    return float(np.median(x)) if len(x) else float("nan")


def _third_best(x) -> float:
    """The third largest of the segments' correlations, NaN with fewer than 3: a character over up to three of the six
    segments does not lower it, a change of the whole row does."""
    import numpy as np

    x = np.sort(np.asarray(x, dtype=np.float64)[~np.isnan(x)])
    return float(x[-3]) if len(x) >= 3 else float("nan")


def _band_shifts(profiles, max_frac: float = SNAP_MAX_SHIFT_FRAC) -> tuple:
    """(shift, match, sharp) for one band: `profiles` (frames, L). `shift[i]` and `match[i]` are for the step from
    frame i to frame i + 1 (NaN where not measured: a flat band, no agreeing segments for the shift), `sharp[i]` is the
    band's high-passed standard deviation in frame i. `match` is the third best of the segments' correlations at
    the step's shift, or at the move of the steps around it where no shift is found (NaN with fewer than 3 of those)."""
    import numpy as np

    p = _highpass(np.asarray(profiles, dtype=np.float32))
    sharp = p.std(axis=1)
    S = max(1, int(p.shape[1] * max_frac))
    corr = _segment_corr(p[:-1], p[1:], S)
    shift, _ = _cluster(corr, S)
    textured = (sharp[:-1] >= SNAP_MIN_STD) & (sharp[1:] >= SNAP_MIN_STD)
    shift[~textured] = np.nan
    use = shift.copy()
    for i in np.flatnonzero(np.isnan(shift)):
        around = _around(shift, int(i))
        use[i] = _nanmedian(around) if (~np.isnan(around)).sum() >= 3 else np.nan
    idx = np.clip(np.nan_to_num(np.round(use), nan=0).astype(int) + S, 0, 2 * S)
    at = np.take_along_axis(corr, idx[:, None, None], axis=2)[:, :, 0]
    match = np.array([_third_best(row) for row in at])
    match[~textured | np.isnan(use)] = np.nan
    return shift, match, sharp


def _fast_step(profile, i: int) -> bool:
    """Whether the step from frame i to i + 1 of one band is a coherent fast move: a shift of more than the usual
    search that 5 of the 6 segments agree on and match at 0.9 or better, over a search of a quarter of the profile (a row of pieces
    that changed order moves some pieces by about as much, but not five segments of six the same way)."""
    import numpy as np

    p = _highpass(np.asarray(profile[i:i + 2], dtype=np.float32))
    S = p.shape[1] // 4
    shift, _ = _cluster(_segment_corr(p[:1], p[1:], S), S, 0.9, 5)
    return bool(abs(shift[0]) > int(p.shape[1] * SNAP_MAX_SHIFT_FRAC))


def _limits(over: dict) -> dict:
    """The limits of `find_set_snaps`: the module's constants, with those named in `over` replaced."""
    out = {"drop": SNAP_DROP, "drop_alone": SNAP_DROP_ALONE, "match_max": SNAP_MATCH_MAX, "ref_min": SNAP_REF_MIN,
           "shift_step": SNAP_SHIFT_STEP, "move_min": SNAP_MOVE_MIN}
    unknown = set(over) - set(out)
    if unknown:
        raise TypeError(f"find_set_snaps: unknown limit {sorted(unknown)[0]}")
    return {**out, **over}


def _axis_snaps(prof, axis: str, fps: float, info: dict, lim: "dict | None" = None) -> list:
    """The snaps along one axis, before the cuts and pops are taken out: `prof` (frames, bands, L). See
    `find_set_snaps`."""
    import numpy as np

    lim = lim or _limits({})
    frames, nb, L = prof.shape
    steps = frames - 1
    shifts, matches, sharps = (np.array(v) for v in zip(*(_band_shifts(prof[:, b]) for b in range(nb))))
    k = SNAP_NEIGHBOURS
    textured = np.median(sharps, axis=1) >= SNAP_MIN_STD
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        across = np.nanmedian(shifts, axis=0)  # what the bands did: a character in a few of them does not move it
    agree = (np.abs(shifts - across) <= np.maximum(1.0, 0.5 * np.abs(across))).sum(axis=0)  # 1 px, or half the move
    across[(~np.isnan(shifts)).sum(axis=0) < min(2, int(textured.sum()))] = np.nan  # (one band alone can be all there is)
    across[agree * 2 < (~np.isnan(shifts)).sum(axis=0)] = np.nan  # the bands disagree (a dolly, a thing moving): no move
    valid = ~np.isnan(across)
    total = np.pad(np.where(valid, across, 0.0), (1, 0)).cumsum()
    count = np.pad(valid.astype(int), (1, 0)).cumsum()
    lo, hi = np.clip(np.arange(steps) - k, 0, steps), np.clip(np.arange(steps) + k + 1, 0, steps)
    n_valid = count[hi] - count[lo]
    mean = (total[hi] - total[lo]) / np.maximum(n_valid, 1)
    moving = (n_valid > 0) & (np.abs(mean) >= lim["move_min"])
    info["moving_steps"][axis] = int(moving.sum())
    if not moving.any():
        return []
    alone = int(textured.sum()) == 1

    def kept(j):  # the bands agree on a move within the usual search, near the move around it: not a whip
        near = _around(across, j)
        near = near[~np.isnan(near)]
        return not np.isnan(across[j]) and len(near) >= 3 and abs(across[j] - float(np.median(near))) <= 2.0

    cand = {}  # (band, step) -> (kind, drop)
    for b in range(nb):
        if not textured[b]:
            continue
        m, s, sh = matches[b], shifts[b], sharps[b]
        for i in np.flatnonzero(moving):
            i = int(i)
            if not np.isnan(m[i]) and m[i] <= lim["match_max"]:
                ref_all = _around(m, i)
                ref_all = ref_all[~np.isnan(ref_all)]
                if len(ref_all) >= 6:
                    ref = float(np.median(ref_all))
                    mad = float(np.median(np.abs(ref_all - ref)))
                    before, after = sh[max(0, i - k):i], sh[i + 2:i + 2 + k]  # a redraw may change the contrast for good
                    if (ref >= lim["ref_min"] and ref - m[i] >= max(lim["drop"], 4 * max(mad, 0.02))
                            and (not len(before) or sh[i] >= SNAP_SHARP * float(np.median(before)))
                            and (not len(after) or sh[i + 1] >= SNAP_SHARP * float(np.median(after)))):
                        cand[(b, i)] = ("match", float(ref - m[i]))
                        continue
            if np.isnan(s[i]):
                continue
            left, right = s[max(0, i - k):i], s[i + 1:i + 1 + k]
            left, right = left[~np.isnan(left)], right[~np.isnan(right)]
            if len(left) < 3 or len(right) < 3:
                continue
            ml, mr = float(np.median(left)), float(np.median(right))
            if ((np.abs(left - ml) > 1.0).sum() > 1 or (np.abs(right - mr) > 1.0).sum() > 1 or abs(ml - mr) > 2.0):
                continue  # steady: at most one step a side is off by more than 1 px (a hitch next door)
            mid = (ml + mr) / 2
            dev = float(s[i] - mid)
            if abs(dev) < lim["shift_step"]:
                continue
            nxt = s[i + 1] - mid if i + 1 < steps else np.nan
            prv = s[i - 1] - mid if i > 0 else np.nan
            if abs(nxt) <= 2.0 and abs(prv) <= 2.0:
                cand[(b, i)] = ("shift", 0.0)
    out = []
    for (b, i), (kind, drop) in cand.items():
        partner = any(((b + d, j) in cand) for d in (-1, 1) for j in (i - 1, i, i + 1))
        if alone or partner or (kind == "match" and drop >= lim["drop_alone"]):
            out.append((b, i, kind, drop))
    regions = []
    for i in sorted({i for _, i, _, _ in out}):
        here = [(b, kind, drop) for b, j, kind, drop in out if j == i]
        if regions and i <= regions[-1]["step"] + 1:
            regions[-1]["_all"] += here
            continue
        regions.append({"step": i, "_all": here})
    found = []
    for r in regions:
        i, here = r["step"], r["_all"]
        bands = sorted({b for b, _, _ in here})
        if any(not kept(j) and any(_fast_step(prof[:, b], j) for b in bands)
               for j in (i - 1, i, i + 1) if 0 <= j < steps):
            continue  # a whip moves the whole frame; a row that jumped alone while the rest kept its move is a snap
        kind = "match" if any(kd == "match" for _, kd, _ in here) else "shift"
        first = [b for b, kd, _ in here if kd == kind]
        refs = [_nanmedian(_around(matches[b], i)) for b in first]
        ref_shifts = [_nanmedian(_around(shifts[b], i)) for b in first]
        if kind == "match":
            shift = ref_shift = _nanmedian(ref_shifts)
        else:
            shift, ref_shift = _nanmedian([shifts[b][i] for b in first]), _nanmedian(ref_shifts)
        found.append({"t": round((i + 1) / fps, 2), "step": i, "axis": axis,
                      "band": [int(bands[0] * SNAP_BAND_STEP), int(bands[-1] * SNAP_BAND_STEP + SNAP_BAND)],
                      "bands": len(bands), "kind": kind,
                      "match": float(_nanmedian([matches[b][i] for b in first])) if kind == "match"
                      else float(_nanmedian([matches[b][i] for b in bands])),
                      "ref": float(_nanmedian(refs)), "shift": float(shift), "ref_shift": float(ref_shift),
                      "_drop": float(max(d for _, kd, d in here if kd == kind))})
    return found


def find_set_snaps(cols, rows, fps: float, jumps=(), pop_times=(), info: "dict | None" = None, **limits) -> list:
    """The one-frame changes of the set during a sideways or vertical camera move, in time order:
    [{"t", "step", "axis": "x" | "y", "band": [lo, hi], "bands", "kind": "match" | "shift", "match", "ref", "shift",
    "ref_shift"}]. `cols`: (frames, 9, 360), the column profile of each of 9 horizontal bands of the frame (a sideways
    move shows as a left-right shift of it); `rows`: (frames, 5, 320), the row profile of each of 5 vertical bands (an
    up-down move). `step` i is the step from frame i to i + 1 and `t` the first frame that shows the change, as in
    `find_pop_regions`. `band` is in the 360x640 frame: rows lo..hi for axis x, columns for axis y. Kind `match`: the
    band stops matching the frame before once the move is taken out; kind `shift`: the move steps once.
    A snap within 2 steps of a `jumps` time (a cut) or 0.1 s of a `pop_times` time is left to those measures. At most
    MAX_SNAP_FLAGS are returned: the biggest drops, `match` before `shift`. `info`, when a dict, is filled with
    {"moving_steps": {"x": n, "y": n}}: how many steps were judged as camera moving. `limits` (any of `drop`, `drop_alone`,
    `match_max`, `ref_min`, `shift_step`, `move_min`) stand in for SNAP_DROP, SNAP_DROP_ALONE, SNAP_MATCH_MAX, SNAP_REF_MIN,
    SNAP_SHIFT_STEP and SNAP_MOVE_MIN (a calibration sweeps them). See SNAP_BAND and the comment above it for the rule."""
    import numpy as np

    info = {} if info is None else info
    info["moving_steps"] = {"x": 0, "y": 0}
    found = []
    for axis, prof in (("x", cols), ("y", rows)):
        prof = np.asarray(prof, dtype=np.float32)
        if len(prof) > 2 * SNAP_NEIGHBOURS + 1:
            found += _axis_snaps(prof, axis, fps, info, _limits(limits))
    cuts = [round(t * fps) - 1 for t in jumps]
    found = [r for r in found if not any(abs(r["step"] - c) <= 2 for c in cuts)
             and not any(abs(r["t"] - t) <= 0.1 + 1e-9 for t in pop_times)]
    found.sort(key=lambda r: (r["kind"] == "shift", -r["_drop"]))
    kept = sorted(found[:MAX_SNAP_FLAGS], key=lambda r: r["step"])
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in kept]


def _neighbours(values, i: int, k: int = SNAP_NEIGHBOURS) -> tuple:
    """(left, right): the entries of `values` (a list of arrays or None) k steps either side of i, the None left out."""
    left = [v for v in values[max(0, i - k):i] if v is not None]
    right = [v for v in values[i + 1:i + 1 + k] if v is not None]
    return left, right


def _steady(side, centre) -> bool:
    """At most one of `side` (arrays) is further than ALIGN_STEADY_PX from `centre`, on any coordinate."""
    import numpy as np

    return sum(float(np.abs(v - centre).max()) > ALIGN_STEADY_PX for v in side) <= 1


def _snap_flagged(region: dict) -> bool:
    """Whether a snap region raises a Flag: its path's measure is calibrated well enough to (see MEASURES)."""
    return MEASURES["snap_aligned" if region["kind"] in ("aligned", "move") else "snap"]["flags"]


def find_aligned_snaps(blocks, fits, fps: float, jumps=(), pop_times=()) -> list:
    """The one-frame changes of the set during any camera move, in time order, the ones `find_set_snaps` cannot see
    (it follows only a sideways or vertical shift): [{"t", "step", "axis": "x" | "y", "band": [lo, hi], "bands": 0,
    "kind": "aligned" | "move", "residual", "ref_residual", "move_px", "ref_move_px"}]. `blocks`: the change of each 8x8
    block of each step once the camera move is taken out (`alignment.aligned_blocks`; NaN, a block the warp left
    empty, counts as no change); `fits`: the `alignment.Fit` of each step. `t`, `step` and `band` are as for
    `find_set_snaps` (a `move` has the whole frame as its band). `residual` is the mean change of the hot blocks (for
    `move`, 0) and `ref_residual` the same blocks' median change in the steps around; `move_px` is how far the largest
    corner of the frame moves in the step and `ref_move_px` the median of the steps around. A step is judged only
    where the camera moves around it (at least SNAP_MOVE_MIN px) and when its own fit exists. A snap within 2 steps of
    a `jumps` time (a cut) or 0.1 s of a `pop_times` time is left to those measures; at most MAX_SNAP_FLAGS are
    returned, the biggest residual against its neighbours first. See ALIGN_SPAN and the comment above SNAP_BAND for
    the rule."""
    import cv2
    import numpy as np

    n = len(fits)
    if n < 2 * SNAP_NEIGHBOURS + 1 or len(blocks) != n:
        return []
    blocks = np.nan_to_num(np.asarray(blocks, dtype=np.float32))
    moves = [None if f.matrix is None else alignment.corner_move(f.matrix).ravel() for f in fits]
    size = [None if m is None else float(np.abs(m).max()) for m in moves]

    def moving(i):  # the camera moves around this step: the median of its neighbours' largest corner move
        left, right = _neighbours(size, i)
        both = left + right
        return len(both) >= 3 and float(np.median(both)) >= SNAP_MOVE_MIN

    sharp = {}  # first step -> (hot blocks, last step): one step that changes for good, or a pair that goes and comes back
    for i in range(1, n - 1):
        if fits[i].matrix is None:
            continue
        for last in (i, i + 1):  # a one-frame redraw is two steps, in and out, each the other's neighbour
            if last > n - 2 or fits[last].matrix is None:
                continue
            step = blocks[i:last + 1].min(axis=0)
            if not (step > ALIGN_STEP).any():
                continue
            around = np.concatenate([blocks[max(0, i - POP_WINDOW):i], blocks[last + 1:last + 1 + POP_WINDOW]])
            hot = (step > ALIGN_STEP) & (step > POP_RATIO * around.max(axis=0))
            if POP_MOVE_BLOCKS <= int(hot.sum()) < POP_HOT_MAX * hot.size and (
                    i not in sharp or hot.sum() > sharp[i][0].sum()):
                sharp[i] = (hot, last)  # (the one with more hot blocks: a pair has a step's ghost as a single)
    near = round(POP_ISOLATION_S * fps)
    found = []
    rows, cols = blocks.shape[1:]
    for i, (hot, last) in sharp.items():
        if not moving(i):
            continue
        joined = cv2.dilate(hot.astype(np.uint8), np.ones((2 * ALIGN_JOIN + 1, 2 * ALIGN_JOIN + 1), np.uint8))
        count, labels, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
        areas = [int((hot & (labels == c)).sum()) for c in range(1, count)]
        main = 1 + int(np.argmax(areas)) if areas else 0
        mine = hot & (labels == main)
        ys, xs = np.nonzero(mine)
        if not areas or int(mine.sum()) < ALIGN_MIN_BLOCKS or int(mine.sum()) < ALIGN_MAIN * int(hot.sum()):
            continue
        r0, r1, c0, c1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
        wide, tall = (c1 - c0) >= ALIGN_SPAN * cols, (r1 - r0) >= ALIGN_SPAN * rows
        if not (wide or tall):
            continue
        box = np.zeros(hot.shape, bool)
        box[r0:r1, c0:c1] = True
        if any(not i <= j <= last and j <= last + near and sharp[j][1] >= i - near and int((sharp[j][0] & box).sum()) >= POP_MOVE_BLOCKS
               for j in sharp):
            continue  # another sharp change in the same part of the frame within POP_ISOLATION_S
        axis = "x" if (c1 - c0) / cols >= (r1 - r0) / rows else "y"
        lo, hi = (r0, r1) if axis == "x" else (c0, c1)
        ref = [float(blocks[j][mine].mean()) for j in range(max(0, i - SNAP_NEIGHBOURS), min(n, last + SNAP_NEIGHBOURS + 1))
               if not i <= j <= last and fits[j].matrix is not None]
        left, right = _neighbours(size, i)
        found.append({"t": round((i + 1) / fps, 2), "step": i, "axis": axis,
                      "band": [int(lo * 16), int(hi * 16)], "bands": 0, "kind": "aligned",
                      "residual": float(blocks[i][mine].mean()), "ref_residual": float(np.median(ref)) if ref else 0.0,
                      "move_px": float(size[i]), "ref_move_px": float(np.median(left + right)),
                      "_score": float(blocks[i][mine].mean() / max(float(np.median(ref)) if ref else 0.0, 1.0))})
    for i in range(1, n - 1):
        if moves[i] is None or not moving(i):
            continue
        left, right = _neighbours(moves, i)
        if len(left) < 3 or len(right) < 3:
            continue
        ml, mr = np.median(left, axis=0), np.median(right, axis=0)
        if not (_steady(left, ml) and _steady(right, mr)) or float(np.abs(ml - mr).max()) > 2.0:
            continue
        mid = (ml + mr) / 2
        dev = float(np.abs(moves[i] - mid).max())
        if dev < ALIGN_MOVE_PX:
            continue
        before, after = moves[i - 1], moves[i + 1]
        if before is None or after is None or float(np.abs(after - mid).max()) > 2.0 or float(np.abs(before - mid).max()) > 2.0:
            continue  # the move does not step and stay: the next frame makes it up, or the step before was off too
        found.append({"t": round((i + 1) / fps, 2), "step": i, "axis": "x", "band": [0, 640], "bands": 0,
                      "kind": "move", "residual": 0.0, "ref_residual": 0.0, "move_px": float(size[i]),
                      "ref_move_px": float(np.abs(mid).max()), "_score": dev})
    cuts = [round(t * fps) - 1 for t in jumps]
    found = [r for r in found if not any(abs(r["step"] - c) <= 2 for c in cuts)
             and not any(abs(r["t"] - t) <= 0.1 + 1e-9 for t in pop_times)]
    found.sort(key=lambda r: (r["kind"] == "move", -r["_score"]))
    kept = []
    for r in found:  # the one change can show as a band and as a step of the move: the band stands
        if all(abs(r["step"] - k["step"]) > 2 for k in kept):
            kept.append(r)
    kept = sorted(kept[:MAX_SNAP_FLAGS], key=lambda r: r["step"])
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in kept]


def snap_box(region: dict) -> tuple:
    """(r0, c0, r1, c1) of a snap's band in 8x8 blocks of the 180x320 grid, r1 and c1 exclusive, as `find_pop_regions`
    gives them: all the columns of an x band, all the rows of a y band. The band is on the 360x640 grid (16 px a block)."""
    lo, hi = region["band"]
    a, b = lo // 16, -(-hi // 16)
    return (a, 0, b, 23) if region["axis"] == "x" else (0, a, 40, b)


def jump_flags(times: list) -> list:
    return [Flag("jump", "high", f"sudden jump at {t}s", t) for t in times[:MAX_JUMP_FLAGS]]


# A planned hold longer than this is flagged with its length. From one film's 62 takes: the kept takes had 26 planned
# holds, the longest 2.6 s, 4 of them longer than 1.5 s; the rejected takes had 68, the longest 4.0 s, 16 of them
# longer than 1.5 s. So a hold over 1.5 s is found in kept and rejected takes alike: its length does not tell a good
# take from a bad one, and the flag is a reason to look and trim, not to reject.
HOLD_LONG_S = 1.5


def held_seconds(d, fps: float) -> tuple:
    """(head, tail): seconds from the first frame, and back from the last, over which the change from frame to
    frame in `d` stays under STILL. 0.0 where the clip moves from the first (or to the last) frame.

    A keyframe re-encodes a still picture and gives one change of 0.6 to 0.9 in the middle of a hold, so a single
    change of STILL or more with two still frames on each side does not end the run; two or more in a row do. A single
    changed frame within two frames of either end of the clip counts as motion, so a keyframe there ends the hold."""
    import numpy as np

    d = np.asarray(d)
    still = d < STILL
    moving = [int(k) for k in np.flatnonzero(~still)
              if not (2 <= k < len(d) - 2 and still[k - 2:k].all() and still[k + 1:k + 3].all())]
    if not len(moving):
        return round(len(d) / fps, 2), round(len(d) / fps, 2)
    return round(moving[0] / fps, 2), round((len(d) - 1 - moving[-1]) / fps, 2)


def busiest_motion(d, fps: float) -> float:
    """The mean change per frame of the busiest half second of `d`, each half second's largest step left out, so that
    one keyframe or one sudden change of a still picture does not pass for movement. A clear action among long holds
    keeps the median of the clip under STILL, and this over it."""
    import numpy as np

    d = np.sort(np.lib.stride_tricks.sliding_window_view(d, min(max(2, round(fps / 2)), len(d))), axis=1)
    return float(d[:, :max(1, d.shape[1] - 1)].mean(axis=1).max())


def frozen_flags(d, fps: float, dur: float, *, hold_head: bool = False, hold_tail: bool = False,
                 video_s: "float | None" = None) -> list:
    """Flags for a frozen first or last half second of `d`. A hold the plan expects (`hold_head`, `hold_tail`: the
    take starts from a designed frame, or ends on one, or the clay is still there) is not a flaw, unless it runs
    longer than HOLD_LONG_S: then a medium flag gives its length, so that a long hold can be trimmed. The times of
    the tail flags count back from the end of the video (`video_s`; `dur`, the container's, when it is not given),
    which an audio track can outlast."""
    end = dur if video_s is None else video_s
    q = max(1, round(fps / 2))  # half a second
    head, tail = held_seconds(d, fps) if len(d) else (0.0, 0.0)
    flags = []
    if hold_head:
        if head > HOLD_LONG_S:
            flags.append(Flag("frozen", "medium", f"holds still for the first {head:.1f}s (a hold is planned there; "
                              f"over {HOLD_LONG_S:g}s is long, check it is wanted)", 0.0))
    elif len(d) > 2 * q and d[:q].mean() < STILL:
        flags.append(Flag("frozen", "medium", "frozen first half second", 0.0))
    if hold_tail:
        if tail > HOLD_LONG_S:
            flags.append(Flag("frozen", "medium", f"holds still for the last {tail:.1f}s (a hold is planned there; "
                              f"over {HOLD_LONG_S:g}s is long, check it is wanted)", round(end - tail, 2)))
    elif len(d) > 2 * q and d[-q:].mean() < STILL:
        flags.append(Flag("frozen", "medium", "frozen last half second", round(end - 0.5, 2)))
    return flags


def shown_frozen_flags(d, fps: float, dur: float, head: "float | None", trim: "float | None", *, video_s: float,
                       hold_head: bool = False, hold_tail: bool = False) -> tuple:
    """(flags, held): `frozen_flags` and `held_seconds` of the part of the take the cut shows, from its row's "head"
    to its "trim": a hold that they leave out is not in the film. Times stay the take's own."""
    from story_shorts import flaw_fixes

    total = len(d) + 1
    first, end = edit_ops.take_range(total, trim, head, fps) if len(d) else (0, total)
    if end - first < 2:  # cut points that leave nothing are the cut's to refuse; the whole take is judged here
        first, end = 0, total
    cut = (first, end) != (0, total)
    shown_s = (end - first) / fps if cut else video_s
    shown = d[first:end - 1]
    flags = frozen_flags(shown, fps, dur, hold_head=hold_head, hold_tail=hold_tail, video_s=shown_s)
    if cut:
        for f in flags:
            f.fix = flaw_fixes.suggest_fix(f, shown_s)  # an end of what is shown is an end of the take to the cut
            f.at = round(f.at + first / fps, 2)
    return flags, held_seconds(shown, fps) if len(shown) else (0.0, 0.0)


def planned_holds(shot) -> tuple:
    """(head, tail): whether the plan expects the take to hold still at its start and at its end. A frames-route
    take that starts from a designed start frame or from a chain may hold its head; one with a designed end frame
    may hold its tail. A Blender or driver take is judged against its clay or driver render (`clay_holds`); any other
    route plans none."""
    if shot.route != "frames":
        return False, False
    if shot.chain_from:
        return True, bool(shot.chain_end)
    return bool(shot.frames), len(shot.frames) > 1


def _is_blend(seg, residual: float = DISSOLVE_RESIDUAL, ramp: float = DISSOLVE_RAMP, light: "float | None" = None) -> bool:
    """Whether the frames `seg` (first to last) are two different pictures cross-fading."""
    import numpy as np

    a, b = seg[0], seg[-1]
    ends = float(np.abs(a - b).mean())
    if ends < DISSOLVE_ENDS or min(float(a.std()), float(b.std())) < DISSOLVE_MIN_STD:
        return False
    if float(np.corrcoef(a.ravel(), b.ravel())[0, 1]) > DISSOLVE_CORR:
        return False  # the same picture, dimmer or moved
    if light is not None and abs(float((a - b).mean())) >= light * ends:
        return False  # (the longer windows only) nearly every pixel got darker, or every one lighter: a fade or a light change, not a second picture
    n = len(seg) - 1
    resid = np.mean([np.abs(seg[i] - (a + (b - a) * i / n)).mean() for i in range(1, n)])
    if float(resid) >= residual * ends:
        return False
    span = float(((b - a) ** 2).sum())  # how far along a to b each frame is: a steady ramp, not a hold then a cut
    return all(abs(float(((seg[i] - a) * (b - a)).sum()) / span - i / n) < ramp for i in range(1, n))


def _blend_stretches(frames, n: int, **limits) -> list:
    """(first, last) frame numbers of each stretch of blends `n` frames long, overlapping ones joined."""
    out, i = [], 0
    while i + n < len(frames):
        if not _is_blend(frames[i:i + n + 1], **limits):
            i += 1
            continue
        j = i
        while j + 1 + n < len(frames) and _is_blend(frames[j + 1:j + n + 2], **limits):
            j += 1
        out.append((i, j + n))
        i = j + n + 1
    return out


def find_dissolves(frames, fps: float, *, windows=DISSOLVE_WINDOWS_S) -> list:
    """Times (s, the middle of each stretch) of possible dissolves or double exposures in `frames`, small grey
    pictures (2-D arrays): stretches, in any window of `windows` (seconds), where the two ends differ strongly and
    every frame between is close to a blend of them. Stretches that overlap or touch, from one window or several,
    are one dissolve. No single step is big, so the jump rule cannot see these.

    The flag is `medium`: a reason to step through the frames, not a verdict, and it never turns `keep` into `fix`.
    It finds a cross-fade of about 0.3 to 1 s between two clearly different pictures (30 or more grey levels apart) on
    a still camera; at 40 grey levels it finds one up to about 1.5 s, and at 60 up to about 2.5 s.
    It can miss a cross-fade between similar pictures (the same palette or the same set), a cross-fade slower than
    about half a second between a darker and a brighter picture, a slower fade, a ghost that fades in and out again,
    and a fade on a moving shot.
    It can be raised when there is no dissolve by a pan over a high-contrast picture, a fade or a brightness change on
    a moving shot, and a strong light change in one picture.
    The thresholds were set on synthetic clips; the window lengths were checked on one film's 62 real takes (one real
    dissolve, found by the 0.5, 0.75 and 1.0 s windows and missed by the 0.3 s one alone; no window flagged any of the
    other 61)."""
    found = sorted(s for w in windows
                   for s in _blend_stretches(frames, max(3, round(w * fps)), **DISSOLVE_TIGHT.get(w, {})))
    merged = []
    for first, last in found:
        if merged and first <= merged[-1][1] + 1:  # overlaps or touches the one before: one dissolve
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return [round((first + last) / 2 / fps, 2) for first, last in merged]


def frame_series(clip, *, pictures: bool = False, blocks: "list | None" = None, profiles: "list | None" = None,
                 tones: "list | None" = None, aligned: "list | None" = None) -> tuple:
    """(d, fps, first, pictures): `d` is the mean grey-level change from each frame to the next (at 180x320), `fps`,
    the first frame, and (when `pictures`) every frame as a small grey 2-D array for the dissolve check. When
    `blocks` is a list, the change of each 8x8 block from each frame to the next is appended to it (for `find_pop_regions`).
    When `profiles` is a list, each frame adds (cols, rows) to it (for `find_set_snaps`): the frame, grey at 360x640, as
    the mean of each of 9 horizontal bands (shape 9 x 360) and of each of 5 vertical bands (5 x 320, a 640-row profile
    averaged in pairs), the bands SNAP_BAND long every SNAP_BAND_STEP. When `tones` is a list, each frame adds the mean
    B, G, R of its 3x3 cells (for `find_tone_jumps`). When `aligned` is a list, each step adds (fit, blocks) to it
    (for `find_aligned_snaps`): the `alignment.Fit` of the camera move from one frame to the next, made on the grey
    360x640 frames, and the change of each 8x8 block of the 180x320 frame once that move is taken out. Only two
    frames are held, so memory stays flat."""
    import cv2
    import numpy as np

    cap, prev, diffs, first, small = cv2.VideoCapture(str(clip)), None, [], None, []
    prev_grey = None
    fps = cap.get(cv2.CAP_PROP_FPS) or media.FPS
    while True:
        ok, f = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(cv2.resize(f, (180, 320)), cv2.COLOR_BGR2GRAY).astype(np.int16)
        if first is None:
            first = f
        if prev is not None:
            step = np.abs(g - prev)
            diffs.append(float(step.mean()))
            if blocks is not None:
                h, w = step.shape[0] // 8 * 8, step.shape[1] // 8 * 8
                blocks.append(step[:h, :w].reshape(h // 8, 8, w // 8, 8).mean(axis=(1, 3)).astype(np.float32))
        if pictures:
            small.append(cv2.resize(g.astype(np.float32), (45, 80), interpolation=cv2.INTER_AREA))
        grey = None
        if profiles is not None or aligned is not None:
            grey = cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (360, 640), interpolation=cv2.INTER_AREA)
        if profiles is not None:
            profiles.append(_snap_profiles(f, grey))
        if aligned is not None:
            if prev_grey is not None:
                fit = alignment.fit_step(prev_grey, grey)
                aligned.append((fit, alignment.aligned_blocks(prev, g, fit)))
            prev_grey = grey
        if tones is not None:
            tones.append(cv2.resize(f, (3, 3), interpolation=cv2.INTER_AREA).astype(np.float32))
        prev = g
    cap.release()
    return np.array(diffs), fps, first, small


def _snap_profiles(frame, grey=None) -> tuple:
    """(cols, rows) of one frame for the set snap check: see `frame_series`. `grey`: the frame already grey at 360x640."""
    import cv2
    import numpy as np

    if grey is None:
        grey = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (360, 640), interpolation=cv2.INTER_AREA)
    g = grey.astype(np.float32)
    top = np.arange(0, 640 - SNAP_BAND + 1, SNAP_BAND_STEP)
    left = np.arange(0, 360 - SNAP_BAND + 1, SNAP_BAND_STEP)
    rc = np.concatenate([np.zeros((1, 360), np.float32), g.cumsum(axis=0)])
    cols = (rc[top + SNAP_BAND] - rc[top]) / SNAP_BAND  # (9, 360)
    cc = np.concatenate([np.zeros((640, 1), np.float32), g.cumsum(axis=1)], axis=1)
    rows = ((cc[:, left + SNAP_BAND] - cc[:, left]) / SNAP_BAND).T  # (5, 640)
    return cols, rows.reshape(len(left), 320, 2).mean(axis=2)


def clay_holds(clay_mp4, planned_s: float) -> tuple:
    """(head, tail): whether the clay itself is still in its first and last half second, measured the way the take
    is. Where the clay holds, the take's hold is planned. Only the first `planned_s` seconds count (a clay is
    padded past its real length)."""
    d, fps, _, _ = frame_series(clay_mp4)
    d = d[:max(round(planned_s * fps) - 1, 0)]
    q = max(1, round(fps / 2))
    if len(d) <= 2 * q:
        return False, False
    return bool(d[:q].mean() < STILL), bool(d[-q:].mean() < STILL)


def _snap_text(r: dict) -> str:
    """The flag text for a region of `find_set_snaps` or `find_aligned_snaps`."""
    lo, hi = r["band"]
    third = (lo + hi) / 2 / (640 if r["axis"] == "x" else 360)
    part = ("upper", "middle", "lower") if r["axis"] == "x" else ("left", "middle", "right")
    where = (f"band of the set at the {part[min(int(third * 3), 2)]} part of the frame" if r["axis"] == "x"
             else f"{part[min(int(third * 3), 2)]} part of the set")
    if r["kind"] == "move":
        return (f"the camera move steps in one frame around {r['t']}s (the corners of the frame move "
                f"{r['move_px'] / 360 * 100:.1f}% of the frame width at once where the move runs "
                f"{r['ref_move_px'] / 360 * 100:.1f}%): step through every frame around it at full frame rate")
    if r["kind"] == "aligned":
        return (f"the set may redraw in one frame around {r['t']}s while the camera moves (the {where} changes "
                f"{r['residual']:.0f} grey levels once the move is taken out, where it changes "
                f"{r['ref_residual']:.0f} in the frames around): step through every frame around it at full frame "
                "rate; a piece passing in front of another is parallax and passes")
    if r["kind"] == "match":
        return (f"the set may redraw in one frame around {r['t']}s while the camera moves (the {where} stops following "
                "the move for one frame): step through every frame around it at full frame rate; a piece passing in "
                "front of another is parallax and passes")
    L = 360 if r["axis"] == "x" else 320
    return (f"the camera move steps in one frame around {r['t']}s (the {where} shifts {abs(r['shift']) / L * 100:.1f}% "
            f"of the frame {'width' if r['axis'] == 'x' else 'height'} where the move runs "
            f"{abs(r['ref_shift']) / L * 100:.1f}%): step through every frame around it at full frame rate")


def local_checks(clip, planned_s, prev_last=None, aspect="9:16", *, trimmed=False, hold_head=False,
                 hold_tail=False, audio_wanted=True, head=None, trim=None) -> tuple:
    """Free measurements: (flags, metrics).

    `trimmed`: the clip was cut to exactly `planned_s` (a Blender take, cut to its clay's real length), so a video
    more than 0.1 s short of it came back short from the model: a high flag.
    `hold_head`, `hold_tail`: the plan expects the take to hold still at its start or end (see `planned_holds`
    and `clay_holds`), so that is not flagged as frozen.
    `head`, `trim`: the cut points of the take's row; a frozen head or tail is measured between them.
    `audio_wanted`: False for a shot the plan mutes ("audio": {"mute": true}): a missing or silent track is then
    not a flaw."""
    import cv2
    import numpy as np

    media.require_ffmpeg()
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration:stream=codec_type,width,height,duration",
                        "-of", "json", str(clip)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        info = json.loads(r.stdout)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        dur = float(info["format"]["duration"])
    except (ValueError, KeyError, StopIteration):
        raise ProjectError(f"could not read {Path(clip).name} as a video") from None
    try:
        video_s = float(v["duration"])
    except (KeyError, ValueError):
        video_s = dur
    vol = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(clip), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                         errors="replace").stderr
    mean = re.search(r"mean_volume: ([-\d.]+) dB", vol)

    block_steps, profiles, tone_frames, aligned_steps = [], [], [], []
    d, fps, first, small = frame_series(clip, pictures=True, blocks=block_steps, profiles=profiles, tones=tone_frames,
                                        aligned=aligned_steps)
    q = max(1, round(fps / 2))  # half a second
    median = float(np.median(d)) if len(d) else 0.0
    busiest = busiest_motion(d, fps) if len(d) else 0.0
    jumps = find_jumps(d, fps)
    dissolves = find_dissolves(small, fps)
    pop_regions = find_pop_regions(block_steps, fps) if block_steps else []
    pops = [r["t"] for r in pop_regions]
    fits = [fit for fit, _ in aligned_steps]
    aligned_pops = find_aligned_pops([b for _, b in aligned_steps], fits, fps, jumps, pops)
    if MEASURES["pop_aligned"]["flags"]:  # (a pop wins over a snap or a tone jump of the same moment, as a raw one does)
        pop_regions = sorted(sorted(pop_regions + aligned_pops, key=_pop_size, reverse=True)[:MAX_POP_FLAGS],
                             key=lambda r: r["step"])
        pops = [r["t"] for r in pop_regions]
    snap_info = {"moving_steps": {"x": 0, "y": 0}}
    snap_regions = []
    if len(profiles) > 2 * SNAP_NEIGHBOURS + 1:
        snap_regions = find_set_snaps(np.stack([c for c, _ in profiles]), np.stack([r for _, r in profiles]), fps,
                                      jumps, pops, info=snap_info)
    aligned_regions = find_aligned_snaps([b for _, b in aligned_steps], fits, fps, jumps, pops)
    aligned_regions = [r for r in aligned_regions if all(abs(r["step"] - k["step"]) > 2 for k in snap_regions)]
    if MEASURES["snap_aligned"]["flags"]:
        snap_regions = sorted((snap_regions + aligned_regions)[:MAX_SNAP_FLAGS], key=lambda r: r["step"])
    tone_jumps = find_tone_jumps(tone_frames, fps, jumps, pops)
    # The detectors count the frames the take stores, at its average rate. A variable-rate take's frames are not where
    # that puts them, so its head and trim are looked up among its
    # frames, and every time found is turned into the take's.
    try:
        times, end = media.frame_times(clip)
    except ValueError:
        times, end = [], 0.0
    gaps = np.diff(times)
    variable = len(gaps) > 0 and float(gaps.max() - gaps.min()) > 0.25 * float(np.median(gaps))

    def own(t):
        """The take's second of the time `t`, found by counting frames."""
        if not variable or t is None:
            return t
        k = max(round(t * fps), 0)
        return round(times[k] if k < len(times) else end, 2)

    if variable:
        head, trim = (None if t is None else bisect.bisect_left(times, t - 1e-6) / fps for t in (head, trim))
    frozen, held = shown_frozen_flags(d, fps, dur, head, trim, video_s=video_s, hold_head=hold_head,
                                      hold_tail=hold_tail)
    jumps, dissolves, pops = ([own(t) for t in found] for found in (jumps, dissolves, pops))
    for r in (*pop_regions, *aligned_pops, *snap_regions, *tone_jumps):
        r["t"] = own(r["t"])
    for f in frozen:
        f.at = own(f.at)

    match = None
    if prev_last is not None and first is not None:
        a = imread(prev_last)
        if a is not None:
            a = cv2.cvtColor(a, cv2.COLOR_BGR2HSV)
            b = cv2.cvtColor(cv2.resize(first, (a.shape[1], a.shape[0])), cv2.COLOR_BGR2HSV)
            ha, hb = (cv2.calcHist([x], [0, 1], None, [30, 32], [0, 180, 0, 256]) for x in (a, b))
            match = round(float(cv2.compareHist(cv2.normalize(ha, ha), cv2.normalize(hb, hb), cv2.HISTCMP_CORREL)), 2)

    flags = []
    if trimmed and video_s < planned_s - 0.1:
        flags.append(Flag("length", "high", f"length {video_s:.2f}s, short of the {planned_s:g}s it was trimmed to "
                          "(the clay's length): the restyle came back short"))
    elif abs(dur - planned_s) > 0.6:
        # a take that runs long has the flaw after the planned end (`at`, so it can be trimmed off); a short one has no time
        flags.append(Flag("length", "medium", f"length {dur:.1f}s, planned {planned_s}s", planned_s if dur > planned_s else None))
    if not media.aspect_ok(v["width"], v["height"], aspect):
        flags.append(Flag("shape", "high", f"not {aspect} ({v['width']}x{v['height']})"))
    try:
        rate = media.clip_fps(clip)
    except ProjectError:
        rate = media.FPS  # a rate that cannot be read is not a miss
    if variable or abs(rate - media.FPS) > conformance.FPS_TOL:
        found = f"a variable frame rate, {rate:.2f} fps on average" if variable else f"frame rate {rate:.2f} fps"
        flags.append(Flag("fps", "medium", f"{found}; the film is {media.FPS} fps: the cut reads the take by time, so "
                          "its head and trim are still seconds of the take, but frames are repeated or left out and "
                          "motion can stutter"))
    if audio_wanted and not mean:
        flags.append(Flag("audio", "medium", "no audio track"))
    elif audio_wanted and float(mean.group(1)) < -55:
        flags.append(Flag("audio", "medium", f"audio nearly silent ({mean.group(1)} dB)"))
    flags += frozen
    if len(d) and median < STILL and busiest < STILL:
        flags.append(Flag("motion", "medium", "almost no motion in the whole clip"))
    flags += jump_flags(jumps)
    for t in dissolves[:MAX_DISSOLVE_FLAGS]:
        flags.append(Flag("dissolve", "medium", f"possible dissolve or double exposure around {t}s: "
                          "step through the frames around it", t))
    for r in pop_regions:
        t = r["t"]
        flags.append(Flag("pop", "medium", f"something appears or vanishes in place around {t}s "
                          f"({'while the camera moves: ' if r.get('aligned') else ''}a region changes "
                          "sharply in one frame): step through the frames around it; entering from a frame edge or "
                          "from behind something along a path is normal", t))
    for r in snap_regions:
        if _snap_flagged(r):
            flags.append(Flag("snap", "medium", _snap_text(r), r["t"]))
    for r in tone_jumps:
        flags.append(Flag("tone", "medium", f"the exposure or colour of the whole frame jumps in one frame around "
                          f"{r['t']}s (the {r['kind']} moves {r['change']:g} grey levels at once): step through every "
                          "frame around it at full frame rate", r["t"]))
    metrics = {
        "duration_s": round(dur, 2), "video_s": round(video_s, 2), "size": f"{v['width']}x{v['height']}",
        "mean_volume_db": float(mean.group(1)) if mean else None,
        "motion_head": round(float(d[:q].mean()), 2) if len(d) else None,
        "motion_busiest": round(busiest, 2), "motion_mid": round(median, 2), "motion_tail": round(float(d[-q:].mean()), 2) if len(d) else None,
        "held_head_s": held[0], "held_tail_s": held[1],
        "jumps_s": jumps, "dissolves_s": dissolves, "pops_s": pops, "pop_regions": [{**r, "box": list(r["box"])} for r in pop_regions],
        "aligned_pops_s": [r["t"] for r in aligned_pops],
        "aligned_pop_regions": [{**r, "box": list(r["box"])} for r in aligned_pops],
        "snaps_s": [r["t"] for r in snap_regions], "snap_regions": snap_regions,
        "set_moving_steps": snap_info["moving_steps"], "tones_s": [r["t"] for r in tone_jumps],
        "camera_kind": alignment.camera_kind(fits), "aligned_fit_steps": sum(f.matrix is not None for f in fits),
        "unfit_steps": sum(f.matrix is None for f in fits),
        "aligned_snaps_s": [r["t"] for r in aligned_regions], "aligned_snap_regions": aligned_regions,
        "planned_holds": [n for n, h in (("head", hold_head), ("tail", hold_tail)) if h],
        "first_frame_match_prev": match,
    }
    return flags, metrics


def intended_images(root: Path, shot, limit: int = 6) -> list:
    """The shot's own start/end frames or ingredient images: what the clip was asked to look like."""
    if shot.chain_from:  # starts from the previous shot's last frame, which is passed separately
        names = ([shot.chain_end] if shot.chain_end else []) + list(shot.attach)
    else:
        names = list(shot.frames) + list(shot.attach)
    paths = [Path(root) / n for n in names]
    return [p for p in paths if p.is_file()][:limit]


class GroupInputs(NamedTuple):
    """What a group call sent the clip's piece, read from the group's file."""
    sent: frozenset  # the image paths (as the shot file writes them) the call sent for this piece
    start: str  # how the call started: "chain", "frame" or "" (a take from references or the first shot is not one)
    head: bool  # the call starts from a frame or a chain and this is the first piece
    tail: bool  # the call sent an end frame and this is the last piece
    refs: bool  # the call sent the group's references


def group_inputs(root, piece) -> "GroupInputs | None":
    """What the group call sent that bears on `piece` (a shotfile.GroupPiece), from `05_prompts/<group>.md`: the first
    piece's start frame or chain frame, the last piece's end frame, and the references of a reference group. A shot's own
    image that is not among them was not sent. None when the group file cannot be read."""
    try:
        g = shotfile.parse_group(root, piece.group)
    except ProjectError:
        return None
    first, last = piece.index == 1, piece.index == piece.of
    frame_group = g.mode == "i2v"
    end = g.chain_end if g.chain_from else (g.frames[1] if len(g.frames) > 1 else None)
    sent = []
    if frame_group and first and not g.chain_from:
        sent += g.frames[:1]
    if frame_group and last and end:
        sent.append(end)
    if not frame_group:
        sent += g.attach
    start = ("chain" if g.chain_from else "frame") if frame_group and first else ""
    return GroupInputs(frozenset(sent), start, frame_group and first, bool(end) and last, not frame_group and bool(g.attach))


def intended_label(piece, name: str = "", inputs: "GroupInputs | None" = None) -> str:
    """The label of a shot's own start/end frame or ingredient image. In a group, only the images the call sent for this
    piece are what it was generated from; the others are the shot's plan, and the review is told so."""
    if piece is None:
        return "REFERENCES this shot was generated from"
    sent = inputs.sent if inputs else None
    if sent is None:  # the group file is gone: only the first piece is taken to have been sent its own images
        sent_here = piece.index == 1
    else:
        sent_here = name in sent
    if sent_here:
        return "REFERENCES this shot was generated from"
    return "DESIGNED for this shot, not sent to the model (the group call did not send it)"


def resolution_text(res: str, size: str) -> str:
    """How the review prompt names the take's resolution: its Takes row's res (e.g. 720p) and its
    measured size (e.g. 720x1280); "low-resolution" when its short side is under 720 px."""
    try:
        low = min(int(x) for x in size.split("x")) < 720
    except ValueError:
        low = False
    name = " ".join(x for x in (res, f"({size})" if res else size) if x)
    return ("a low-resolution " if low else "a ") + name


def previous_context(prev_id, have_prev: bool, prev_kind: str, prev_take: str, same_scene: bool) -> str:
    """The review prompt's paragraph about the previous shot, in one of three wordings (plus "no previous shot"):
    compared with the kept take, compared with something provisional, or could not be compared."""
    if not prev_id:
        return "There is no previous shot to compare with."
    if not have_prev:
        return (f"Shot {prev_id} comes before this one, but it has no readable take or end frame yet, so this clip could not "
                "be compared with it. Do not report a difference from the previous shot.")
    if prev_kind == PREV_KEPT:
        what = f"the last frame of the kept take of shot {prev_id}."
    elif prev_kind == PREV_NEWEST:
        what = (f"the last frame of {prev_take}, the newest take of shot {prev_id}. That take has not been picked as the "
                "keeper, so it is provisional: report a difference from it only when it is clearly a continuity error.")
    elif prev_kind == PREV_OLDER:
        what = (f"the last frame of {prev_take}, an older take of shot {prev_id}: a newer take could not be read. That take "
                "has not been picked as the keeper, so it is provisional: report a difference from it only when it is "
                "clearly a continuity error.")
    else:
        what = (f"the designed end frame of shot {prev_id}, the picture its clip was asked to finish on. Shot {prev_id} "
                "has no take yet, so this is provisional: report a difference from it only when it is clearly a "
                "continuity error.")
    return (f"The image labelled PREVIOUS SHOT is {what} "
            + ("This shot continues the same scene, so the set, the lighting, the props and where everything is "
               "must follow on from it; a change of camera angle is fine, but the place and its contents must "
               "not change." if same_scene else
               "This shot is in a new place, so compare only the story state carried over: what each character "
               "is wearing and the state of the props."))


def _states_sentence(states: list) -> str:
    """Which panels the clip's light is compared with: one state for the whole clip, or each state in turn."""
    if len(states) == 1:
        return f'This shot\'s state is "{states[0]}"; compare the clip\'s light with that panel.'
    named = ", then ".join(f'"{s}"' for s in states)
    return (f"This shot changes light state, in this order: {named}. Compare the clip's light with the first panel "
            "before the stated change and with each later panel after its time, and report the change itself only "
            "when it does not happen as the LIGHTING line states.")


def look_light_text(look: "look_light.ShotLook | None") -> str:
    """The review prompt's LOOK AND LIGHT paragraph. Never empty: the MOOD KEY sentences are left out when the
    shot has no mood key text, and the COLOUR KEYS sentences when it has no colour key image or no light state."""
    mood = look.mood if look is not None else None
    mood_text = look.mood_text if look is not None else ""
    mood_part = (f' The shot\'s MOOD KEY is its grade on top of the base look: "{mood_text}". It is the key "{mood}" '
                 "of the film's colour script." if mood and mood_text else "")
    keys_part = ""
    if look is not None and look.colour_key and look.states and look.state_order:
        keys_part = (" The location's COLOUR KEYS image shows the same view in each light state, panels left to right "
                     f"in this order: {', '.join(look.state_order)}. {_states_sentence(look.states)}")

    def shown(path) -> bool:  # the same test the review's image list uses
        return path is not None and Path(path).is_file()

    style_img = look is not None and shown(look.style_image)
    mood_img = look is not None and shown(look.mood_image)
    n_texts = "Three" if mood_part else "Two"
    look_of = "the STYLE line or the mood key" if mood_part else "the STYLE line"
    labels = " or ".join(x for x, on in (("STYLE FRAME", style_img), ("MOOD KEY", mood_img)) if on)
    image_clause = f", or differs from the images labelled {labels}" if labels else ""
    return (f"LOOK AND LIGHT. {n_texts} texts say how this shot must look, and each holds through the whole clip "
            "unless a change is stated with its time. The STYLE line of the prompt is the base look: its rendering and "
            "its base grade (contrast, black level, saturation, grain, filter)."
            + mood_part +
            " The LIGHTING line says where the light comes from, its colour and strength, and the weather and "
            "atmosphere (rain, snow, fog, wet ground, dust, smoke, time of day); a change that starts \"From N s\" "
            "must happen at N s, not earlier and not later. Report as `look` a clip whose rendering or grade departs "
            f"from {look_of}, or drifts during the clip{image_clause}. Report as `light` a clip whose light comes "
            "from another source, colour or strength than "
            "LIGHTING states, whose weather differs from it, whose stated change does not happen at its time, or that "
            "changes without a stated reason. Compare the FIRST still with the LAST still for a slow drift."
            + keys_part +
            " The images are made by the same pipeline as the clip and can be wrong themselves: judge only the clip "
            "stills. High: a viewer sees another place, time, weather or mood than the one stated. Medium: noticeable "
            "on a second look. Low: a nitpick.")


def build_prompt(shot, spec, prev_id, have_prev, layout: list, resolution: str = "a", have_sheets: bool = False,
                 prev_kind: str = PREV_KEPT, prev_take: str = "", props: list | None = None,
                 look: "look_light.ShotLook | None" = None, group_note: str = "",
                 edit_note: str = "", names: tuple = (), plan: str = "") -> str:
    entry = next((s for s in spec["shots"] if isinstance(s, dict) and s.get("id") == shot.id), {})
    prev_entry = next((s for s in spec["shots"] if isinstance(s, dict) and s.get("id") == prev_id), {})
    same_scene = bool(prev_id) and prev_entry.get("scene") == entry.get("scene")
    rules = "\n".join(f"- {r}" for r in spec.get("continuity_rules", []))
    context = previous_context(prev_id, have_prev, prev_kind, prev_take, same_scene)
    if group_note:
        context += "\n\n" + group_note
    sheets = ("\n\nThe images labelled CHARACTER MODEL SHEETS show each character's true design: head-to-body "
              "proportions, limb length, shapes, colours and wardrobe. A character in the clip who differs from "
              "its model sheet is identity drift even when the clip matches the start frame, because the start "
              "frame can itself be off-model. Report it as high when a viewer would see a different character "
              "(for example a body much bigger or smaller against the head than on the sheet, or longer limbs)."
              if have_sheets else "")
    prop_text = ""
    if props:  # (name, locked description) of each prop the shot names; the paragraph is absent without one
        prop_text = ("\n\nPROP DESIGNS. Each prop below has its own design: its described shape, parts, colours and "
                     "the number of its parts are what it must look like. Where an image is labelled PROP DESIGN, that "
                     "image and the text are the truth for the prop's design. A prop in the clip that differs from its "
                     "design (for example a plain brass disc for a compass with an engraved lid) is a prop-design "
                     "flaw: report it with the category prop_design: medium, or high when the beat is about that prop. The design image is not "
                     "evidence that the prop appears in the clip: report only what the CLIP stills show.\n"
                     + "\n".join(f"- {name}: {text}" for name, text in props))
    legend = "\n".join(f"{i}. {label}" for i, label in enumerate(layout, 1))
    route = getattr(shot, "route", "frames")  # (a stand-in shot without one is judged as a frames shot)
    watch = clip_review.watch_text(spec, shot.id, names, route)
    asked = "".join(f"\n\n{text}" for text in (plan, watch, edit_note) if text)
    categories = clip_review.categories(CATEGORIES, spec, shot.id, route, bool(edit_note))
    return f"""You are the script supervisor of a short film. The images attached before this text are, in order:
{legend}

Study the stills of this generated clip for shot {shot.id} one by one, in time order, and find every continuity error and generation flaw. The plain CLIP stills are half a second apart (about 12 frames), so a character or prop that moves by itself and moved far between two of them moved: it did not teleport. Where an image is labelled CLIP zoom on a possible pop, it shows the region of the pop, the frame before on the left and the frame after on the right: something present on one side and absent on the other, with no path from the frame edge or from behind something, is an object_permanence issue. Where an image is labelled CLIP zoom on a possible set snap, compare the set pieces in the band on the left with those on the right: if their order, gaps or sizes differ although the camera moved only a little between the two frames, that is a set_continuity issue, high when a viewer would notice it. Report a pop, a vanish or a teleport only where the images labelled CLIP close-up (a few frames apart, taken where a measurement fired: a jump, a dissolve, a possible set snap, an exposure or colour jump, or a thing appearing or vanishing in place) show it, or where a thing is missing from two or more plain stills in a row. Where a character or prop is missing in one plain still and present in the next, say from the close-ups whether it came from the frame edge, from behind something along a path, or appeared in place, and report a pop only for the in-place case. Otherwise compare each still with the one before it for things that change.

The set must hold still too, and a slow change is tiny between two neighbouring stills. So also compare the FIRST still with the LAST still, and the middle one with both, for slow changes to the set: a floor, wall, doorway or set piece widening, shifting or bending. On a still camera the set does not change at all. While the camera moves, static set pieces at about the same depth keep their order and the gaps between them. A nearer piece moves farther across the frame than a farther one, in the same direction, and may pass in front of it: that is parallax and correct. A piece that slides against its neighbours at the same depth, moves the opposite way across the frame from the rest of the set, or changes size without the camera nearing it is set_continuity.

What this shot must show (continuity line):
{entry.get('state', '')}

The prompt it was generated from:
{shot.prompt}

Rules for the whole film:
{rules}

{context}

Check: object permanence (anything appearing, vanishing, duplicating or changing shape or colour without cause), identity drift (a character's look, colours, wardrobe or proportions changing), scale (sizes that contradict the rules or change during the clip), set continuity (the place changing during the clip or not following the previous shot), logic and physics (impossible actions, passing through solid things, floating, wrong direction of travel), anatomy (extra or missing ears, eyes, limbs, melting faces), prompt adherence (the asked action or camera move not happening, or something unasked happening) and the film's rules.

The images labelled REFERENCES are what this shot was generated from (its start and end frames, or its ingredient images): they show the intended look, set and sizes. They are made by the same pipeline as the clip and can be wrong themselves, so a pose, proportion or action that breaks a character's model sheet or one of the film's rules is a flaw even when a reference shows it. Judge only the clip stills; never report something seen only in a reference.{sheets}{prop_text}

{look_light_text(look)}{asked}

This is {resolution} take watched on a phone. Ignore details too small to read at that size unless they are clearly wrong. Severity: "high" = a viewer notices it on the first watch and it breaks the story or the world (a character or object vanishes, appears or changes, the place changes, a wrong size that is obvious, a broken rule); "medium" = noticeable on a second look; "low" = a nitpick.

Report only real problems you can see, each with the time in seconds. The STYLE line of the prompt and the shot's mood key are the intended look: report a departure from them, not the style itself. Answer as JSON only:
{{"verdict": "keep" | "fix" | "reject", "score": 0-10, "summary": "one sentence", "issues": [{{"t": seconds, "category": one of {categories}, "severity": "high" | "medium" | "low", "what": "the problem"}}]}}
Verdict: "keep" only when no issue is high. "fix" when a trim or an edit would remove every high issue. "reject" when a high issue runs through the clip, so no trim or edit saves it. Most usable takes have small flaws: medium and low issues alone never make a take "fix" or "reject", and "reject" is for takes that cannot be rescued."""


QC_PHRASE = re.compile(r"\s*QC: \w+ [\d.?]+/10, \d+ issues \((\d+) high\)")  # its group: the high flags


def note_take(root: Path, sid: str, take: str, text: str) -> None:
    f = Path(root) / folders.PROMPTS / f"{sid}.md"
    if not f.is_file():
        raise ProjectError(f"no prompt file for {sid}: expected {folders.PROMPTS}/{sid}.md")
    with records.locked(f):  # read and write under one lock: a row another run added meanwhile stays
        lines = f.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if re.match(rf"\|\s*{take}\s*\|", line):
                cells = line.split("|")
                if len(cells) < 5:
                    continue
                notes = QC_PHRASE.sub("", cells[4]).strip()  # only the QC phrase: the user's trim/head notes stay
                cells[4] = f" {notes} QC: {text} "
                lines[i] = "|".join(cells)
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")


def adjusted_verdict(verdict, local_high: int, review_high: int) -> tuple:
    """(verdict, reason): the model's verdict, except that `keep` becomes `fix` while any high flag remains, local
    or from the review. The reason is None when the verdict stands. The one place a verdict is changed."""
    if verdict == "keep" and local_high + review_high:
        return "fix", (f"model said keep, but {local_high + review_high} high flag(s) remain "
                       f"({local_high} local, {review_high} from the review)")
    return verdict, None


def _rank_key(report: dict) -> tuple:
    """Sort key for a shot's takes, best first: adjusted verdict, then fewer high flags, then the higher score."""
    order = {"keep": 0, "fix": 1, "reject": 2}
    review = report.get("review") or {}
    highs = sum(1 for f in report.get("flags", []) if f.get("severity") == "high")
    score = review.get("score") if isinstance(review.get("score"), (int, float)) else 0
    return order.get(report.get("adjusted_verdict"), 3), highs, -score


def _reports_of_shot(folder: Path, sid: str) -> list:
    """(take, report) for every readable `<sid>_T<n>.json` in `folder`; one that cannot be read is skipped."""
    out = []
    for f in sorted(folder.glob(f"{sid}_T*.json")):
        take = f.stem[len(sid) + 1:]
        if not re.fullmatch(r"T\d+", take):
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out.append((take, data))
    return out


def print_rankings(reports: list) -> None:
    """One closing line per shot a run checked, best take first, when the shot has reports for more than one take.
    `reports` are the .md paths the run wrote. The other takes' reports are the ones already in the same folder
    (`<shot>_T*.json`), so a take checked on its own is ranked among the takes checked before it: nothing is
    reviewed again, and the numbers are read from the .json files."""
    folder_of = {}
    for md in reports:
        folder_of.setdefault(Path(md).stem.split("_")[0], Path(md).parent)
    for sid, folder in folder_of.items():
        rows = _reports_of_shot(folder, sid)
        if len(rows) < 2:
            continue
        rows.sort(key=lambda r: _rank_key(r[1]))
        parts = []
        for take, d in rows:
            score = (d.get("review") or {}).get("score")
            parts.append(f"{take} ({d.get('adjusted_verdict') or 'no review'}, "
                         f"{sum(1 for f in d.get('flags', []) if f.get('severity') == 'high')} high, "
                         f"{score if score is not None else '?'}/10)")
        print(f"{sid} ranking, best first: " + " > ".join(parts))


# The review sees a still every half second, which gets some categories wrong: a thing that moved far between two
# stills looks as if it popped in, vanished or teleported. A high issue with a time in one of these is checked once
# more on close-up stills before it stands.
SPARSE_WRONG = ("object_permanence", "set_continuity", "logic_physics")
MAX_CLOSE_UPS = 12
MAX_PROP_DESIGNS = 3  # prop hero images added to a review: more costs tokens and dilutes the check
CONFIRM_SCHEMA = {
    "type": "object",
    "properties": {"results": {"type": "array", "items": {
        "type": "object",
        "properties": {"index": {"type": "integer"}, "confirmed": {"type": "boolean"}, "reason": {"type": "string"}},
        "required": ["index", "confirmed", "reason"],
    }}},
    "required": ["results"],
}


def previous_label(previous: Previous) -> str:
    """How the legend names the PREVIOUS SHOT image."""
    return {PREV_KEPT: "PREVIOUS SHOT, last frame of its kept take",
            PREV_NEWEST: f"PREVIOUS SHOT, last frame of its newest take {previous.take} (not yet kept)",
            PREV_OLDER: f"PREVIOUS SHOT, last frame of its older take {previous.take} (not yet kept; a newer take was "
                        "unreadable)",
            PREV_END: "PREVIOUS SHOT, its designed end frame"}[previous.kind]


def confirm_prompt(shot_id: str, issues: list, layout: list, have_prev: bool = False, plan: str = "") -> str:
    slow = (" A set_continuity problem can be a slow change to the set: a floor, wall, doorway or set piece wider, shifted "
            "or bent in the last frame than in the first. It does not show between neighbouring frames: judge it on the "
            "CLIP first and last frames, and confirm it when they differ in that way. Set pieces at different depths "
            "move by different amounts while the camera moves (a nearer one farther, in the same direction, and it may "
            "pass in front of a farther one): that is parallax and correct. A piece that slides against neighbours at "
            "the same depth, moves the opposite way across the frame from the rest of the set, or changes size without the "
            "camera nearing it is the "
            "problem." if any(f.category == "set_continuity" for f in issues) else "")
    legend = "\n".join(f"{i}. {label}" for i, label in enumerate(layout, 1))
    listed = "\n".join(f"{n}. at {f.at:g}s, {f.category}: {f.text}" for n, f in enumerate(issues, 1))
    prev = (" The image labelled PREVIOUS SHOT is the last picture of the shot before this one. A problem that is a "
            "difference from the previous shot (the place, a prop, a colour or a costume that does not follow on) "
            "cannot be seen between neighbouring frames of this clip: judge it against that image, and answer "
            "confirmed = true when the clip's close-ups differ from it in the way described." if have_prev else "")
    planned = f"\n\n{plan}\n\n" if plan else ""
    return f"""You are the script supervisor of a short film. The images attached before this text are, in order:
{legend}

A first review of the generated clip for shot {shot_id} used stills half a second apart and reported the problems below. Stills that far apart can make fast motion look like something popping in, vanishing or teleporting. Study the close-up stills, which are only a few frames apart, around each time:

{listed}

For each problem, answer confirmed = true only when the close-up stills clearly show it (a thing really appears, vanishes, changes or breaks the physics between neighbouring frames, or is missing from them). Answer confirmed = false when the close-ups show ordinary continuous motion, or the thing is there all along, or you cannot see the problem. Give a short reason.{prev}{slow}{planned} Answer as JSON only:
{{"results": [{{"index": 1, "confirmed": true | false, "reason": "what the close-ups show"}}]}}"""


def confirm_high_issues(root, reviewer, cfg, clip, sid, take, parsed: list, duration: float,
                        previous: "Previous | None" = None, plan: str = "") -> "dict | None":
    """One more review call, on close-up stills, for the high issues in `parsed` that sparse stills get wrong.

    Returns None when there is nothing to confirm; else {"status": "done" | "failed", "note", ...}.
    A withdrawn issue stays in `parsed` (replaced in place) with its severity lowered to low and its text marked, so
    it no longer counts as high. When the call fails the first review stands. Its cost goes in as soon as it is
    known to be billed, before anything else is done with the answer. `previous` is sent too, so an issue that is a
    difference from the previous shot can be judged against it."""
    picked = [i for i, f in enumerate(parsed) if f.severity == "high" and f.at is not None
              and f.category in SPARSE_WRONG]
    if not picked:
        return None
    issues = [parsed[i] for i in picked]
    billed = False
    cut = 0
    tokens = None
    try:  # taking the close-ups can fail too (ffmpeg); the first review is already paid for and stands
        close, cut = dense_times([f.at for f in issues], duration, limit=MAX_CLOSE_UPS)
        shots = stills_at(clip, close)
        images = [data for _, data in shots]
        layout = [f"CLIP close-up frame at {t:.2f}s" for t, _ in shots]
        if any(f.category == "set_continuity" for f in issues):  # a slow change shows only between the ends
            last = round(max(duration - 0.05, 0.0), 2)
            for name, t in (("first", 0.0), ("middle", round(last / 2, 2)), ("last", last)):
                images.append(stills_at(clip, [t])[0][1])
                layout.append(f"CLIP {name} frame at {t:.2f}s")
        if previous:
            images.append(jpeg(previous.image))
            layout.append(previous_label(previous))
        # a refusal by the budget cap lands in the except below too: the first review stands, nothing is paid
        with spend.reserve(root, cfg, cfg.prices["review_call"], f"{sid}_{take} confirmation"):
            try:
                out = reviewer.review(images, confirm_prompt(sid, issues, layout, bool(previous), plan), CONFIRM_SCHEMA)
                billed = True
                tokens = getattr(reviewer, "last_usage", None)
                results = out.get("results")
                if not isinstance(results, list):
                    raise ValueError("results is not a list")
            except Exception as e:
                billed = billed or (isinstance(e, ReviewFailed) and e.billed)
                if billed:  # money first, inside the reservation
                    spend.record(root, "check-clip", f"{sid}_{take}", cfg.prices["review_call"], "confirmation call")
                raise
            spend.record(root, "check-clip", f"{sid}_{take}", cfg.prices["review_call"], "confirmation call")
    except Exception as e:  # the first review stands
        reason = str(e)[:200] or type(e).__name__
        return {"status": "failed", "reason": reason, "billed": billed,
                "note": f"confirmation of high issues failed: {reason}; the first review stands"}
    answers = {r.get("index"): r for r in results if isinstance(r, dict) and isinstance(r.get("confirmed"), bool)}
    done, withdrawn = [], 0
    for n, i in enumerate(picked, 1):
        f, r = parsed[i], answers.get(n)
        reason = str(r.get("reason", ""))[:200] if r else ""
        done.append({"t": f.at, "category": f.category, "what": f.text, "reason": reason,
                     "confirmed": r["confirmed"] if r else None})
        if r and not r["confirmed"]:
            withdrawn += 1
            parsed[i] = Flag(f.category, "low", f"withdrawn after a check on close-up stills ({reason}): {f.text}", f.at)
    note = f"high issues checked on close-up stills: {withdrawn} of {len(picked)} withdrawn"
    if cut:
        note += f" ({cut} close-up stills left out; at most {MAX_CLOSE_UPS} are sent)"
    out = {"status": "done", "issues": done, "note": note}
    if tokens is not None:
        out["tokens"] = tokens
    return out


def fps_of(clip) -> float:
    import cv2

    cap = cv2.VideoCapture(str(clip))
    try:
        return cap.get(cv2.CAP_PROP_FPS) or media.FPS
    finally:
        cap.release()


def pop_zoom(clip, region: dict, fps: float, matrix=None) -> "bytes | None":
    """JPEG of one pop: the cluster's box cut from the frame before the step (left) and the frame after (right), each
    labelled, the pair about POP_ZOOM_WIDTH wide. The box is mapped from the 180x320 analysis grid to the clip's pixels
    and padded by half its size on each side, at least POP_ZOOM_MIN grid pixels each way, inside the frame. The two
    frames are read in order, so they are exactly frames `step` and `step + 1`; None when the clip ends before them.
    `matrix` (2x3, on the 360x640 frame of `alignment`, the camera move of the step): the frame before is moved by it
    first, so a thing that stayed lies in the same place in both crops while the camera moved. The call for a pop found
    while the camera moves passes the region's own `matrix`."""
    import cv2
    import numpy as np

    step = region["step"]
    cap, frames = cv2.VideoCapture(str(clip)), {}
    for i in range(step + 2):
        ok, f = cap.read()
        if not ok:
            break
        if i >= step:
            frames[i] = f
    cap.release()
    if len(frames) < 2:
        return None
    r0, c0, r1, c1 = region["box"]
    x0, x1, y0, y1 = c0 * 8, c1 * 8, r0 * 8, r1 * 8  # grid pixels
    out = []
    h, w = frames[step].shape[:2]
    if matrix is not None:
        grid = np.diag([w / alignment.GRID[0], h / alignment.GRID[1]])  # the move, on this clip's pixels
        m = np.asarray(matrix, dtype=np.float64)
        moved = np.hstack([grid @ m[:, :2] @ np.linalg.inv(grid), grid @ m[:, 2:]])
        frames[step] = cv2.warpAffine(frames[step], moved, (w, h), borderMode=cv2.BORDER_REPLICATE)
    sx, sy = w / 180.0, h / 320.0
    box = []
    for lo, hi, limit in ((x0, x1, 180), (y0, y1, 320)):
        size = max(POP_ZOOM_MIN, (hi - lo) * 2)  # the box plus half its size each side
        mid = (lo + hi) / 2
        a = min(max(0.0, mid - size / 2), max(0.0, limit - size))
        box.append((a, min(float(limit), a + size)))
    (ax0, ax1), (ay0, ay1) = box
    px = [int(round(v)) for v in (ax0 * sx, ax1 * sx, ay0 * sy, ay1 * sy)]
    for label, i in (("before", step), ("after", step + 1)):
        crop = frames[i][px[2]:px[3], px[0]:px[1]]
        half = POP_ZOOM_WIDTH // 2
        crop = cv2.resize(crop, (half, max(1, round(crop.shape[0] * half / crop.shape[1]))),
                          interpolation=cv2.INTER_CUBIC)
        text = f"{label} {i / fps:.2f}s"
        cv2.rectangle(crop, (0, 0), (150, 22), (0, 0, 0), -1)
        cv2.putText(crop, text, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        out.append(crop)
    ok, buf = cv2.imencode(".jpg", np.hstack(out), [cv2.IMWRITE_JPEG_QUALITY, 88])
    return buf.tobytes() if ok else None


def snap_zoom(clip, region: dict, fps: float) -> "bytes | None":
    """JPEG of one set snap: its band cut from the frame before the step (left) and the frame after (right), the way
    `pop_zoom` cuts a pop's patch: full width for an x band, padded by half its height. None when the clip ends first."""
    return pop_zoom(clip, {"step": region["step"], "box": snap_box(region)}, fps)


ENDS_TILE = 360  # the longest side of one tile of the ends image, in pixels


def write_ends_image(clip, out: Path) -> Path:
    """Write `out`: the clip's first, middle and last frame side by side, then a fourth tile that blends the first
    and last 50/50, each tile labelled with its time. On a still camera the set shows no double image in the blend
    outside the characters; where the camera moves, the blend shows how far each thing travelled."""
    import cv2
    import numpy as np

    dur = video_seconds(clip)
    last = round(max(dur - 0.05, 0.0), 2)
    times = [0.0, round(last / 2, 2), last]
    frames = []
    with tempfile.TemporaryDirectory() as tmp:
        for t in times:
            img = imread(media.frame_at(clip, Path(tmp) / "f.png", t))
            if img is None:
                raise ProjectError(f"could not read the frame at {t}s of {Path(clip).name}")
            frames.append(img)
    h, w = frames[0].shape[:2]
    k = ENDS_TILE / max(h, w)
    size = (max(1, round(w * k)), max(1, round(h * k)))
    frames = [cv2.resize(f if f.shape[:2] == (h, w) else cv2.resize(f, (w, h)), size, interpolation=cv2.INTER_AREA)
              for f in frames]
    blend = cv2.addWeighted(frames[0], 0.5, frames[2], 0.5, 0)
    tiles = [label(f, f"{t:.2f}s") for f, t in zip(frames, times)]
    tiles.append(label(blend, f"blend {times[0]:.2f}s + {times[2]:.2f}s"))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    imwrite(out, np.hstack(tiles))
    return Path(out)


def _unique(regions, key) -> list:
    """`regions` without a second one for the same finding, as `key` names it: a path that flags has its regions in
    both lists of the report, as separate copies."""
    out, seen = [], set()
    for r in regions:
        k = key(r)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def _snap_candidates(metrics: dict) -> list:
    """Every set snap the take reports, flagged or not, once each: the band path's and the aligned path's (each path
    is already limited to MAX_SNAP_FLAGS, so all of them are here)."""
    return _unique(metrics.get("snap_regions", []) + metrics.get("aligned_snap_regions", []),
                   lambda r: (r.get("step", r["t"]), r["axis"], tuple(r["band"])))


def _pop_candidates(metrics: dict) -> list:
    """Every pop the take reports, flagged or not, once each: the first path's and the moving-camera path's."""
    return _unique(metrics.get("pop_regions", []) + metrics.get("aligned_pop_regions", []),
                   lambda r: (r.get("step", r["t"]), tuple(r["box"])))


def _reported_pops(metrics: dict) -> list:
    """The pops the take reports without a flag: the candidates that `pop_regions`, which holds the flagged ones, lacks."""
    flagged = {(r.get("step", r["t"]), tuple(r["box"])) for r in metrics.get("pop_regions", [])}
    return [r for r in _pop_candidates(metrics) if (r.get("step", r["t"]), tuple(r["box"])) not in flagged]


PORTRAIT_ASPECT = 9 / 16
MEASURED_SHAPE = "9:16"  # the shape the limits of a measure whose basis says so were measured on (see MEASURES)


def _shape_note(metrics: dict) -> "str | None":
    """A note when a measure whose limits were measured on one 9:16 film (limits in px of a 360x640 frame, every frame
    resized to it whatever its shape) found something in a clip of another shape (16:9, a letterboxed film): a px
    limit is then another share of the width, so what it found is a lead to look at, not a measured result."""
    try:
        w, h = (int(v) for v in metrics["size"].split("x"))
    except (KeyError, ValueError):
        return None
    if abs(w / h - PORTRAIT_ASPECT) <= 0.05 * PORTRAIT_ASPECT:
        return None
    found = [name for name, m in MEASURES.items() if MEASURED_SHAPE in m["basis"] and (
        (name == "tone" and metrics.get("tones_s")) or (name == "pop_aligned" and metrics.get("aligned_pop_regions"))
        or (name in ("snap", "snap_aligned") and _snap_candidates(metrics)))]
    if not found:
        return None
    return (f"this clip is {metrics['size']}, not {MEASURED_SHAPE}: the limits of the tone, snap and moving-camera pop "
            f"measures were measured on {MEASURED_SHAPE} takes only, so treat what they found as a lead to look at")


def _write_snap_crops(root, clip, sid, take, metrics: dict, notes: list) -> list:
    """Free, in both modes: write the before/after crop of each set snap to qc/clips/<sid>_<take>_snap_<t>.jpg (the
    ones of an earlier run of this take are removed first), name it in the region's "image" and in a note. Returns
    the JPEG bytes of the crops that were written, in order, for the review."""
    out_dir = Path(root) / "qc" / KIND
    for old in out_dir.glob(f"{sid}_{take}_snap_*.jpg"):
        try:
            old.unlink()
        except OSError as e:  # held open elsewhere: the checks go ahead without removing it
            notes.append(f"old snap zoom not removed: {_one_line(e)}")
    regions, written = _snap_candidates(metrics), []
    if not regions:
        return written
    out_dir.mkdir(parents=True, exist_ok=True)
    clip_fps = fps_of(clip)
    for region in regions:
        try:
            data = snap_zoom(clip, region, clip_fps)
            if not data:
                raise ValueError("the clip ends before the step")
            stem = f"{sid}_{take}_snap_{region['t']:.2f}"
            if sum(r["t"] == region["t"] for r in regions) > 1:  # the same step snaps on both axes: one crop each
                stem += f"_{region['axis']}"
            name = out_dir / f"{stem}.jpg"
            name.write_bytes(data)
        except Exception as e:  # a help for the reviewer; the checks go ahead without it
            notes.append(f"snap zoom not written: {_one_line(e)}")
            continue
        region["image"] = name.relative_to(root).as_posix()
        written.append((region, data))
        notes.append(f"snap zoom: {region['image']} (the band at {region['t']}s, the frame before beside the frame after)")
    return written


def _write_pop_crops(root, clip, sid, take, metrics: dict, notes: list) -> None:
    """Free, in both modes: write the before/after zoom of each pop that is reported without a flag (see
    MEASURES["pop_aligned"]) to qc/clips/<sid>_<take>_pop_<t>.jpg, as the snap crops are, name it in the region's
    "image" and in a note. The ones of an earlier run of this take are removed first. A reported pop is for the
    reviewer's eyes; only a flagged one goes into the paid review."""
    out_dir = Path(root) / "qc" / KIND
    for old in out_dir.glob(f"{sid}_{take}_pop_*.jpg"):
        try:
            old.unlink()
        except OSError as e:
            notes.append(f"old pop zoom not removed: {_one_line(e)}")
    regions = _reported_pops(metrics)
    if not regions:
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    clip_fps = fps_of(clip)
    for region in regions:
        try:
            data = pop_zoom(clip, region, clip_fps, region.get("matrix"))
            if not data:
                raise ValueError("the clip ends before the step")
            name = out_dir / f"{sid}_{take}_pop_{region['t']:.2f}.jpg"
            name.write_bytes(data)
        except Exception as e:  # a help for the reviewer; the checks go ahead without it
            notes.append(f"pop zoom not written: {_one_line(e)}")
            continue
        region["image"] = name.relative_to(root).as_posix()
        notes.append(f"pop zoom: {region['image']} (the patch at {region['t']}s, the frame before beside the frame after)")


def _sent_text(inputs: GroupInputs) -> str:
    parts = []
    if inputs.start == "chain":
        parts.append("the last frame of the shot before the group")
    elif inputs.start == "frame":
        parts.append("the first shot's start frame")
    if inputs.tail:
        parts.append("the last shot's end frame")
    if inputs.refs:
        parts.append("the group's references")
    return " and ".join(parts) if parts else "no image"


def group_note_text(piece, gid: str, inputs: "GroupInputs | None" = None) -> str:
    """The review prompt's paragraph for a clip that is one piece of a grouped take: `piece` is a shotfile.GroupPiece
    (index is the clip's place in the group, of is how many shots the group holds) and `inputs` is what the call sent
    for it (`group_inputs`)."""
    text = (f"This clip is shot {piece.index} of {piece.of} cut from one take of {piece.of} shots (group {gid}). A video "
            "model drifts most late in a long take and after a cut, so check every character against its model sheet "
            "as strictly as for the first shot, and report a changed face, costume or proportions even when the "
            "previous shot shows the same change.")
    if inputs is None:
        if piece.index == 1:
            return text
        return text + (" The group call sent the group prompt and images that belong to the group, not to this shot. "
                       "So the prompt below and any image labelled DESIGNED are this shot's own plan, not what the call was "
                       "given: do not report a departure from a start frame or wording the model never received.")
    return text + (f" The group call sent the group prompt and {_sent_text(inputs)}. So the prompt below and any image "
                   "labelled DESIGNED are this shot's own plan, not what the call was given: do not report a departure "
                   "from a start frame or wording the model never received, and judge the shot against the continuity "
                   "line and what the call did send.")


def _check_one(root, clip, sid, take, spec, reviewer, cfg, local_only) -> Path:
    shot = parse_shot(root, sid)
    prev_id = _previous_id(sid, spec, shot)
    qc = Path(root) / "qc" / KIND
    notes = []
    previous = previous_picture(root, prev_id, qc, notes) if prev_id else None
    prev_last = previous.image if previous else None

    row = next((t for t in takes(root, sid) if t.take == take), None)
    planned_s, trimmed = planned_length(root, shot, row)
    piece = row.group if row else None  # a piece of a grouped take is checked as a take of its shot, with a paragraph more
    inputs = group_inputs(root, piece) if piece else None
    hold_head, hold_tail = planned_holds(shot) if inputs is None else (inputs.head, inputs.tail)
    clay_mp4 = clay.clay_paths(root, sid).mp4 if shot.route == "blender" else None
    made_from = None  # a driver take is judged against the driver it was sent, not the one on disk now
    if shot.route == "driver":
        made_from = driver_behind(root, sid, take, clip)
        kept = driver_files.read(root, made_from) if made_from else None
        planned_s = (kept or {}).get("duration_s") or planned_s
    source = made_from.mp4 if made_from else clay_mp4
    if source and source.is_file():  # the clay (or driver) is measured like the take: where it is still, a hold is planned
        hold_head, hold_tail = clay_holds(source, planned_s)
    flags, metrics = local_checks(clip, planned_s, prev_last, cfg.aspect, trimmed=trimmed, hold_head=hold_head,
                                  hold_tail=hold_tail, audio_wanted=wants_audio(root, sid),
                                  head=row.head if row else None, trim=row.trim if row else None)
    extra = {"clip": clip.name, "previous": previous.name if previous else None,
             "previous_kind": previous.kind if previous else None, "local": metrics, "notes": notes}
    face_flags, face_notes, faces_found = face_hooks.clip_hook(root, sid, clip)  # [] for a film with no one to check
    flags += face_flags
    notes += face_notes
    if faces_found is not None:
        extra["faces"] = faces_found
    if piece:
        extra["group"] = {"group": piece.group, "run": piece.run, "piece": piece.index, "of": piece.of}
        notes.append(f"piece {piece.index} of {piece.of} of group {piece.group} {piece.run}")
    if prev_id and not previous:
        extra["notes"].append(f"previous-shot check skipped: {prev_id} has no readable take or end frame")
    elif previous and previous.kind != PREV_KEPT:
        extra["notes"].append(f"previous shot compared with its {previous.kind} ({previous.name}): provisional")
    if clay_mp4:
        if clay_mp4.is_file():
            drift = clay_drift(clip, clay_mp4, planned_s)
            flags += layout_timing_flags(drift)
            metrics["clay_edge_corr_mean"] = drift["mean_edge_corr"]
            metrics["clay_offset_s"] = drift["offset_s"]
            m = drift["mean_edge_corr"]
            extra["notes"].append(f"vs clay: edge match {'n/a' if m is None else f'{m:.2f}'}, "
                                  f"offset {drift['offset_s']:+.2f}s")
    if shot.route == "driver":  # the take against its driver render: camera and prop sizes
        from story_shorts import framing

        framing.check_take(root, made_from, clip, flags, metrics, extra["notes"])
    ends = qc / f"{sid}_{take}_ends.png"
    try:  # free; a still camera shows a changing set as a double image in the last tile
        write_ends_image(clip, ends)
        extra["ends"] = ends.relative_to(root).as_posix()
        extra["notes"].append(f"ends image: {extra['ends']} (first, middle and last frame, then a blend of the first "
                              "and last: on a still camera the set shows no double image outside the characters)")
    except Exception as e:  # a help for the reviewer; the checks go ahead without it
        extra["notes"].append(f"ends image not written: {_one_line(e)}")
    snap_images = _write_snap_crops(root, clip, sid, take, metrics, extra["notes"])
    _write_pop_crops(root, clip, sid, take, metrics, extra["notes"])
    reported = [r for r in _snap_candidates(metrics) if not _snap_flagged(r)]
    if reported:  # reported, not flagged: see MEASURES["snap"] and MEASURES["snap_aligned"]
        extra["notes"].append("possible set snap under a camera move, reported only (not flagged): "
                              + ", ".join(f"{r['t']}s ({r['kind']})" for r in reported)
                              + "; step through the frames around it if it matters")
    reported_pops = _reported_pops(metrics)
    if reported_pops:  # see MEASURES["pop_aligned"]
        extra["notes"].append("possible pop under a camera move, reported only (not flagged): "
                              + ", ".join(f"{r['t']}s" for r in reported_pops)
                              + "; step through the frames around it if it matters")
    shape_note = _shape_note(metrics)
    if shape_note:
        extra["notes"].append(shape_note)
    if metrics["first_frame_match_prev"] is not None:
        extra["notes"].append(f"first frame vs previous last frame: {metrics['first_frame_match_prev']}")
    edit, pairs = edit_compare.check(root, sid, take, clip, qc, extra)

    qc_note = None
    if not local_only:
        frames = stills(clip)
        images = [data for _, data in frames]
        layout = [f"CLIP frame at {t:.1f}s" for t, _ in frames]
        close, cut = dense_times([f.at for f in flags if f.category in ("jump", "dissolve", "pop", "snap", "tone") and f.at is not None],
                                 metrics["video_s"], exclude=[t for t, _ in frames], limit=MAX_CLOSE_UPS)
        for t, data in stills_at(clip, close):  # where a measurement fired: a few frames apart, to see what happens
            images.append(data)
            layout.append(f"CLIP close-up frame at {t:.2f}s (a few frames apart, around a flagged moment)")
        zooms, regions = 0, metrics.get("pop_regions", [])  # (a reported pop is for the reviewer's eyes, as a reported snap is)
        clip_fps = fps_of(clip) if regions else 0.0
        for region in regions:  # a pop's patch, before beside after
            try:
                data = pop_zoom(clip, region, clip_fps, region.get("matrix"))
            except Exception:  # a zoom is a help; the review goes ahead without it
                data = None
            if data:
                images.append(data)
                layout.append(f"CLIP zoom at {region['t']:.2f}s on a possible pop: left the frame before, "
                              "right the frame after")
                zooms += 1
        if zooms:
            extra["notes"].append(f"pop zoom images: {zooms}")
        snap_images = [(r, d) for r, d in snap_images if _snap_flagged(r)]  # (a reported one is for the reviewer's eyes)
        for region, data in snap_images:  # a snap's band, before beside after
            images.append(data)
            layout.append(f"CLIP zoom at {region['t']:.2f}s on a possible set snap: left the frame before, right the "
                          "frame after, cropped to the band")
        if snap_images:
            extra["notes"].append(f"set snap zoom images: {len(snap_images)}")
        if cut:
            extra["notes"].append(f"close-up stills: {cut} left out (at most {MAX_CLOSE_UPS} are sent)")
        if prev_last:
            images.append(jpeg(prev_last))
            layout.append(previous_label(previous))
        for t, data in pairs:
            images.append(data)
            layout.append(edit_compare.legend(edit, t))
        for r in intended_images(root, shot):
            images.append(jpeg(r, 512))
            layout.append(f"{intended_label(piece, r.relative_to(Path(root)).as_posix(), inputs)}: {r.name}")
        try:
            look = look_light.shot_look(root, spec, sid)
        except ProjectError as e:
            look = None
            extra["notes"].append(f"look and light context not read: {_one_line(e)}")
        sheets = shot_model_sheets(root, spec, sid, shot.prompt)
        extra["model_sheets"] = [Path(r).relative_to(root).as_posix() for r in sheets]  # what the review was shown
        for r in sheets:
            images.append(jpeg(r, 768))
            layout.append(f"CHARACTER MODEL SHEETS (each character's true design): {r.parent.name}/{r.name}")
        if look is not None:
            shown_look = []
            keys_image = look.colour_key if look.states and look.state_order else None  # as look_light_text explains it
            for path, size, text in (
                    (look.style_image, 512, "STYLE FRAME (the film's base look, no characters): style-frame.png"),
                    (look.mood_image, 512, f"MOOD KEY image ({look.mood}): {look.mood_image.name if look.mood_image else ''}"),
                    (keys_image, 768, "LOCATION COLOUR KEYS (the same view in each light state, left to right: "
                     f"{', '.join(look.state_order)}): {keys_image.parent.name if keys_image else ''}/"
                     f"{look_light.COLOUR_KEYS_IMAGE}")):
                if path is not None and Path(path).is_file():
                    images.append(jpeg(path, size))
                    layout.append(text)
                    shown_look.append(Path(path).relative_to(root).as_posix())
            extra["look"] = {"mood": look.mood, "planned": look.planned, "states": list(look.states),
                             "images": shown_look}
            extra["notes"].append(f"look and light: mood {look.mood or 'none'}; light state "
                                  f"{' then '.join(look.states) if look.states else 'none'}; images shown: {len(shown_look)}")
            extra["notes"].extend(look.notes)
            if look.mood and not look.mood_text:
                extra["notes"].append(f'mood "{look.mood}" is not in the colour script: only the STYLE and LIGHTING '
                                      "lines were compared")
        named = shot_props(root, shot)
        shown = {Path(r).resolve() for r in intended_images(root, shot)}
        heroes = [d for d in named if (d / HERO).is_file() and (d / HERO).resolve() not in shown]
        for d in heroes[:MAX_PROP_DESIGNS]:
            images.append(jpeg(d / HERO, 512))
            layout.append(f"PROP DESIGN: {d.name}/{HERO} (the true design of a prop this shot names)")
        if heroes:
            extra["notes"].append("prop design images added: " + ", ".join(d.name for d in heroes[:MAX_PROP_DESIGNS]))
        if len(heroes) > MAX_PROP_DESIGNS:
            extra["notes"].append(f"prop design images: {', '.join(d.name for d in heroes[MAX_PROP_DESIGNS:])} left out "
                                  f"(at most {MAX_PROP_DESIGNS} are sent)")
        prop_texts = [(d.name, t) for d in named for t in [prop_locked(root, d)] if t]
        res = row.res if row else clip.stem.split("_")[-1]
        plan = clip_review.plan_text(spec, sid, extra["notes"])
        prompt = build_prompt(shot, spec, prev_id, bool(prev_last), layout, resolution_text(res, metrics["size"]),
                              bool(sheets), previous.kind if previous else PREV_KEPT, previous.take if previous else "",
                              prop_texts, look, group_note_text(piece, piece.group, inputs) if piece else "",
                              edit_compare.prompt_text(edit) if pairs else "", tuple(r.parent.name for r in sheets),
                              plan)
        billed = review_ok = False
        with spend.reserve(root, cfg, cfg.prices["review_call"], f"{sid}_{take} review"):  # held to the spend line
            try:
                review = reviewer.review(images, prompt, SCHEMA)
                billed = True
                tokens = getattr(reviewer, "last_usage", None)
                if tokens is not None:
                    extra["review_tokens"] = tokens
                issues = review.get("issues", [])
                if not isinstance(issues, list):
                    raise ValueError("issues is not a list")
                issues = review["issues"] = clip_review.drop_wanted_looks(spec, sid, issues, extra["notes"])
                parsed = [clip_review.issue_flag(i) for i in issues]
                extra["lens_looks"] = clip_review.lens_looks(issues)
            except Exception as e:  # network, quota, or a reply that is not what was asked for
                billed = billed or (isinstance(e, ReviewFailed) and e.billed)
                reason = str(e)[:200] or type(e).__name__
                extra["review"] = {"verdict": "error", "summary": f"review failed: {reason}", "issues": [], "billed": billed}
                extra["notes"].append(f"review failed: {reason}")
            else:
                review["model"] = cfg.models["review"]
                review_ok = True
            if billed:  # money first: the spend line goes in before the take row is touched
                spend.record(root, "check-clip", f"{sid}_{take}", cfg.prices["review_call"], "review call")
        if review_ok:
            extra["review"] = review
            confirmation = confirm_high_issues(root, reviewer, cfg, clip, sid, take, parsed, metrics["video_s"],
                                                previous if prev_last else None, plan)
            if confirmation:
                extra["confirmation"] = confirmation
                if confirmation.get("tokens") is not None:
                    extra["confirm_tokens"] = confirmation["tokens"]
                extra["notes"].append(confirmation["note"])
            flags = clip_review.one_flag_per_look(flags, parsed)  # the face check and the review may see one look
            local_high = sum(1 for f in flags if f.severity == "high")
            flags += parsed
            high = sum(1 for f in flags if f.severity == "high")
            verdict, why = adjusted_verdict(review.get("verdict"), local_high, high - local_high)
            extra["adjusted_verdict"], extra["verdict_change_reason"] = verdict, why
            extra["summary"] = f"{verdict} {review.get('score', '?')}/10 - {review.get('summary', '')}"
            qc_note = f"{verdict} {review.get('score', '?')}/10, {len(flags)} issues ({high} high)"
    kept = ()  # the flags of a paid review kept by a free re-measure: they count towards the suggested fix
    if local_only:  # a free re-measure keeps the verdict a paid review gave this take (cut and export list it)
        try:
            old = json.loads((qc / f"{sid}_{take}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = None
        if isinstance(old, dict) and isinstance(old.get("review"), dict):
            for key in ("review", "adjusted_verdict", "verdict_change_reason", "confirmation", "summary", "lens_looks"):
                if key in old:
                    extra[key] = old[key]
            kept = kept_issue_flags(old)
            extra["notes"].append("the stored review verdict is kept; only the free measures were redone")
    md = write_report(root, KIND, f"{sid}_{take}", flags, extra, kept)
    prev_text = f"{extra['previous']}, {extra['previous_kind']}" if extra["previous"] else "none"
    print(f"{clip.name}  (previous: {prev_text})")
    if extra.get("summary"):
        print(f"  {extra['summary']}")
    for f in flags:
        print(f"  [{f.severity}] {f.category}: {f.text}")
    for n in extra["notes"]:
        print(f"  {n}")
    if qc_note:  # last: spend and the report are already on disk if this raises
        note_take(root, sid, take, qc_note)
    return md


def _check_all(root, items, local_only, reviewer, dry_run=False, runs=()) -> list:
    """Check the takes `items` ((clip, shot, take)), then the group runs `runs` ((group, run))."""
    from story_shorts import check_group

    cfg = load_config(root)
    if dry_run:
        print_dry_run("check-clip", [f"{sid}_{take}  ({Path(clip).name})" for clip, sid, take in items]
                      + [f"{gid}_{run}  (group take)" for gid, run in runs],
                      0 if local_only else len(items) + len(runs), cfg.prices["review_call"],
                      ["a take whose review reports a high issue on object permanence, set continuity or logic and "
                       "physics costs one more review call (the same price) to confirm it on close-up stills"],
                      root=root, cfg=cfg)
        return []
    media.require_ffmpeg()
    spec = _spec(root)
    if not local_only and reviewer is None:
        reviewer = GeminiReviewer(load_key(root), cfg.models["review"])  # a missing key stops before any work
    reports = [_check_one(root, clip, sid, take, spec, reviewer, cfg, local_only) for clip, sid, take in items]
    if reports:
        print_rankings(reports)
    for gid, run in runs:
        check_group.check_group(root, gid, run, local_only=local_only, reviewer=reviewer)
    return reports


def check_clip(root, sid, *, take=None, local_only=False, reviewer=None, dry_run=False) -> list:
    """Check the takes of shot `sid` (one take, or all); returns the .md report paths ([] for a dry run)."""
    root = Path(root)
    clips = sorted((root / folders.GENERATIONS).glob(f"{sid}_{take or 'T*'}_*.mp4"))
    if not clips:
        raise ProjectError(f"no clips to check for {sid}" + (f" {take}" if take else ""))
    return _check_all(root, [(c, sid, c.stem.split("_")[1]) for c in clips], local_only, reviewer, dry_run)


def _pending(root: Path, item: str, local_only: bool) -> bool:
    """No report yet, or (when a review is wanted) no review in it, or a review that failed before it was billed."""
    return needs_review(root / "qc" / KIND / f"{item}.json", local_only)


def check_all_pending(root, *, local_only=False, reviewer=None, dry_run=False) -> list:
    """Every take that has no report yet, shots in shots.json order."""
    from story_shorts import check_group

    root = Path(root)
    found = {}
    for p in (root / folders.GENERATIONS).glob("S*_T*_*.mp4"):
        parts = p.stem.split("_")
        if (len(parts) >= 3 and re.fullmatch(SHOT_ID, parts[0])
                and _pending(root, f"{parts[0]}_{parts[1]}", local_only)):
            found.setdefault(parts[0], []).append((p, parts[0], parts[1]))
    runs = check_group.pending_runs(root, local_only)
    if not found and not runs:
        raise ProjectError("no clips to check: every take already has a report")
    order = [s.get("id") for s in _spec(root)["shots"] if isinstance(s, dict)]
    ids = [i for i in order if i in found] + [i for i in found if i not in order]
    return _check_all(root, [it for i in ids for it in sorted(found[i])], local_only, reviewer, dry_run, runs)


def register(sub) -> None:
    p = sub.add_parser("check-clip", help="Continuity check of generated takes (a review call costs about US$0.01).")
    p.add_argument("shot", nargs="?", help="shot id, e.g. S03, or a group id, e.g. G01")
    p.add_argument("--take", help="one take, e.g. T02 (for a group, one run, e.g. R01)")
    p.add_argument("--all", action="store_true", help="every take that has no report yet")
    p.add_argument("--local-only", action="store_true", help="free measurements only, no review call")
    p.add_argument("--dry-run", action="store_true", help="list the takes it would check and the estimate; send nothing")


def run(args) -> int:
    root = find_root()
    if args.all:
        check_all_pending(root, local_only=args.local_only, dry_run=args.dry_run)
        return 0
    if not args.shot:
        raise ProjectError("give a shot id (check-clip S03) or --all")
    if re.fullmatch(GROUP_ID, args.shot):
        from story_shorts import check_group

        if args.take and not re.fullmatch(r"R\d+", args.take):
            raise ProjectError(f"{args.take!r} is not a run id for a group (expected something like R01)")
        check_group.check_group(root, args.shot, shotfile.canon_run(args.take) if args.take else args.take, local_only=args.local_only, dry_run=args.dry_run)
        return 0
    if not re.fullmatch(SHOT_ID, args.shot):
        raise ProjectError(f"{args.shot!r} is not a shot or group id (expected something like S01, S10a or G01)")
    if args.take and not re.fullmatch(r"T\d+", args.take):
        raise ProjectError(f"{args.take!r} is not a take id (expected something like T04)")
    check_clip(root, args.shot, take=args.take, local_only=args.local_only, dry_run=args.dry_run)
    return 0
