"""Build a rough cut from the kept takes, frame-accurately, and save its edit list.

Each shot is its kept take (05_prompts/<shot>.md), cut at its "trim N.NNs" and started at its
"head N.NNs", in the order of 05_prompts/shots.json. A trim keeps every frame shown before that
time (frames at k/24 s < trim), so the cut lands on whole frames, and the audio is cut to the
same length as the picture. A take at another frame rate, or a variable one, is read at 24 fps by time
(media.trim_filter), so a second of its notes or its "edit" is that second of the take.

The default (smooth) build also hides what Omni does at a cut:
  - Omni enlarges every frame it is given by 2.2-2.8%, so a chained shot opens a little closer
    than the shot before it ended. Where the next shot opens on the same picture enlarged, the
    outgoing shot eases to the same size and colour over its last RAMP_S.
  - Omni fades every clip's sound in over ~0.75 s. The outgoing shot's sound carries on under the
    next shot's fade-in for TAIL_S (an L-cut) and every joint gets an XF_S crossfade.
  - Peaks are held under -1 dBFS.
  - A dissolve ("edit": {"dissolve_s": N}) blends a shot's first N seconds with the last N of the one before it, so
    the cut gets N seconds shorter; their sound crossfades over the same time.
  - A shot can be reframed in the edit with "edit": {"reframe": {...}} in shots.json: "zoom"
    (1.08 = 8% closer), "anchor_y" (the point that stays put) and optionally "ease_in_s".
  - A light step at a cut is closed with "edit": {"tone": ...}: "match_prev" (the shot's start takes the previous
    shot's brightness and colour, easing to its own by its end), "match_next" (the mirror), "match_both" (a ramp from
    one to the other) or {"curve": [[in, out], ...]} in L*. See tone.py; the edit list records each step before and
    after. A tone on either side of a chained cut replaces the colour shift of its ease.

Edits that pick or reorder frames ("from", "drop", "reverse", "speed", "hold_s", "pingpong_s", see edit_ops) are
applied first, in both builds: the take with them is written to a temporary file (edit_take) and read like any take.
"sfx" sounds are laid at their second of the shot, after the narration's ducking unless "under_narration". The take
files are only read. The edit list records each operation ("ops"), and a dissolve makes a shot's start_frame fall
before the end of the one before it.

Colour is exact: every take is read with its own matrix and range (providers differ) and the cut is written bt709,
each shot encoded on its own, so changing one shot's edit leaves the other shots' pixels as they were.

The cut keeps the kept takes' frame size: the largest of them, never above the keeper resolution
(720p: 720x1280 for 9:16, 1280x720 for 16:9, by the film's aspect). Takes of different sizes are all scaled to that size, with a warning.

With narration (01_story/narration.json and 07_edit/vo/takes.json, recorded by `narrate`), each line's WAV is laid
over its shot at the shot's start in the built cut plus the line's offset_s, at NARRATION_DB; the shot's sound ducks
DUCK_DB under the line's speech with DUCK_RAMP_S ramps. --no-narration leaves it out. The lines are in the edit list.

The edit list is written next to the cut as <name>.edl.json; check-cuts reads it.
"""
import json
import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from story_shorts import edit_ops, edit_take, folders, interpolate, look_light, media, shotfile, tone
from story_shorts.check_cuts import camera_move
from story_shorts.edit_ops import EDIT_KEYS, check_edit, check_tone, tone_at_join, total_frames
from story_shorts.edit_take import quietest_stretch
from story_shorts.known_flaws import format_known_flaws, known_flaws, next_numbered, unreadable_notice
from story_shorts.look_light import WINDOW_FRAMES
from story_shorts.media import FPS, SR, audio_channels, clip_frames, clip_size, feed, film_frames, frame_size
from story_shorts.media import has_audio, require_ffmpeg, trim_filter
from story_shorts.media import capture as _capture, stderr_tail as _tail
from story_shorts.outcomes import open_flag_lines
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.shotfile import kept_take

RAMP_S = 1.5   # the outgoing shot eases to the next shot's size over this long
TAIL_S = 0.75  # its sound carries on this long under the next shot (Omni fades in over ~0.75 s)
XF_S = 0.010   # crossfade at every sound joint
# A take's sound that ends this long before the cut has gone quiet. Less is how a sound track ends beside its picture
# (it is coded in blocks of about 0.02 s, and may stop a few of them early)
SHORT_SOUND_S = 0.1
DUCK_DB = -8.0        # the shot sound drops this much under each narration line ...
DUCK_RAMP_S = 0.15    # ... with ramps this long
NARRATION_DB = -4.0   # narration level on the mix
READ_BYTES = 1 << 22  # the most one read of a pipe is offered: on Windows a read offered a whole take is many times slower


def _shots(root: Path) -> list:
    f = Path(root) / folders.PROMPTS / "shots.json"
    if not f.is_file():
        raise ProjectError(f"no {folders.PROMPTS}/shots.json to build the cut from")
    try:
        spec = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ProjectError(f"{folders.PROMPTS}/shots.json is not valid JSON: {e}") from None
    shots = spec.get("shots") if isinstance(spec, dict) else None
    if not isinstance(shots, list) or not all(isinstance(s, dict) and s.get("id") for s in shots):
        raise ProjectError(f'{folders.PROMPTS}/shots.json: expected an object with a "shots" list of {{"id": ...}}')
    for s in shots:
        edit = s.get("edit")
        unknown = [k for k in edit if k not in EDIT_KEYS] if isinstance(edit, dict) else []
        if unknown:
            raise ProjectError(f'{folders.PROMPTS}/shots.json: {s["id"]}: unknown "edit" key(s) '
                               f'{", ".join(map(repr, unknown))}; the known keys are {", ".join(EDIT_KEYS)}')
        if edit is not None and not (isinstance(edit, dict) and _valid_reframe(edit.get("reframe"))):
            raise ProjectError(f'{folders.PROMPTS}/shots.json: {s["id"]}: "edit" must be like {{"reframe": {{"zoom": 1.06, '
                               f'"anchor_y": 0.5, "ease_in_s": 1.5}}}}, with numbers ("zoom" is required)')
        if isinstance(edit, dict):
            where = f'{folders.PROMPTS}/shots.json: {s["id"]}'
            check_edit(edit, where)
            if edit.get("tone") is not None:  # null is unset
                check_tone(edit["tone"], where)
        _check_audio(s)
    return shots


def _check_audio(s) -> None:
    """A shot's "audio": {"mute": bool, "duck": 0-60 dB}; anything else is a ProjectError naming the shot."""
    a = s.get("audio")
    if a is None:
        return
    bad = ('"audio" must be like {"mute": true} or {"duck": 6} ("duck" is a number of dB from 0 to 60, '
           'lowering the shot sound by that much)')
    if not isinstance(a, dict):
        raise ProjectError(f'{folders.PROMPTS}/shots.json: {s["id"]}: {bad}')
    if "mute" in a and not isinstance(a["mute"], bool):
        raise ProjectError(f'{folders.PROMPTS}/shots.json: {s["id"]}: audio.mute must be true or false')
    d = a.get("duck")
    if "duck" in a and not (isinstance(d, (int, float)) and not isinstance(d, bool) and 0 <= d <= 60):
        raise ProjectError(f'{folders.PROMPTS}/shots.json: {s["id"]}: audio.duck must be a number from 0 to 60 (dB)')


def shot_gain(row) -> float:
    """The linear gain a shot's own sound gets from its "audio" option: 0 if muted, else -duck dB."""
    a = row.get("audio") or {}
    return 0.0 if a.get("mute") else 10 ** (-float(a.get("duck", 0)) / 20)


def _valid_reframe(spec) -> bool:
    """No reframe, or one with a positive number "zoom" and, if given, number "anchor_y" and "ease_in_s"."""
    def number(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    if spec is None:
        return True
    return (isinstance(spec, dict) and number(spec.get("zoom")) and spec["zoom"] > 0
            and all(number(spec[k]) for k in ("anchor_y", "ease_in_s") if k in spec))


def shot_range(arg, ids):
    """`S01-S04` (inclusive, by position in shots.json order) or a single id; None for all shots."""
    if not arg:
        return None
    a, _, b = arg.partition("-")
    for x in (a, b or a):
        if x not in ids:
            raise ProjectError(f"{x} is not in {folders.PROMPTS}/shots.json")
    i, j = ids.index(a), ids.index(b or a)
    if j < i:
        raise ProjectError(f"--only {arg}: {b} comes before {a} in shots.json")
    return ids[i:j + 1]


def _take_of(root: Path, shot: str, take: "str | None", user: str) -> tuple:
    """(clip, Take) of shot `shot` for the "from" or "sfx" of shot `user`: the take named, else the kept one."""
    clip, found = shotfile.named_take(root, shot, take)
    if clip is None:
        what = f"{shot}, which has no kept take" if take is None else f"{shot} {take}, which is not a take on disk"
        raise ProjectError(f"{user}: its edit uses {what}")
    return clip, found


def _within(user: str, what: str, end_s: float, total: int, name: str) -> None:
    """Refuse a time of a take that lies past its end."""
    if edit_ops.frame_range(0, end_s)[1] > total:
        raise ProjectError(f"{user}: {what} goes to {end_s:g}s, past the end of {name} ({total / FPS:.2f}s)")


def _retimed(root: Path, sid: str, edit: dict, clip: Path, total: int, first: int, end: int, source) -> dict:
    """What the edit list row gains for a shot whose edit picks or reorders the frames first..end-1 of `clip`."""
    for start_s, end_s in edit.get("drop") or []:
        _within(sid, '"drop"', end_s, total, clip.name)
        a, b = edit_ops.frame_range(start_s, end_s)
        if b <= first or a >= end:
            print(f"warn  {sid}: drop {start_s:g}-{end_s:g}s is outside the part of the take the shot shows")
    plan = edit_ops.plan(first, end, edit)
    if not plan.frames:
        raise ProjectError(f'{sid}: "drop" leaves no frames')
    if plan.slow:
        ok, why = interpolate.available(root)
        if not ok:
            raise ProjectError(f'{sid}: "speed" {edit["speed"]:g} slows the take down, which {why}; leave it out, or '
                               'use "hold_s" or "pingpong_s" to make the shot longer')
    return {"range": [first, end], "frames": plan.length + len(plan.tail),
            "ops": edit_ops.records(edit, plan, first, end, source)}


def _sounds(root: Path, sid: str, entries: list) -> list:
    """The edit-list records of a shot's "sfx": each with the take or the sound file it comes from, checked."""
    from story_shorts.sfx import entry_sound

    out = []
    for x in entries:
        laid = {"at_s": x["at_s"], "gain_db": x.get("gain_db") or 0,
                "under_narration": x.get("under_narration", False)}
        if x.get("file") is not None:
            out.append({"op": "sfx", **entry_sound(root, sid, x), **laid})
            continue
        clip, take = _take_of(root, x["shot"], x.get("take"), sid)
        _within(sid, '"sfx"', x["out_s"], film_frames(clip), clip.name)
        if not has_audio(clip):
            raise ProjectError(f'{sid}: "sfx" uses {clip.name}, which has no sound')
        out.append({"op": "sfx", "shot": x["shot"], "take": take.take, "clip": clip.relative_to(root).as_posix(),
                    "in_s": x["in_s"], "out_s": x["out_s"], **laid})
    return out


def _dissolve(row: dict, rows: list, seconds: float) -> None:
    """Start `row` over the end of the last row of `rows` by its "dissolve_s", recording it; the two dissolves of one
    shot must leave it at least a frame of its own."""
    frames = int(seconds * FPS + 0.5)
    if not rows:
        print(f"warn  {row['id']}: dissolve_s has no shot before it in this cut, so it is left out")
        return
    before = rows[-1]
    if not frames:
        return
    if frames >= row["frames"] or frames + before.get("dissolve_frames", 0) >= before["frames"]:
        raise ProjectError(f"{row['id']}: dissolve_s {seconds:g} is longer than a side allows: {before['id']} shows "
                           f"{before['frames'] / FPS:.2f}s and {row['id']} {row['frames'] / FPS:.2f}s, and the "
                           "dissolves into and out of a shot together must be shorter than it")
    row["start_frame"] -= frames
    row["start"] = round(row["start_frame"] / FPS, 4)
    row["dissolve_frames"] = frames
    row.setdefault("ops", []).append({"op": "dissolve", "with": before["id"], "frames": frames})


def edit_list(root, only=None) -> list:
    root = Path(root)
    rows, start = [], 0
    for s in _shots(root):
        if only and s["id"] not in only:
            continue
        edit = s.get("edit") or {}
        source = edit.get("from")
        if source:  # an edit-only shot: a range of another shot's take
            clip, take = _take_of(root, source["shot"], source.get("take"), s["id"])
        else:
            clip, take = kept_take(root, s["id"])
            if clip is None:
                raise ProjectError(f"{s['id']}: no kept take")
        total = film_frames(clip)
        if source:
            trim, head = None, 0.0
            _within(s["id"], '"from"', source["end_s"], total, clip.name)
            first, end = edit_ops.frame_range(source["start_s"], source["end_s"])
            source = {"shot": source["shot"], "take": take.take,
                      "start_s": source["start_s"], "end_s": source["end_s"]}
        else:
            trim, head = take.trim, take.head or 0.0  # this take's own head, not another kept row's
            first, end = edit_ops.take_range(total, trim, head)
        frames = end - first
        if frames <= 0:
            what = f'"from" {source["start_s"]:g}-{source["end_s"]:g}s' if source else f"trim {trim}s / head {head}s"
            raise ProjectError(f"{s['id']}: {what} leave{'s' if source else ''} no frames")
        for k in s.get("audio") or {}:
            if k not in ("mute", "duck"):
                print(f"warn  {s['id']}: audio.{k} is not supported")
        row = {"id": s["id"], "scene": s.get("scene"), "clip": clip.relative_to(root).as_posix(), "trim": trim,
               "size": list(clip_size(clip)), **({"head": head, "first_frame": first} if head else {}),
               "frames": frames, "start_frame": start, "start": round(start / FPS, 4), "dur": round(frames / FPS, 4),
               "sound": s.get("sound", ""), **({"edit": s["edit"]} if s.get("edit") else {}),
               **({"audio": s["audio"]} if s.get("audio") else {})}
        if edit_ops.retimes(edit):
            row.update(_retimed(root, s["id"], edit, clip, total, first, end, source))
            row["dur"] = round(row["frames"] / FPS, 4)
        if edit.get("dissolve_s"):
            _dissolve(row, rows, edit["dissolve_s"])
        if edit.get("sfx"):
            row.setdefault("ops", []).extend(_sounds(root, s["id"], edit["sfx"]))
        rows.append(row)
        start = row["start_frame"] + row["frames"]
    if not rows:
        raise ProjectError("no shots to cut")
    return rows


def cut_size(rows, aspect="9:16") -> tuple:
    """The cut's frame size: the largest kept take's, scaled down to fit 720p in the film's aspect if it is bigger (never up).
    Prints a warning when the kept takes differ in size."""
    by_size = {}
    for r in rows:
        by_size.setdefault(tuple(r["size"]), []).append(r["id"])
    w, h = max(by_size, key=lambda s: s[0] * s[1])
    max_w, max_h = frame_size(aspect, "720p")  # never bigger than the keeper resolution
    k = min(1.0, max_w / w, max_h / h)
    w, h = max(2, round(w * k / 2) * 2), max(2, round(h * k / 2) * 2)  # even sizes, for yuv420p
    if len(by_size) > 1:
        sizes = ", ".join(f"{a}x{b} ({', '.join(ids)})" for (a, b), ids in by_size.items())
        print(f"warn  the kept takes are not all one size: {sizes}; the cut is {w}x{h}, "
              "so the smaller takes are scaled up")
    return w, h


def _read_into(cmd, out) -> int:
    """Run an ffmpeg command, reading its stdout straight into the array `out` (no second copy of the
    frames is ever held); returns the number of bytes read. A failure is a ProjectError with the stderr tail."""
    buf = memoryview(out).cast("B")
    with tempfile.TemporaryFile() as err:
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err)
        except OSError as e:
            raise ProjectError(f"could not start ffmpeg: {e}") from None
        got = 0
        with p.stdout:
            while got < len(buf):
                k = p.stdout.readinto(buf[got:got + READ_BYTES])
                if not k:
                    break
                got += k
            while p.stdout.read(1 << 16):  # anything past the frames asked for is dropped
                pass
        if p.wait() != 0:
            err.seek(0)
            raise ProjectError(f"ffmpeg failed: {_tail(err.read())}")
    return got


def read_frames(clip, n, first=0, size=frame_size("9:16", "360p")):
    """Frames first..first+n-1 of `clip` at `size` (w, h), as one writable (frames, h, w, 3) BGR array."""
    import numpy as np
    w, h = size
    out = np.empty((n, h, w, 3), np.uint8)
    got = _read_into(media.decode_args(clip, (w, h), filters=trim_filter(first, first + n)), out)
    return out[:got // (w * h * 3)]


def _sources(root, rows, tmp: Path) -> list:
    """(file, first frame) to read each row's picture and sound from: its take, or, for a row whose edit picks or
    reorders frames, the take with those edits, written in `tmp`."""
    out = []
    for i, r in enumerate(rows):
        if "range" not in r:
            out.append((root / r["clip"], r.get("first_frame", 0)))
        else:
            sound = read_audio(root / r["clip"])
            out.append((edit_take.write(root, r, sound, tmp / f"edited_{i:04d}.mov"), 0))
    return out


def shot_frames(source, row, size, count=None):
    """The frames of the edit-list row `row` at `size` from its `source` (_sources), so after the edits that pick and
    reorder them and before "tone" and "reframe"; only the first `count` when given."""
    n = row["frames"] if count is None else min(count, row["frames"])
    clip, first = source
    return read_frames(clip, n, first, size)


def output_tags(clips) -> dict:
    """The colour tags a cut of `clips` is written with: bt709 matrix and tv range, and the takes' own primaries and
    transfer when they all have the same."""
    found = [media.colour_tags(c) for c in clips]
    tags = dict(media.BT709)
    for key in ("primaries", "transfer"):
        if len({t[key] for t in found}) == 1:
            tags[key] = found[0][key]
    return tags


def _ends(frames) -> tuple:
    """The frame_stats of a shot's first second and of its last."""
    return look_light.frame_stats(frames[:WINDOW_FRAMES]), look_light.frame_stats(frames[-WINDOW_FRAMES:])


def _tone_shot(sources, frames, rows, i, ends, size) -> None:
    """Shot i's "tone" on its `frames`, in place. The previous shot is matched as the cut shows it (`ends` holds the
    _ends of the shots written so far); the next one is read ahead: its first second, with its own curve if any."""
    value, sid = rows[i]["edit"]["tone"], rows[i]["id"]
    before = after = None
    if value in ("match_prev", "match_both"):
        if i:
            before = ends[i - 1][1]
        else:
            print(f"warn  {sid}: tone {value} has no shot before it in this cut, so its start is left as it is")
    if value in ("match_next", "match_both"):
        if i + 1 < len(rows):
            head = shot_frames(sources[i + 1], rows[i + 1], size, WINDOW_FRAMES)
            curve = (rows[i + 1].get("edit") or {}).get("tone")
            if isinstance(curve, dict):
                tone.apply(head, curve)
            after = look_light.frame_stats(head)
        else:
            print(f"warn  {sid}: tone {value} has no shot after it in this cut, so its end is left as it is")
    tone.apply(frames, value, before, after)


def _tone_record(rows, i, raw, ends) -> dict:
    """What the edit list says of shot i's "tone": the mode, and the light step (mean L* of the second after minus the
    second before) at each of its cuts, as the takes are and as the cut shows it."""
    value = rows[i]["edit"]["tone"]
    record = {"mode": value if isinstance(value, str) else "curve"}
    for key, other, a, b in (("step_in", i - 1, i - 1, i), ("step_out", i + 1, i, i + 1)):
        if 0 <= other < len(rows):
            record[key] = {"with": rows[other]["id"], "before": look_light.step(raw[a][1], raw[b][0])["dL"],
                           "after": look_light.step(ends[a][1], ends[b][0])["dL"]}
    return record


def _encode_shot(frames, out: Path, size, tags: dict) -> None:
    """One shot's frames as their own H.264 file, so that no shot's encode depends on another's. No B-frames: their
    reorder delay differs for a shot of a frame or two, and the joined file's timestamps would break there."""
    feed([*media.encode_args(size, FPS, tags), "-bf", "0", str(out)], [frames], "encoding the picture")


def _match_size(im, aspect="9:16"):
    """The frame at the size chained_match measures at (360p in the film's aspect)."""
    import cv2
    w, h = frame_size(aspect, "360p")
    if im.shape[:2] == (h, w):
        return im
    return cv2.resize(im, (w, h), interpolation=cv2.INTER_AREA)


def read_audio(clip, own_level: bool = False):
    """`clip`'s sound as (n, 2) floats at SR. ffmpeg's -ac 2 lays a mono sound 3 dB lower in each channel; with
    `own_level` it goes into both as it is."""
    import numpy as np
    if not has_audio(clip):
        return np.zeros((0, 2), np.float32)
    mix = ["-af", "pan=stereo|c0=c0|c1=c0"] if own_level and audio_channels(clip) == 1 else ["-ac", "2"]
    raw = _capture(["ffmpeg", "-v", "error", "-i", str(clip), *mix, "-ar", str(SR), "-f", "f32le", "-"])
    return np.frombuffer(raw, np.float32).reshape(-1, 2).copy()


def chained_match(a_last, b_first, aspect="9:16"):
    """The size and colour change from the last frame of one shot to the first of the next, if the
    next shot opens on the same picture enlarged (a chained cut); None for any other cut.

    It measures on copies at 360p (in the film's aspect), where its pixel thresholds were tuned, whatever the
    frames' size. The scale and the colour shift it returns have no pixel unit, so they apply as they
    are at the cut's own size."""
    import cv2
    import numpy as np
    mw, mh = frame_size(aspect, "360p")
    a_last, b_first = _match_size(a_last, aspect), _match_size(b_first, aspect)
    mv = camera_move(a_last, b_first)
    if not mv or mv["inliers"] < 200 or not 0.008 <= mv["scale"] - 1 <= 0.06 or abs(mv["rot_deg"]) > 0.5 \
            or abs(mv["dx_px"]) > 4 or abs(mv["dy_px"]) > 4:
        return None
    m = cv2.getRotationMatrix2D((mw / 2, mh / 2), 0, mv["scale"])
    warped = cv2.warpAffine(a_last, m, (mw, mh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)

    def blur(im):
        return cv2.GaussianBlur(im, (5, 5), 0)

    if cv2.absdiff(blur(warped), blur(b_first))[20:-20, 12:-12].mean() > 12:
        return None  # the picture itself changed: a real cut, leave it

    def lab(im):  # float CIELAB (L* 0-100), so the shift is not lost to 8-bit rounding
        return cv2.cvtColor(im.astype(np.float32) / 255, cv2.COLOR_BGR2LAB).reshape(-1, 3).mean(axis=0)

    return {"scale": mv["scale"], "lab_shift": (lab(b_first) - lab(warped)).tolist()}


def ease_tail(frames, match):
    """Ease the last RAMP_S of a shot to the next shot's size and colour (smoothstep), in place: only
    the tail frames are touched, at the frames' own size. Returns `frames`."""
    import cv2
    import numpy as np
    n, h, w = frames.shape[:3]
    ramp = min(round(RAMP_S * FPS), int(n * 0.6))
    shift = np.float32(match["lab_shift"])
    for k in range(n - ramp, n):
        u = (k - (n - ramp) + 1) / ramp
        e = u * u * (3 - 2 * u)
        m = cv2.getRotationMatrix2D((w / 2, h / 2), 0, 1 + (match["scale"] - 1) * e)
        f = cv2.warpAffine(frames[k], m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        lab = cv2.cvtColor(f.astype(np.float32) / 255, cv2.COLOR_BGR2LAB) + shift * e
        bgr = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
        frames[k] = np.clip(np.rint(bgr * 255), 0, 255).astype(np.uint8)
    return frames


def rms_db(x):
    import numpy as np
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-9))


def reframe(frames, spec):
    """Zoom a shot in the edit about a fixed point, held throughout or eased in over its last seconds.
    In place, at the frames' own size; returns `frames`."""
    import cv2
    import numpy as np
    n, h, w = frames.shape[:3]
    z, ay, ax = spec["zoom"], spec.get("anchor_y", 0.5) * h, w / 2
    first = n - min(round(spec["ease_in_s"] * FPS), n) if spec.get("ease_in_s") else 0
    for k in range(first, n):
        u = (k - first + 1) / (n - first) if spec.get("ease_in_s") else 1.0
        s = 1 + (z - 1) * u * u * (3 - 2 * u)
        m = np.float32([[s, 0, ax * (1 - s)], [0, s, ay * (1 - s)]])
        frames[k] = cv2.warpAffine(frames[k], m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
    return frames


def tail_sound(a, length):
    """What a shot's sound does after its cut: its own audio past the trim, if there is enough
    and nothing in it is louder than the half second before the cut; else the quietest stretch
    of its last 1.5 s, so no tap, crack or growl is repeated; silence where the take's sound ended more than
    SHORT_SOUND_S before the cut, so no earlier stretch of it sounds over the join."""
    import numpy as np

    x = round(TAIL_S * SR)
    silence = np.zeros((x, 2), np.float32), "silence: the take's sound ends before the cut"
    if length - len(a) > round(SHORT_SOUND_S * SR):
        return silence
    if len(a) >= length + x:
        before = rms_db(a[max(0, length - SR // 2):length])
        handle = a[length:length + x]
        loudest = max(rms_db(handle[k:k + SR // 8]) for k in range(0, x - SR // 16, SR // 8))
        if loudest <= before + 4:
            return handle.copy(), "its own sound past the trim"
    best = quietest_stretch(a, length, x)
    tail = a[best:best + x].copy()
    if len(tail) < round(XF_S * SR):  # too little to crossfade
        return silence
    return tail, f"the quietest stretch of its tail, from {best / SR:.2f}s"


def fade(n, rising):
    import numpy as np
    t = np.linspace(0, 1, n, dtype=np.float32)
    g = np.sin(t * np.pi / 2) ** 2
    return (g if rising else g[::-1])[:, None]


def _run(cmd):
    _capture(cmd)


def narration_lines(root, rows) -> list:
    """The narration lines whose shot is in the cut, each placed at that shot's start plus its offset (offset_s, or
    where its anchor puts it: narration_place): dicts with id, at_s, dur_s (the file's real length), the speech span
    and the wav. [] when there is no narration or no recorded takes.json. A line placed at or past the cut's end is
    left out, one placed before its start begins at it, each with a warning."""
    from story_shorts import narration_place
    from story_shorts.narrate import NARRATION_FILE, VO_DIR, _load_narration

    root = Path(root)
    if not (root / NARRATION_FILE).is_file() or not (root / VO_DIR / "takes.json").is_file():
        return []
    data = _load_narration(root)
    takes = narration_place.takes_of(root)
    by_shot = {r["id"]: r for r in rows}
    length = total_frames(rows) / FPS
    all_ids = {s["id"] for s in _shots(root)}
    placed = []
    for x in data["lines"]:
        shot = x.get("shot")
        if shot not in by_shot:
            if shot not in all_ids:
                raise ProjectError(f"narration {x['id']}: its shot {shot} is not in {folders.PROMPTS}/shots.json")
            continue  # a shot left out by --only
        wav = root / VO_DIR / f"{x['id']}.wav"
        if not wav.is_file():
            raise ProjectError(f"narration {x['id']}: {VO_DIR}/{x['id']}.wav does not exist; run `story-shorts narrate`")
        if narration_place.reworded(x, takes):
            print(f"warn  narration {x['id']}: its words changed since it was recorded; the cut plays the old "
                  "recording (run `story-shorts narrate --dry-run`)")
        mono = read_audio(wav)[:, 0]
        loud = (abs(mono) > 0.004).nonzero()[0]
        lead, speech = (loud[0] / SR, (loud[-1] - loud[0]) / SR) if len(loud) else (0.0, len(mono) / SR)
        row = by_shot[shot]
        at = row["start_frame"] / FPS + narration_place.offset_s(root, x, wav=wav, row=row)
        if at < 0:
            print(f"warn  narration {x['id']}: would start {-at:.2f}s before the cut; it starts with the cut")
            at = 0.0
        if at >= length:
            print(f"warn  narration {x['id']}: starts at {at:.2f}s, at or past the end of the cut ({length:.2f}s); "
                  "left out")
            continue
        placed.append({"id": x["id"], "at_s": round(at, 3), "dur_s": round(len(mono) / SR, 3), "wav": wav,
                       "speech": (at + lead, at + lead + speech)})
    by_voice = sorted(placed, key=lambda p: p["speech"][0])
    for i, a in enumerate(by_voice):
        for b in by_voice[i + 1:]:
            both = min(a["speech"][1], b["speech"][1]) - b["speech"][0]
            if both >= 0.05:
                print(f"warn  narration {a['id']} and {b['id']} speak at once for {both:.2f}s: move one (its "
                      "offset_s) or make room for it, then cut again")
    return placed


def _put(env, start: int, values) -> None:
    """`values` written into `env` from sample `start`; the part outside [0, len(env)) is dropped."""
    lo, hi = max(0, start), min(len(env), start + len(values))
    if lo < hi:
        env[lo:hi] = values[lo - start:hi - start]


def duck_envelope(n: int, spans):
    """A gain per sample for n samples: 1, dropping by DUCK_DB over each (start_s, end_s) span with DUCK_RAMP_S
    ramps either side. Every part is clamped to the n samples."""
    import numpy as np
    g, ramp = 10 ** (DUCK_DB / 20), round(DUCK_RAMP_S * SR)
    down, up = np.linspace(1, g, ramp, dtype=np.float32), np.linspace(g, 1, ramp, dtype=np.float32)
    duck = np.ones(n, np.float32)
    for s0, s1 in spans:
        a, b = round(s0 * SR), round(s1 * SR)
        env = np.ones(n, np.float32)
        _put(env, a, np.full(max(0, b - a), g, np.float32))
        _put(env, a - ramp, down)
        _put(env, b, up)
        duck = np.minimum(duck, env)
    return duck


def lay_narration(mix, placed):
    """`mix` (stereo float, in place or not) with the shot sound ducked under each line's speech and the lines
    added at NARRATION_DB. Returns the new mix."""
    import numpy as np
    n = len(mix)
    voice = np.zeros((n, 2), np.float32)
    for p in placed:
        i0 = round(p["at_s"] * SR)
        x = read_audio(p["wav"])[:max(0, n - i0)] * 10 ** (NARRATION_DB / 20)
        if i0 >= 0:
            voice[i0:i0 + len(x)] += x
    return mix * duck_envelope(n, [p["speech"] for p in placed])[:, None] + voice


def _has_sfx(rows) -> bool:
    return any(op["op"] == "sfx" for r in rows for op in r.get("ops", []))


OWN_SOUND = 10 ** (-40 / 20)  # a 0.1 s window of sound counts as heard from this level (rms; provisional)


def heard_s(sound) -> float:
    """Seconds of `sound` in 0.1 s windows at or above OWN_SOUND. The cut writes it into its edit list for the takes'
    sound before any "sfx" is laid on it: after that the two cannot be told apart, and export needs the takes' own."""
    import numpy as np
    window = SR // 10
    return sum(float(np.sqrt(np.square(sound[a:a + window]).mean())) >= OWN_SOUND
               for a in range(0, len(sound), window)) / 10


SILENT = 0.001  # -60 dBFS: what a sound loses at an edge of the cut goes unsaid below this


def add_sfx(mix, root, rows, under: bool):
    """`mix` with the shots' "sfx" sounds added: those meant to duck under the narration (`under`), or the rest."""
    import numpy as np

    for r in rows:
        for x in r.get("ops", []):
            if x["op"] != "sfx" or x["under_narration"] != under:
                continue
            sound = read_audio(Path(root) / (x.get("file") or x["clip"]), own_level=bool(x.get("file")))
            a = sound[round(x["in_s"] * SR):round(x["out_s"] * SR)]
            a = a * np.float32(10 ** (x["gain_db"] / 20))
            at = r["start_frame"] * SR // FPS + round(x["at_s"] * SR)
            lo, hi = max(0, at), min(len(mix), at + len(a))
            if lo >= hi:
                print(f"warn  {r['id']}: the sfx at {x['at_s']:g}s falls outside the cut; left out")
                continue
            kept = a[lo - at:hi - at]
            lost = np.concatenate([a[:lo - at], a[hi - at:]])
            if lost.size and np.abs(lost).max() > SILENT:
                how = ("starts before the cut and runs past its end" if at < lo and at + len(a) > hi else
                       "starts before the cut" if at < lo else "runs past the cut's end")
                print(f"warn  {r['id']}: the sfx at {x['at_s']:g}s {how}: {len(lost) / SR:.2f} s of it is left out")
            rise, drop = min(len(kept), SR // 125), min(len(kept), SR // 25)  # 8 ms in, 40 ms out: no click
            kept[:rise] *= np.linspace(0, 1, rise, dtype=np.float32)[:, None]
            kept[len(kept) - drop:] *= np.linspace(1, 0, drop, dtype=np.float32)[:, None]
            mix[lo:hi] += kept
    return mix


def _overlaps(rows, i) -> tuple:
    """(frames row i dissolves in over, frames the next row dissolves in over)."""
    return rows[i].get("dissolve_frames", 0), rows[i + 1].get("dissolve_frames", 0) if i + 1 < len(rows) else 0


def _blend(tail, frames) -> None:
    """Dissolve from `tail` (the last frames of the shot before) into the first frames of `frames`, in place."""
    import numpy as np

    n = len(tail)
    for k in range(n):
        u = np.float32((k + 1) / (n + 1))
        frames[k] = np.rint(tail[k] * (1 - u) + frames[k] * u).astype(np.uint8)


def build_smooth(root, rows, out, size, aspect="9:16", lines=()):
    import numpy as np
    root = Path(root)
    frames_total = total_frames(rows)
    tags = output_tags([root / r["clip"] for r in rows])
    tmp = Path(tempfile.mkdtemp(prefix="cut_", dir=out.parent))
    try:
        sources = _sources(root, rows, tmp)
        # each shot's first frame, read at the cut's size and kept at the size chained_match measures at
        firsts = [_match_size(shot_frames(s, r, size, 1)[0], aspect) for s, r in zip(sources, rows)]
        raw_sound, pieces = tmp / "sound.f32", tmp / "shots.txt"
        files, held = [], None  # the encoded pieces in order; the frames a dissolve takes from the shot before
        raw, ends = [], []  # the _ends of each shot, as its take is and as the cut shows it
        mix = np.zeros((frames_total * SR // FPS + round(TAIL_S * SR), 2), np.float32)
        xf = round(XF_S * SR)
        for i, r in enumerate(rows):
            clip, first = sources[i]
            frames = shot_frames(sources[i], r, size)
            raw.append(_ends(frames))
            own_last = frames[-1].copy()  # as the take has it: what tells a chained cut, whatever "tone" does to it
            if (r.get("edit") or {}).get("tone"):
                _tone_shot(sources, frames, rows, i, ends, size)  # in place, before the ease and the reframe
            nxt = rows[i + 1] if i + 1 < len(rows) else None
            into, out_of = _overlaps(rows, i)
            if nxt and nxt["scene"] == r["scene"] and not out_of:  # a dissolve has no cut to hide
                match = chained_match(own_last, firsts[i + 1], aspect)
                if match:
                    if tone_at_join(r, nxt):
                        match["lab_shift"] = [0.0, 0.0, 0.0]  # the tone carries the light across this cut
                    ease_tail(frames, match)  # in place
                    r["eased_into_next"] = {"zoom_pct": round((match["scale"] - 1) * 100, 2),
                                            "lab_shift": [round(v, 2) for v in match["lab_shift"]]}
            if (r.get("edit") or {}).get("reframe"):
                reframe(frames, r["edit"]["reframe"])  # in place, after the ease: both sides of a chained cut share it
            ends.append(_ends(frames))
            if into:
                _blend(held, frames)
            held = frames[len(frames) - out_of:].copy() if out_of else None  # the next shot blends them into itself
            files.append(f"shot_{i:04d}.mp4")
            _encode_shot(frames[:len(frames) - out_of], tmp / files[-1], size, tags)
            del frames  # one shot's frames in memory at a time: free them before the next shot is read

            a = read_audio(clip)[first * SR // FPS:] * np.float32(shot_gain(r))
            length = r["frames"] * SR // FPS
            seg = np.zeros((length, 2), np.float32)
            seg[:min(length, len(a))] = a[:length]
            rise = into * SR // FPS or xf
            seg[:rise] *= fade(rise, True)
            s0 = r["start_frame"] * SR // FPS
            if out_of:  # the sound crossfades as long as the picture dissolves
                seg[-out_of * SR // FPS:] *= fade(out_of * SR // FPS, False)
                r["sound_tail"] = "crossfaded through the dissolve"
            elif nxt and len(a):
                tail, how = tail_sound(a, length)
                r["sound_tail"] = how
                if how.startswith("its own"):
                    tail *= fade(len(tail), False)          # carries straight on from the cut
                    mix[s0 + length:s0 + length + len(tail)] += tail
                else:
                    seg[-xf:] *= fade(xf, False)            # a different stretch: crossfade into it
                    tail[:xf] *= fade(xf, True)
                    tail *= fade(len(tail), False)
                    mix[s0 + length - xf:s0 + length - xf + len(tail)] += tail
            else:
                seg[-xf:] *= fade(xf, False)
            mix[s0:s0 + length] += seg

        for i, r in enumerate(rows):
            if (r.get("edit") or {}).get("tone"):
                r["tone"] = _tone_record(rows, i, raw, ends)
        mix = mix[:frames_total * SR // FPS]
        own = heard_s(mix)  # the takes' own sound, before anything is laid on it
        mix = add_sfx(mix, root, rows, under=True)
        if lines:
            mix = lay_narration(mix, lines)
        mix = add_sfx(mix, root, rows, under=False)
        peak = float(np.abs(mix).max())
        gain = min(1.0, 10 ** (-1 / 20) / peak) if peak else 1.0
        mix *= gain
        raw_sound.write_bytes(mix.astype(np.float32).tobytes())
        pieces.write_text("".join(f"file '{name}'\n" for name in files), encoding="utf-8")
        _run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(pieces), "-f", "f32le",
              "-ar", str(SR), "-ac", "2", "-i", str(raw_sound), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
              "-shortest", str(out)])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"peak_dbfs_before": round(20 * math.log10(peak + 1e-9), 1), "gain_db": round(20 * math.log10(gain), 1),
            "own_sound_s": own}


def _dissolves(rows) -> list:
    """The filter graph that joins the rows' pictures [v0], [v1]... into [v] where some of them dissolve."""
    f, parts = [], []
    for i, r in enumerate(rows):
        into, out_of = _overlaps(rows, i)
        n = r["frames"]
        cut = [(name, a, b) for name, a, b in (("head", 0, into), ("body", into, n - out_of),
                                               ("tail", n - out_of, n)) if b > a]
        f.append(f"[v{i}]split={len(cut)}" + "".join(f"[{name}{i}in]" for name, _, _ in cut))
        f += [f"[{name}{i}in]trim=start_frame={a}:end_frame={b},setpts=PTS-STARTPTS[{name}{i}]" for name, a, b in cut]
        if into:
            # T, not N: which frame N counts from differs between ffmpeg's filters
            f.append(f"[tail{i - 1}][head{i}]blend=all_expr='A+(B-A)*(T*{FPS}+1)/{into + 1}+0.5'[mix{i}]")
            parts.append(f"[mix{i}]")
        parts.append(f"[body{i}]")
    # numbered again: concat gives a piece of one frame no length, so the next one would take its time and lose a frame
    f.append("".join(parts) + f"concat=n={len(parts)}:v=1:a=0,setpts=N/({FPS}*TB)[v]")
    return f


def _plain_sound(root, rows, sources):
    """The plain build's shot sound where shots overlap: each at its start, crossfaded through the dissolves."""
    import numpy as np

    mix = np.zeros((total_frames(rows) * SR // FPS, 2), np.float32)
    for i, (r, (clip, first)) in enumerate(zip(rows, sources)):
        into, out_of = (n * SR // FPS for n in _overlaps(rows, i))
        seg = np.zeros((r["frames"] * SR // FPS, 2), np.float32)
        a = read_audio(clip)[first * SR // FPS:][:len(seg)] * np.float32(shot_gain(r))
        seg[:len(a)] = a
        if into:
            seg[:into] *= fade(into, True)
        if out_of:
            seg[-out_of:] *= fade(out_of, False)
        s0 = r["start_frame"] * SR // FPS
        mix[s0:s0 + len(seg)] += seg
    return mix


def build_plain(root, rows, out, size, lines=()):
    root = Path(root)
    if any((r.get("edit") or {}).keys() & {"reframe", "tone"} for r in rows):
        print("note: edit.reframe and edit.tone are applied only in the smooth build (leave out --plain)")
    overlap = any(r.get("dissolve_frames") for r in rows)
    tags = output_tags([root / r["clip"] for r in rows])
    tmp = Path(tempfile.mkdtemp(prefix="cut_", dir=out.parent))
    try:
        sources = _sources(root, rows, tmp)
        cmd, f = ["ffmpeg", "-v", "error", "-y"], []
        for i, (r, (clip, first)) in enumerate(zip(rows, sources)):
            cmd += ["-i", str(clip)]
            f.append(f"[{i}:v]{trim_filter(first, first + r['frames'])},"
                     f"{media.conform_filter(media.colour_tags(clip), tags, size)}[v{i}]")
            if overlap:
                continue  # the sound is laid by _plain_sound
            samples = r["frames"] * SR // FPS
            if has_audio(clip):
                f.append(f"[{i}:a]aresample={SR},aformat=channel_layouts=stereo,atrim=start_sample={first * SR // FPS}:end_sample={first * SR // FPS + samples},"
                         f"asetpts=PTS-STARTPTS,apad=whole_len={samples},volume={shot_gain(r):.6f}[a{i}]")
            else:
                f.append(f"anullsrc=r={SR}:cl=stereo,atrim=end_sample={samples}[a{i}]")
        if overlap:
            f += _dissolves(rows)
            sound = []
        else:
            f.append("".join(f"[v{i}][a{i}]" for i in range(len(rows))) + f"concat=n={len(rows)}:v=1:a=1[v][a]")
            sound = ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
        cmd += ["-filter_complex", ";".join(f), "-map", "[v]", *sound, "-sws_flags", media.EXACT,
                "-c:v", "libx264", "-crf", "18", "-r", str(FPS)]
        if not (lines or overlap or _has_sfx(rows)):
            _run([*cmd, str(out)])
            return {}
        import numpy as np
        bare = tmp / "bare.mp4"
        _run([*cmd, str(bare)])
        mix = _plain_sound(root, rows, sources) if overlap else read_audio(bare)
        mix = mix[:total_frames(rows) * SR // FPS]  # not AAC's padding: a sound past the end is cut at the picture's
        own = heard_s(mix)
        mix = add_sfx(mix, root, rows, under=True)
        if lines:
            mix = lay_narration(mix, lines)
        mix = add_sfx(mix, root, rows, under=False)
        raw = tmp / "sound.f32"
        raw.write_bytes(mix.astype(np.float32).tobytes())
        _run(["ffmpeg", "-v", "error", "-y", "-i", str(bare), "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(raw),
              "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"own_sound_s": own}


def _refuse_overwrite(root: Path, out: Path, slug: str) -> None:
    """Refuse to write over a file of the film: only an earlier cut (its edit list names it) or export is replaced."""
    if not out.exists():
        return
    if out.resolve().parent == (root / folders.EXPORTS).resolve() and re.fullmatch(rf"{re.escape(slug)}_v\d+\.mp4",
                                                                                 out.name):
        return
    try:
        if json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))["cut"] == out.name:
            return
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise ProjectError(f"{out.name} is already there and is not an earlier cut or export, so the cut is not written "
                       "over it: give --out a new name, or move the file away first")


def build_cut(root, out, *, only=None, smooth=True, narration=True) -> Path:
    """Write the cut `out` and its edit list `<out stem>.edl.json`; returns `out`."""
    root, out = Path(root), Path(out)
    if out.resolve().is_relative_to((root / folders.GENERATIONS).resolve()):
        raise ProjectError(f"{out.name} would be written under {folders.GENERATIONS}/, where the takes are: a take is "
                           f"paid for and never overwritten; write the cut under {folders.EDIT}/")
    cfg = load_config(root)
    _refuse_overwrite(root, out, cfg.slug)
    require_ffmpeg()
    aspect = cfg.aspect
    rows = edit_list(root, only)
    size = cut_size(rows, aspect)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = narration_lines(root, rows) if narration else []
    info = {"smooth": smooth, **(build_smooth(root, rows, out, size, aspect, lines) if smooth
                                 else build_plain(root, rows, out, size, lines))}
    if lines:
        info["narration"] = [{k: p[k] for k in ("id", "at_s", "dur_s")} for p in lines]
    total = total_frames(rows)
    out.with_suffix(".edl.json").write_text(
        json.dumps({"cut": out.name, "fps": FPS, "frames": total, "size": list(size), **info, "shots": rows},
                   indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return out


def register(sub) -> None:
    p = sub.add_parser("cut", help="Build the rough cut from the kept takes, frame-accurately.")
    p.add_argument("--plain", action="store_true",
                   help="plain cuts only (default: ease chained cuts, carry sound across cuts, limit peaks)")
    p.add_argument("--no-narration", action="store_true",
                   help=f"leave the narration ({folders.STORY}/narration.json, {folders.EDIT}/vo/) out of the cut")
    p.add_argument("--only", help="a range of shots by shots.json order, e.g. S01-S04 (default: all)")
    p.add_argument("--out", help=f"the cut to write (default: {folders.EDIT}/roughcut_vN.mp4, one above the highest)")


def run(args) -> int:
    root = find_root()
    only = shot_range(args.only, [s["id"] for s in _shots(root)])
    out = root / args.out if args.out else next_numbered(root / folders.EDIT, "roughcut")  # --out is root-relative
    out = build_cut(root, out, only=only, smooth=not args.plain, narration=not args.no_narration).resolve()
    edl = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    rows, total = edl["shots"], edl["frames"]
    try:
        shown = out.relative_to(root.resolve()).as_posix()
    except ValueError:
        shown = str(out)
    w, h = edl["size"]
    print(f"saved {shown}: {len(rows)} shots, {total} frames ({total / FPS:.2f}s), {w}x{h}; "
          f"the file has {clip_frames(out)} frames")
    for r in rows:
        print(f"  {r['id']:<5} {r['start']:6.2f}s  {r['frames']:3d} frames  {Path(r['clip']).name}"
              + (f"  trim {r['trim']}s" if r["trim"] else "")
              + (f"  edit: {'; '.join(edit_ops.describe(op) for op in r['ops'])}" if r.get("ops") else "")
              + (f"  eases {r['eased_into_next']['zoom_pct']:+.1f}% into the next shot" if r.get("eased_into_next") else "")
              + (f"  sound tail: {r['sound_tail']}" if r.get("sound_tail") else ""))
    for r in rows:
        if record := r.get("tone"):
            steps = [f"step {'from' if k == 'step_in' else 'to'} {x['with']} {x['before']:+.1f} -> {x['after']:+.1f} L*"
                     for k in ("step_in", "step_out") if (x := record.get(k))]
            print(f"  {r['id']} tone {record['mode']}: " + "; ".join(steps))
    for x in edl.get("narration", []):
        print(f"  narration {x['id']:<5} at {x['at_s']:6.2f}s, {x['dur_s']:.2f}s")
    if edl["smooth"]:
        print(f"  peak {edl['peak_dbfs_before']} dBFS, gain {edl['gain_db']} dB to keep it under -1 dBFS")
    for line in format_known_flaws(known_flaws(root, rows)) + unreadable_notice(root) + open_flag_lines(root, rows):
        print(line)
    return 0
