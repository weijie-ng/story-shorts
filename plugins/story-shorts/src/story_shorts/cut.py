"""Build a rough cut from the kept takes, frame-accurately, and save its edit list.

Each shot is its kept take (05_prompts/<shot>.md), cut at its "trim N.NNs" and started at its
"head N.NNs", in the order of 05_prompts/shots.json. A trim keeps every frame shown before that
time (frames at k/24 s < trim), so the cut lands on whole frames, and the audio is cut to the
same length as the picture.

The default (smooth) build also hides what Omni does at a cut:
  - Omni enlarges every frame it is given by 2.2-2.8%, so a chained shot opens a little closer
    than the shot before it ended. Where the next shot opens on the same picture enlarged, the
    outgoing shot eases to the same size and colour over its last RAMP_S.
  - Omni fades every clip's sound in over ~0.75 s. The outgoing shot's sound carries on under the
    next shot's fade-in for TAIL_S (an L-cut) and every joint gets an XF_S crossfade.
  - Peaks are held under -1 dBFS.
  - A shot can be reframed in the edit with "edit": {"reframe": {...}} in shots.json: "zoom"
    (1.08 = 8% closer), "anchor_y" (the point that stays put) and optionally "ease_in_s".
  - A light step at a cut is closed with "edit": {"tone": ...}: "match_prev" (the shot's start takes the previous
    shot's brightness and colour, easing to its own by its end), "match_next" (the mirror), "match_both" (a ramp from
    one to the other) or {"curve": [[in, out], ...]} in L*. See tone.py; the edit list records each step before and
    after. A tone on either side of a chained cut replaces the colour shift of its ease.

Colour is exact: every take is read with its own matrix and range (providers differ) and the cut is written bt709,
each shot encoded on its own, so changing one shot's edit leaves the other shots' pixels as they were.

The cut keeps the kept takes' frame size: the largest of them, never above Omni's top resolution
(720p: 720x1280 for 9:16, 1280x720 for 16:9, by the film's aspect). Takes of different sizes are all scaled to that size, with a warning.

With narration (01_story/narration.json and 07_edit/vo/takes.json, recorded by `narrate`), each line's WAV is laid
over its shot at the shot's start in the built cut plus the line's offset_s, at NARRATION_DB; the shot's sound ducks
DUCK_DB under the line's speech with DUCK_RAMP_S ramps. --no-narration leaves it out. The lines are in the edit list.

The edit list is written next to the cut as <name>.edl.json; check-cuts reads it.
"""
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from story_shorts import folders, look_light, media, tone
from story_shorts.check_cuts import camera_move
from story_shorts.edit_ops import EDIT_KEYS, check_tone, tone_at_join
from story_shorts.known_flaws import format_known_flaws, known_flaws, unreadable_notice
from story_shorts.look_light import WINDOW_FRAMES
from story_shorts.media import FPS, SR, clip_frames, clip_size, frame_size, has_audio, require_ffmpeg
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.shotfile import kept_take

RAMP_S = 1.5   # the outgoing shot eases to the next shot's size over this long
TAIL_S = 0.75  # its sound carries on this long under the next shot (Omni fades in over ~0.75 s)
XF_S = 0.010   # crossfade at every sound joint
DUCK_DB = -8.0        # the shot sound drops this much under each narration line ...
DUCK_RAMP_S = 0.15    # ... with ramps this long
NARRATION_DB = -4.0   # narration level on the mix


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
        if isinstance(edit, dict) and edit.get("tone") is not None:  # null is unset
            check_tone(edit["tone"], f'{folders.PROMPTS}/shots.json: {s["id"]}')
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


def edit_list(root, only=None) -> list:
    root = Path(root)
    rows, start = [], 0
    for s in _shots(root):
        if only and s["id"] not in only:
            continue
        clip, take = kept_take(root, s["id"])
        if clip is None:
            raise ProjectError(f"{s['id']}: no kept take")
        trim = take.trim
        total = clip_frames(clip)
        end = min(math.ceil(trim * FPS - 1e-6), total) if trim else total
        head = take.head or 0.0  # this take's own head, not another kept row's
        first = math.ceil(head * FPS - 1e-6) if head else 0  # the first frame at or after the head time
        frames = end - first
        if frames <= 0:
            raise ProjectError(f"{s['id']}: trim {trim}s / head {head}s leave no frames")
        for k in s.get("audio") or {}:
            if k not in ("mute", "duck"):
                print(f"warn  {s['id']}: audio.{k} is not supported")
        rows.append({"id": s["id"], "scene": s.get("scene"), "clip": clip.relative_to(root).as_posix(), "trim": trim,
                     "size": list(clip_size(clip)), **({"head": head, "first_frame": first} if head else {}),
                     "frames": frames, "start_frame": start, "start": round(start / FPS, 4), "dur": round(frames / FPS, 4),
                     "sound": s.get("sound", ""), **({"edit": s["edit"]} if s.get("edit") else {}),
                     **({"audio": s["audio"]} if s.get("audio") else {})})
        start += frames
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
    max_w, max_h = frame_size(aspect, "720p")  # never bigger than Omni's top resolution
    k = min(1.0, max_w / w, max_h / h)
    w, h = max(2, round(w * k / 2) * 2), max(2, round(h * k / 2) * 2)  # even sizes, for yuv420p
    if len(by_size) > 1:
        sizes = ", ".join(f"{a}x{b} ({', '.join(ids)})" for (a, b), ids in by_size.items())
        print(f"warn  the kept takes are not all one size: {sizes}; the cut is {w}x{h}, "
              "so the smaller takes are scaled up")
    return w, h


def _tail(err: bytes) -> str:
    return (err or b"").decode("utf-8", errors="replace").strip()[-400:]


def _capture(cmd) -> bytes:
    """Run an ffmpeg command and return its stdout; a failure is a ProjectError with the stderr tail."""
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
    if r.returncode != 0:
        raise ProjectError(f"ffmpeg failed: {_tail(r.stderr)}")
    return r.stdout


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
                k = p.stdout.readinto(buf[got:])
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
    trim = f"trim=start_frame={first}:end_frame={first + n},setpts=PTS-STARTPTS,fps={FPS}"
    got = _read_into(media.decode_args(clip, (w, h), filters=trim), out)
    return out[:got // (w * h * 3)]


def shot_frames(root, row, size, count=None):
    """The frames of the edit-list row `row` at `size`, after the edits that pick and reorder them (see edit_ops) and
    before "tone" and "reframe"; only the first `count` when given."""
    n = row["frames"] if count is None else min(count, row["frames"])
    return read_frames(root / row["clip"], n, row.get("first_frame", 0), size)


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


def _tone_shot(root, frames, rows, i, ends, size) -> None:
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
            head = shot_frames(root, rows[i + 1], size, WINDOW_FRAMES)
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
    with tempfile.TemporaryFile() as err:
        try:
            enc = subprocess.Popen([*media.encode_args(size, FPS, tags), "-bf", "0", str(out)], stdin=subprocess.PIPE,
                                   stderr=err)
        except OSError as e:
            raise ProjectError(f"could not start ffmpeg: {e}") from None
        broken = False
        try:
            enc.stdin.write(memoryview(frames).cast("B"))  # the array itself, not a copy of it
        except OSError:  # BrokenPipeError: the encoder died; its log says why
            broken = True
        finally:
            try:
                enc.stdin.close()
            except OSError:
                broken = True
            code = enc.wait()
        if code != 0 or broken:
            err.seek(0)
            raise ProjectError(f"ffmpeg failed encoding the picture: {_tail(err.read())}")


def _match_size(im, aspect="9:16"):
    """The frame at the size chained_match measures at (360p in the film's aspect)."""
    import cv2
    w, h = frame_size(aspect, "360p")
    if im.shape[:2] == (h, w):
        return im
    return cv2.resize(im, (w, h), interpolation=cv2.INTER_AREA)


def read_audio(clip):
    import numpy as np
    if not has_audio(clip):
        return np.zeros((0, 2), np.float32)
    raw = _capture(["ffmpeg", "-v", "error", "-i", str(clip), "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"])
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
    of its last 1.5 s, so no tap, crack or growl is repeated."""
    x = round(TAIL_S * SR)
    before = rms_db(a[max(0, length - SR // 2):length])
    if len(a) >= length + x:
        handle = a[length:length + x]
        loudest = max(rms_db(handle[k:k + SR // 8]) for k in range(0, x - SR // 16, SR // 8))
        if loudest <= before + 4:
            return handle.copy(), "its own sound past the trim"
    lo = max(0, length - round(1.5 * SR))
    best, best_db = lo, 1e9
    for s in range(lo, max(lo, length - x) + 1, SR // 20):
        w = a[s:s + x]
        if len(w) < x:
            break
        if rms_db(w) < best_db:
            best, best_db = s, rms_db(w)
    return a[best:best + x].copy(), f"the quietest stretch of its tail, from {best / SR:.2f}s"


def fade(n, rising):
    import numpy as np
    t = np.linspace(0, 1, n, dtype=np.float32)
    g = np.sin(t * np.pi / 2) ** 2
    return (g if rising else g[::-1])[:, None]


def _run(cmd):
    _capture(cmd)


def narration_lines(root, rows) -> list:
    """The narration lines whose shot is in the cut, each placed at that shot's start plus offset_s: dicts with
    id, at_s, dur_s (the file's real length), the speech span and the wav. [] when there is no narration or no
    recorded takes.json. A line placed at or past the cut's end is left out, with a warning."""
    from story_shorts.narrate import NARRATION_FILE, VO_DIR, _load_narration

    root = Path(root)
    if not (root / NARRATION_FILE).is_file() or not (root / VO_DIR / "takes.json").is_file():
        return []
    data = _load_narration(root)
    starts = {r["id"]: r["start_frame"] / FPS for r in rows}
    length = sum(r["frames"] for r in rows) / FPS
    all_ids = {s["id"] for s in _shots(root)}
    placed = []
    for x in data["lines"]:
        shot = x.get("shot")
        if shot not in starts:
            if shot not in all_ids:
                raise ProjectError(f"narration {x['id']}: its shot {shot} is not in {folders.PROMPTS}/shots.json")
            continue  # a shot left out by --only
        wav = root / VO_DIR / f"{x['id']}.wav"
        if not wav.is_file():
            raise ProjectError(f"narration {x['id']}: {VO_DIR}/{x['id']}.wav does not exist; run `story-shorts narrate`")
        mono = read_audio(wav)[:, 0]
        loud = (abs(mono) > 0.004).nonzero()[0]
        lead, speech = (loud[0] / SR, (loud[-1] - loud[0]) / SR) if len(loud) else (0.0, len(mono) / SR)
        at = starts[shot] + float(x.get("offset_s", 0))
        if at >= length:
            print(f"warn  narration {x['id']}: starts at {at:.2f}s, at or past the end of the cut ({length:.2f}s); "
                  "left out")
            continue
        placed.append({"id": x["id"], "at_s": round(at, 3), "dur_s": round(len(mono) / SR, 3), "wav": wav,
                       "speech": (at + lead, at + lead + speech)})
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


def build_smooth(root, rows, out, size, aspect="9:16", lines=()):
    import numpy as np
    root = Path(root)
    frames_total = sum(r["frames"] for r in rows)
    # each shot's first frame, read at the cut's size and kept at the size chained_match measures at
    firsts = [_match_size(shot_frames(root, r, size, 1)[0], aspect) for r in rows]
    tags = output_tags([root / r["clip"] for r in rows])
    tmp = Path(tempfile.mkdtemp(prefix="cut_", dir=out.parent))
    try:
        raw_sound, pieces = tmp / "sound.f32", tmp / "shots.txt"
        raw, ends = [], []  # the _ends of each shot, as its take is and as the cut shows it
        mix = np.zeros((frames_total * SR // FPS + round(TAIL_S * SR), 2), np.float32)
        xf = round(XF_S * SR)
        for i, r in enumerate(rows):
            clip = root / r["clip"]
            frames = shot_frames(root, r, size)
            raw.append(_ends(frames))
            if (r.get("edit") or {}).get("tone"):
                _tone_shot(root, frames, rows, i, ends, size)  # in place, before the ease and the reframe
            nxt = rows[i + 1] if i + 1 < len(rows) else None
            if nxt and nxt["scene"] == r["scene"]:
                match = chained_match(frames[-1], firsts[i + 1], aspect)
                if match:
                    if tone_at_join(r, nxt):
                        match["lab_shift"] = [0.0, 0.0, 0.0]  # the tone carries the light across this cut
                    ease_tail(frames, match)  # in place
                    r["eased_into_next"] = {"zoom_pct": round((match["scale"] - 1) * 100, 2),
                                            "lab_shift": [round(v, 2) for v in match["lab_shift"]]}
            if (r.get("edit") or {}).get("reframe"):
                reframe(frames, r["edit"]["reframe"])  # in place, after the ease: both sides of a chained cut share it
            ends.append(_ends(frames))
            _encode_shot(frames, tmp / f"shot_{i:04d}.mp4", size, tags)
            del frames  # one shot's frames in memory at a time: free them before the next shot is read

            a = read_audio(clip)[r.get("first_frame", 0) * SR // FPS:] * np.float32(shot_gain(r))
            length = r["frames"] * SR // FPS
            seg = np.zeros((length, 2), np.float32)
            seg[:min(length, len(a))] = a[:length]
            seg[:xf] *= fade(xf, True)
            s0 = r["start_frame"] * SR // FPS
            if nxt and len(a):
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
        if lines:
            mix = lay_narration(mix, lines)
        peak = float(np.abs(mix).max())
        gain = min(1.0, 10 ** (-1 / 20) / peak) if peak else 1.0
        mix *= gain
        raw_sound.write_bytes(mix.astype(np.float32).tobytes())
        pieces.write_text("".join(f"file 'shot_{i:04d}.mp4'\n" for i in range(len(rows))), encoding="utf-8")
        _run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(pieces), "-f", "f32le",
              "-ar", str(SR), "-ac", "2", "-i", str(raw_sound), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
              "-shortest", str(out)])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"peak_dbfs_before": round(20 * math.log10(peak + 1e-9), 1), "gain_db": round(20 * math.log10(gain), 1)}


def build_plain(root, rows, out, size, lines=()):
    root = Path(root)
    w, h = size
    if any((r.get("edit") or {}).keys() & {"reframe", "tone"} for r in rows):
        print("note: edit.reframe and edit.tone are applied only in the smooth build (leave out --plain)")
    cmd, f = ["ffmpeg", "-v", "error", "-y"], []
    tags = output_tags([root / r["clip"] for r in rows])
    for i, r in enumerate(rows):
        clip = root / r["clip"]
        cmd += ["-i", str(clip)]
        first = r.get("first_frame", 0)
        f.append(f"[{i}:v]trim=start_frame={first}:end_frame={first + r['frames']},setpts=PTS-STARTPTS,fps={FPS},"
                 f"{media.conform_filter(media.colour_tags(clip), tags, size)}[v{i}]")
        samples = r["frames"] * SR // FPS
        if has_audio(clip):
            f.append(f"[{i}:a]aresample={SR},aformat=channel_layouts=stereo,atrim=start_sample={first * SR // FPS}:end_sample={first * SR // FPS + samples},"
                     f"asetpts=PTS-STARTPTS,apad=whole_len={samples},volume={shot_gain(r):.6f}[a{i}]")
        else:
            f.append(f"anullsrc=r={SR}:cl=stereo,atrim=end_sample={samples}[a{i}]")
    f.append("".join(f"[v{i}][a{i}]" for i in range(len(rows))) + f"concat=n={len(rows)}:v=1:a=1[v][a]")
    cmd += ["-filter_complex", ";".join(f), "-map", "[v]", "-map", "[a]", "-sws_flags", media.EXACT,
            "-c:v", "libx264", "-crf", "18", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", str(out)]
    if not lines:
        _run(cmd)
        return {}
    import numpy as np
    tmp = Path(tempfile.mkdtemp(prefix="cut_", dir=out.parent))
    try:
        bare = tmp / "bare.mp4"
        _run(cmd[:-1] + [str(bare)])
        mix = lay_narration(read_audio(bare), lines)
        raw = tmp / "sound.f32"
        raw.write_bytes(mix.astype(np.float32).tobytes())
        _run(["ffmpeg", "-v", "error", "-y", "-i", str(bare), "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(raw),
              "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {}


def build_cut(root, out, *, only=None, smooth=True, narration=True) -> Path:
    """Write the cut `out` and its edit list `<out stem>.edl.json`; returns `out`."""
    require_ffmpeg()
    root, out = Path(root), Path(out)
    aspect = load_config(root).aspect
    rows = edit_list(root, only)
    size = cut_size(rows, aspect)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = narration_lines(root, rows) if narration else []
    info = {"smooth": smooth, **(build_smooth(root, rows, out, size, aspect, lines) if smooth
                                 else build_plain(root, rows, out, size, lines))}
    if lines:
        info["narration"] = [{k: p[k] for k in ("id", "at_s", "dur_s")} for p in lines]
    total = sum(r["frames"] for r in rows)
    out.with_suffix(".edl.json").write_text(
        json.dumps({"cut": out.name, "fps": FPS, "frames": total, "size": list(size), **info, "shots": rows},
                   indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return out


def _next_output(root: Path) -> Path:
    n = 1
    while (root / folders.EDIT / f"roughcut_v{n}.mp4").exists():
        n += 1
    return root / folders.EDIT / f"roughcut_v{n}.mp4"


def register(sub) -> None:
    p = sub.add_parser("cut", help="Build the rough cut from the kept takes, frame-accurately.")
    p.add_argument("--plain", action="store_true",
                   help="plain cuts only (default: ease chained cuts, carry sound across cuts, limit peaks)")
    p.add_argument("--no-narration", action="store_true",
                   help=f"leave the narration ({folders.STORY}/narration.json, {folders.EDIT}/vo/) out of the cut")
    p.add_argument("--only", help="a range of shots by shots.json order, e.g. S01-S04 (default: all)")
    p.add_argument("--out", help=f"the cut to write (default: the next free {folders.EDIT}/roughcut_vN.mp4)")


def run(args) -> int:
    root = find_root()
    only = shot_range(args.only, [s["id"] for s in _shots(root)])
    out = root / args.out if args.out else _next_output(root)  # a relative --out is root-relative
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
    for line in format_known_flaws(known_flaws(root, rows)) + unreadable_notice(root):
        print(line)
    return 0
