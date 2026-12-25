"""Check every cut of an edit: the picture and the sound either side of each cut.

  story-shorts check-cuts 07_edit/roughcut_v7.mp4            local measurements only, free
  story-shorts check-cuts 07_edit/roughcut_v7.mp4 --listen   plus a reviewer listening to the soundtrack (~US$0.01)
  story-shorts check-cuts 08_exports/film_v3_sfx.mp4 --added-to 08_exports/film_v3.mp4   sounds laid by hand, free
  story-shorts check-cuts 08_exports/film_v3.mp4 --blind     any mp4: a model watches it with sound and no script (a rough 1 review call, about US$0.01, per started minute)

The cut must have been built with `story-shorts cut`: its edit list (<name>.edl.json, next to the
cut) gives the exact frame of every cut.

Picture, per cut (the last frame shown of shot A against the first frame of shot B):
  jump    the picture change at the cut, as a multiple of the normal frame-to-frame change
          around it. A chained cut should be close to 1; a hard cut is far above it.
  shift   for cuts inside a scene: the camera move between the two frames, from matched
          features (scale %, rotation, x/y shift in pixels of the frame).
  colour  the step in brightness (L*) and colour (a* green-red, b* blue-yellow) of the
          whole frame, CIELAB, 0-100 scale for L*: the mean of the second after the cut minus the mean of the second
          before it, printed at every cut; p95 is the same step of the highlights (reported, never flagged alone).
          Inside one scene it is flagged (advice only) as `light` (medium from [checks] light_step_medium L*, high from
          light_step_high) or `look` (colour change of PROVISIONAL_LOOK_CHROMA or more), unless the cut is a planned
          change: a colour-script change row that starts at the second shot, or a light state that differs between the
          two shots. A `light` flag names the "tone" line of shots.json that closes the step free in the next cut. A
          cut between two scenes is never flagged: a change of place is expected. A shot that comes back to a scene
          after other scenes is compared the same way with the last shot of that scene, the last second of it against
          the first second of this one (report.json "returns"). The limits are provisional. report.json gives them
          under "look_limits". To calibrate them on real cuts, follow tests/live/README.md.
At a dissolve the stills of each side, on every sheet, and the frames of a return to a scene are taken outside the
overlap (inside it they show both shots), and the cut's row says "dissolve".
Sound, per cut (the half second either side):
  level   loudness before and after (dBFS RMS) and the jump between them
  tone    spectral centroid before and after (Hz): a jump means the sound changes character
  click   the biggest sample-to-sample step at the cut against the median step near it
Sound onsets, over the whole cut (a free list, never a flag): every 20 ms window at -40 dBFS or louder that is
12 dB or more above the loudest window of the 0.25 s before it, at least 0.25 s apart, at most 16 (the strongest; those not under narration are picked first).
The first 0.25 s of the cut has no history and never lists one. Each onset not under narration gets a strip of
three stills (0.2 s before, at, 0.2 s after) for the reviewer to find the action that makes the sound; an onset under
narration is a note line only. The 12 dB and -40 dBFS were checked on one film's rough cuts (see ONSET_RISE_DB).
Laid sounds: every "sfx" of the edit list is listed with the same three stills around its loudest onset, under narration
or not, since the onset list can miss one over the shot's own sound. report.json lists them under "laid_sounds".
Join sheets, free, one per cut: qc/cuts/<cut name>/join_<A>_<B>.png, four stills of the last second of shot A, four
of the first second of shot B, and under them what each declares ("state_out" of A, "state_in" of B) and what differs
(see continuity). report.json lists them under "join_sheets".
Scene sheets, free, for every scene (shots.json "scene") that has two or more shots in the cut: qc/cuts/<cut name>/
scene_<scene>.png, one labelled row per shot of the scene in cut order (its first, middle and last frame as cut), with
the location's 02_references/locations/<scene>/establishing.png as the first tile when it exists. A door, a window or a
set piece that differs between two shots of one place shows up when the rows are read down a column, even when the
shots are not neighbours. A sheet has at most MAX_SHEET_SHOTS rows: a longer scene goes on in scene_<scene>_p2.png and
so on, so every shot is shown. report.json lists them under "scene_sheets".
Writes qc/cuts/<cut name>/: report.json, report.md, a frame pair per cut, contact sheets and scene sheets.

--added-to needs no edit list for either file: `check-cuts <effects mix> --added-to <the file it was mixed onto>` (free)
lists each sound the mix adds with a strip of three stills of the mix (0.2 s before, at, 0.2 s after) in
qc/cuts/<mix>_added/, and the stretches it makes 6 dB or more quieter (ducks and mutes, information only). It subtracts the
base from the mix sample by sample and keeps what is left below 4 kHz (the AAC re-encode's own errors lie mostly above
it): a 20 ms window is an added sound when that is -36 dBFS or louder and the mix is not quieter than the base there, so
a sound laid under narration or music is found too (windows within 0.1 s joined, at most 16 listed, the loudest). The
base must be the file the mix was made from (video copied, so the frames match); a sound quieter than -36 dBFS below
4 kHz (a very quiet effect, a hiss, a high chime) is not listed. Both files must have the same number of video frames. Never a flag: the
reviewer confirms the action under each sound. Limits: the band and floor were set on one film's five effects mixes, so on
louder, sharper sound than that the re-encode can leave a short line (20 to 40 ms, "dB against it" below 0) for a sound
nobody laid; a sound laid where the base was also lowered or muted shows only as a quieter stretch.

--blind needs no edit list and measures nothing. It sends the whole file, shrunk to about 360p with its sound, and
a prompt with the length and nothing else (no brief, script, shot list, prompts or production.md). The reply, a
retelling and the moments that confused the viewer, goes to qc/cuts/<name>_blind/. Every moment is an unconfirmed
medium "story" flag: a model's retelling is never a verdict.
"""
import math
import json
import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

from story_shorts import folders, join_sheets, look_light, media, spend
from story_shorts.media import FPS, SR
from story_shorts.project import ProjectError, find_root, load_config, load_key
from story_shorts.review import Flag, GeminiReviewer, ReviewFailed, imread, imwrite, print_dry_run, write_report

KIND = "cuts"
MAX_SHEET_SHOTS = 8      # rows of one scene sheet
SHEET_TILE = 280         # the longest side of one tile of a scene sheet, in pixels
ONSET_WINDOW_S = 0.02    # RMS window of the onset list
ONSET_HISTORY_S = 0.25   # a window is compared with the loudest one in this much time before it
# The onset rule (not the command) was run by script on one real film's five rough cuts (about 2 minutes each, 84 to 96 s
# of narration): 21 to 27 onsets each with the cap lifted, 4 or 5 of them outside narration (always among the 16 the
# command lists); the leftover landing sound of a shot whose action had moved to the shot before was listed outside
# narration, 0.09 s into its shot, in the cut that has it (the cut's level jump there was +17.3 dB).
ONSET_RISE_DB = 12.0     # ... and must be this far above it
ONSET_FLOOR_DB = -40.0   # ... and be at least this loud (dBFS)
ONSET_GAP_S = 0.25       # at least this far apart; the stronger one is kept
ONSET_LIMIT = 16         # the strongest this many are listed
ADDED_WINDOW_S = 0.02    # --added-to: RMS window
# --added-to, measured read-only on one real film's five effects mixes (each the export plus hand-laid sounds, same
# frame count as its export). A level difference (mix 6 dB over base) found the two hand-laid knocks in the four mixes
# that have them and nothing else, but it cannot find a sound laid under louder narration. The full-band residual (mix
# minus base) finds that, but on these real files the AAC re-encode left up to 3 false sounds per mix (10 in all, none in one mix) at -40 to -31 dBFS.
# Below 4 kHz the re-encode's residual was at most -40.4 dBFS (-46 in four of the five mixes) and the knocks were -21 to
# -27 dBFS, so the residual is low-passed at ADDED_LOWPASS_HZ and an added sound needs ADDED_FLOOR_DB: no false sound
# on the five mixes, and every knock found. (The knocks are 9 dB or more over the floor.) The band and floor were set on
# that one film: on louder, sharper sound the re-encode can still leave a short line (20 to 40 ms) for a sound nobody laid.
ADDED_GAIN_DB = 6.0      # a window this much quieter in the mix than in the base is a duck or mute (information only)
ADDED_DUCK_FLOOR_DB = -40.0  # ... where the base is at least this loud (dBFS)
ADDED_LOWPASS_HZ = 4000.0    # the residual is measured below this frequency
ADDED_FLOOR_DB = -36.0   # an added sound is a window whose low-passed residual (mix minus base) is at least this loud
ADDED_NOT_QUIETER_DB = 1.0   # ... and where the mix is no more than this far below the base (else it is a duck)
ADDED_LIMIT = 16         # at most this many added sounds are listed (the loudest)
# The residual rule was first checked on synthetic audio (speech-like bursts at a median -18 dBFS, an 80 ms knock laid
# at 400 random times with the ffmpeg.md recipe): the residual is about -20 dBFS at the knock on speech or in a pause. A
# plain level comparison missed a knock laid at or under the speech.
ADDED_JOIN_S = 0.1       # windows of one sound this close (s) join into one region
# --blind: the review model reads 1 frame a second of a video by default. Measured live with two paid probe calls on a
# synthetic 20 s clip (a counter changing every 0.25 s and a spoken sentence, sent as the same 360p 12 fps copy): by
# default it read 20 of the 80 numbers and placed a beep at 6 s instead of 12 s; with fps=4 on the video part it read
# all 80 and placed the beep at 11.75 s. Prompt tokens: 2515 (default) against 7295 (4 fps) for 20 s, so about 330
# video tokens per second of film at 4 fps. It heard and transcribed the speech word for word either way.
BLIND_FPS = 4
# The estimate, measured live: a blind watch at 4 fps sent 4,732 prompt tokens for a 12 s file and 7,295 for a 20 s
# file (by scaling, about 22,000 to 24,000 a minute; no minute-long file was sent), and one check-clip review of a real take sent 40,663. So a started minute is priced as one review call,
# which covers it about twice over. A rough figure (billing is by tokens). One constant: the dry run, the reserve and
# the spend line all use it.
BLIND_CALLS_PER_MINUTE = 1
BLIND_MAX_SECONDS = 180
BLIND_MAX_BYTES = 15 * 1024 * 1024  # inline video is capped near 20 MB by the review model

BLIND_SCHEMA = {
    "type": "object",
    "properties": {
        "retelling": {"type": "string"},
        "confusing": {"type": "array", "items": {"type": "object", "properties": {
            "time_s": {"type": "number"},
            "kind": {"type": "string", "enum": ["who", "where_from", "sound", "why", "jump", "other"]},
            "what": {"type": "string"}},
            "required": ["time_s", "kind", "what"]}},
        "ending_understood": {"type": "string", "enum": ["yes", "partly", "no"]},
    },
    "required": ["retelling", "confusing", "ending_understood"],
}

LISTEN_SCHEMA = {
    "type": "object",
    "properties": {
        "shots": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "heard": {"type": "string"}, "music": {"type": "boolean"},
            "voices": {"type": "string"}, "matches_intent": {"type": "string", "enum": ["yes", "partly", "no"]},
            "cut_in": {"type": "string"}, "problems": {"type": "array", "items": {"type": "string"}}},
            "required": ["id", "heard", "music", "voices", "matches_intent", "cut_in", "problems"]}},
        "overall": {"type": "string"},
    },
    "required": ["shots", "overall"],
}


def _run(cmd: list) -> bytes:
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
    if r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", errors="replace").strip()[-400:]
        raise ProjectError(f"ffmpeg failed: {err}")
    return r.stdout


def story_summary(root) -> str:
    """The text of 01_story/brief.md before its first `## ` heading, as one paragraph of at most 600 characters."""
    f = Path(root) / folders.STORY / "brief.md"
    if not f.is_file():
        return ""
    head = re.split(r"(?m)^## ", f.read_text(encoding="utf-8-sig"), maxsplit=1)[0]
    lines = [ln for ln in head.splitlines() if not ln.lstrip().startswith("# ")]  # drop the title line
    return " ".join(" ".join(lines).split())[:600]


def decode_gray(path, w=180, h=320):
    import numpy as np

    raw = _run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"])
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w)


def decode_audio(path):
    """Mono as the average of the two channels (ffmpeg's own -ac 1 downmix reads ~3 dB hot)."""
    import numpy as np

    raw = _run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"])
    return np.frombuffer(raw, np.float32).reshape(-1, 2).mean(axis=1)


def frame(path, n, out):
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vf", f"select=eq(n\\,{n})", "-frames:v", "1", str(out)])
    img = imread(out)
    if img is None:
        raise ProjectError(f"could not read frame {n} of {Path(path).name}")
    return img


def camera_move(a, b):
    """Scale, rotation and shift taking frame a to frame b, from ORB matches (None if too few).
    The frame size is taken from the frames."""
    import cv2
    import numpy as np

    orb = cv2.ORB_create(2000)
    ga, gb = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    ka, da = orb.detectAndCompute(ga, None)
    kb, db = orb.detectAndCompute(gb, None)
    if da is None or db is None or len(ka) < 10 or len(kb) < 10:
        return None
    matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(da, db)
    if len(matches) < 12:
        return None
    pa = np.float32([ka[m.queryIdx].pt for m in matches])
    pb = np.float32([kb[m.trainIdx].pt for m in matches])
    m, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=4.0)
    if m is None or inl is None or inl.sum() < 10:
        return None
    s = float(np.hypot(m[0, 0], m[1, 0]))
    h, w = a.shape[:2]
    cx, cy = w / 2, h / 2  # shift of the frame centre
    nx, ny = m[0, 0] * cx + m[0, 1] * cy + m[0, 2], m[1, 0] * cx + m[1, 1] * cy + m[1, 2]
    return {"scale": s, "scale_pct": round((s - 1) * 100, 1), "rot_deg": round(float(np.degrees(np.arctan2(m[1, 0], m[0, 0]))), 2),
            "dx_px": round(float(nx - cx), 1), "dy_px": round(float(ny - cy), 1),
            "inliers": int(inl.sum()), "matches": len(matches)}


def rms_db(x):
    import numpy as np

    if len(x) == 0:
        return -180.0
    return float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9))


def sound_onsets(audio, spans, limit: int | None = None) -> tuple:
    """(onsets, left_out_outside, left_out_under): the loud onsets of mono `audio` (see the module docstring), ordered
    by time. Each is a dict time_s, level_db, rise_db, under_narration (inside one of `spans`, a list of (start_s,
    end_s)). Onsets not under narration are picked first, strongest first, up to `limit`: they are the sounds that need
    a visible cause. Onsets under narration (every phrase start is a loud rise) take only the slots left over. The two
    counts say how many more of each kind passed the rules than were kept."""
    import numpy as np

    limit = ONSET_LIMIT if limit is None else limit
    w = int(SR * ONSET_WINDOW_S)
    n = len(audio) // w
    if n == 0:
        return [], 0, 0
    rms = np.sqrt((audio[:n * w].reshape(n, w).astype(np.float64) ** 2).mean(axis=1))
    level = 20 * np.log10(rms + 1e-9)
    hist = round(ONSET_HISTORY_S / ONSET_WINDOW_S)
    cands = []
    for i in range(hist, n):
        rise = level[i] - level[i - hist:i].max()
        if level[i] >= ONSET_FLOOR_DB and rise >= ONSET_RISE_DB:
            t = i * ONSET_WINDOW_S  # the window may hold the first sound of a line that starts inside it
            under = any(a - ONSET_WINDOW_S <= t <= b for a, b in spans)
            cands.append((i, float(rise), under))
    kept = []  # (i, rise, under)
    left = {}
    for want_under in (False, True):
        group = sorted((c for c in cands if c[2] == want_under), key=lambda c: -c[1])
        picked = []  # strongest first; a weaker one too close to a kept one is dropped
        for c in group:
            if all(abs(c[0] - k[0]) * ONSET_WINDOW_S >= ONSET_GAP_S for k in kept + picked):
                picked.append(c)
        room = max(limit - len(kept), 0)
        left[want_under] = max(len(picked) - room, 0)
        kept += picked[:room]
    out = []
    for i, rise, under in sorted(kept):
        out.append({"time_s": round(i * ONSET_WINDOW_S, 2), "level_db": round(float(level[i]), 1),
                    "rise_db": round(rise, 1), "under_narration": under})
    return out, left[False], left[True]


def laid_sounds(root: Path, rows: list, total: int) -> list:
    """Each "sfx" the edit list lays in the cut of `total` frames, in time order: "sound" (the file, or the shot and take
    it comes from) and "time_s", the second of the cut at which its loudest onset falls."""
    from story_shorts.sfx import hit_s

    out = []
    for r in rows:
        for x in r.get("ops", []):
            if x["op"] != "sfx":
                continue
            start = r["start_frame"] / FPS
            begin = start + x["at_s"]
            if begin >= total / FPS or begin + x["out_s"] - x["in_s"] <= 0:
                continue  # wholly outside: the cut left it out
            if "hit_at_s" in x:  # recorded for a sound file
                t = start + x["hit_at_s"]
            else:  # a take's range is measured here
                clip = root / x["clip"]
                part = decode_audio(clip)[round(x["in_s"] * SR):round(x["out_s"] * SR)] if clip.is_file() else []
                t = begin + (hit_s(part) if len(part) else 0.0)
            sound = PurePosixPath(x["file"]).name if "file" in x else f"{x['shot']} {x['take']}"
            out.append({"sound": sound, "time_s": round(min(max(t, 0.0), (total - 1) / FPS), 2)})
    return sorted(out, key=lambda a: a["time_s"])


def centroid(x):
    import numpy as np

    if len(x) < 512:
        return 0.0
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    freqs = np.fft.rfftfreq(len(x), 1 / SR)
    return float((spec * freqs).sum() / (spec.sum() + 1e-9))


def label(img, text):
    import cv2

    out = img.copy()
    # the bar and the text were sized for a 640 px frame; the longer side counts so a 16:9 tile is as readable as a
    # 9:16 one, and small tiles keep a bar of about 14 px
    k = max(max(out.shape[:2]) / 640, 0.55)
    cv2.rectangle(out, (0, 0), (out.shape[1], round(26 * k)), (0, 0, 0), -1)
    cv2.putText(out, text, (round(6 * k), round(19 * k)), cv2.FONT_HERSHEY_SIMPLEX, 0.55 * k, (255, 255, 255),
                max(1, round(k)), cv2.LINE_AA)
    return out


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def establishing_image(root, scene) -> "Path | None":
    """The establishing image of the location a shot's "scene" names: 02_references/locations/<scene>/establishing.png.
    The folder is found by look_light.location_dir (its name, then its name read without case, spaces and
    punctuation, then the one folder whose name holds the scene or is held by it); None when there is no such
    folder or image, or two fit."""
    d = look_light.location_dir(root, scene, need="establishing.png")
    return d / "establishing.png" if d else None


def _free_name(name: str, used: set) -> str:
    """`name`, with "_2" added until it is new (Windows and macOS file names ignore case)."""
    while name.lower() in used:
        name += "_2"
    used.add(name.lower())
    return name


def _fit_tile(img, size: tuple):
    """`img` shrunk to fit the (w, h) `size`, centred on black."""
    import cv2
    import numpy as np

    w, h = size
    k = min(w / img.shape[1], h / img.shape[0])
    small = cv2.resize(img, (max(1, round(img.shape[1] * k)), max(1, round(img.shape[0] * k))), interpolation=cv2.INTER_AREA)
    out = np.zeros((h, w, 3), np.uint8)
    y, x = (h - small.shape[0]) // 2, (w - small.shape[1]) // 2
    out[y:y + small.shape[0], x:x + small.shape[1]] = small
    return out


def alone_rows(rows: list) -> list:
    """The edit list's shots, each with "start_frame" and "frames" narrowed to the part of the cut that shows it alone:
    after the dissolve into it and before the dissolve into the next."""
    out = []
    for r, after in zip(rows, [*rows[1:], {}]):
        into, out_of = r.get("dissolve_frames", 0), after.get("dissolve_frames", 0)
        out.append({**r, "start_frame": r["start_frame"] + into, "frames": r["frames"] - into - out_of})
    return out


def scene_sheets(root, rows: list, folder: Path, still) -> tuple:
    """Write scene_<scene>.png in `folder` for each scene with two or more shots in the cut. `rows` is the edit
    list's shots; `still(k)` returns frame k of the cut. -> (list for report.json, list of note lines)."""
    import numpy as np

    by_scene = {}  # one sheet per location, however shots.json spells it ("Attic" and "attic")
    for r in rows:
        if isinstance(r.get("scene"), str) and _norm(r["scene"]):
            by_scene.setdefault(_norm(r["scene"]), []).append(r)
    sheets, notes, used = [], [], set()
    for shots in by_scene.values():
        scene = shots[0]["scene"]
        if len(shots) < 2:
            continue
        est = establishing_image(root, scene)
        est_img = imread(est) if est else None
        first = still(shots[0]["start_frame"])
        k = SHEET_TILE / max(first.shape[:2])
        size = (max(1, round(first.shape[1] * k)), max(1, round(first.shape[0] * k)))
        stem = re.sub(r"[^A-Za-z0-9_-]+", "_", scene).strip("_") or "scene"
        images = []
        for page in range(0, len(shots), MAX_SHEET_SHOTS):
            lines = []
            for i, r in enumerate(shots[page:page + MAX_SHEET_SHOTS]):
                n0, n = r["start_frame"], r["frames"]
                tiles = []
                for name, f in (("first", n0), ("middle", n0 + n // 2), ("last", n0 + n - 1)):
                    tiles.append(label(_fit_tile(still(f), size), f"{r['id']} {name} {f / FPS:.2f}s"))
                head = (label(_fit_tile(est_img, size), f"{scene} establishing") if est_img is not None and i == 0
                        else np.zeros((size[1], size[0], 3), np.uint8))
                lines.append(np.hstack([head] + tiles))
            number = page // MAX_SHEET_SHOTS + 1
            out = folder / f"scene_{_free_name(stem if number == 1 else f'{stem}_p{number}', used)}.png"
            imwrite(out, np.vstack(lines))
            images.append(out.relative_to(root).as_posix())
        entry = {"scene": scene, "image": images[0], "images": images, "shots": [r["id"] for r in shots],
                 "establishing": est_img is not None}
        sheets.append(entry)
        notes.append(f"scene sheet {', '.join(images)}: {', '.join(entry['shots'])} in cut order, first/middle/last "
                     "frame of each" + (", establishing image first" if est_img is not None
                                        else ", no establishing image found"))
    return sheets, notes


def _listen_prompt(root, rows, total_frames) -> str:
    plan = "\n".join(f"- {r['id']}: {r['start']:.2f}s to {r['start'] + r['dur']:.2f}s. Intended sound: {r['sound']}" for r in rows)
    story = story_summary(root)
    about = f" The film: {story}" if story else ""
    return f"""You are the sound editor of a short film, {total_frames / FPS:.2f} seconds long.{about} This is the rough cut's soundtrack: every shot still carries the raw sound generated with its video clip, so the sound may reset at every cut. The shots, with their times in the soundtrack and the sound each was meant to have:
{plan}

Listen to the whole soundtrack carefully, shot by shot. For each shot say what is actually heard, whether there is any music, any speech, voices, words or singing (none is wanted anywhere), anything that clashes with the intended sound, and how the sound joins the previous shot at the cut (smooth, a jump in level, a change of ambience, a click or pop, a sound cut off mid-way). Use the times above.
Answer as JSON only:
{{"shots": [{{"id": "S01", "heard": "what is heard", "music": true|false, "voices": "none or what", "matches_intent": "yes" | "partly" | "no", "cut_in": "how it joins the previous shot", "problems": ["..."]}}], "overall": "two sentences on the soundtrack as a whole"}}"""


def _listen(root, edit, rows, total_frames, reviewer) -> dict:
    """The reviewer listens to the soundtrack (sent as an mp3 in place of images)."""
    with tempfile.TemporaryDirectory() as tmp:
        mp3 = Path(tmp) / "soundtrack.mp3"
        _run(["ffmpeg", "-v", "error", "-y", "-i", str(edit), "-vn", "-ac", "1", "-b:a", "96k", str(mp3)])
        data = mp3.read_bytes()
    return reviewer.review([data], _listen_prompt(root, rows, total_frames), LISTEN_SCHEMA)


def _listen_flags(listen: dict) -> list:
    flags = []
    for s in listen.get("shots", []):
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id", "?"))
        if s.get("music"):
            flags.append(Flag("sound", "high", f"{sid}: music is heard ({s.get('heard', '')})"))
        voices = str(s.get("voices", "none"))
        if voices.strip().lower() not in ("", "none"):
            flags.append(Flag("sound", "high", f"{sid}: voices or words heard: {voices}"))
        if s.get("matches_intent") == "no":
            flags.append(Flag("sound", "medium", f"{sid}: does not match the intended sound ({s.get('heard', '')})"))
        for p in s.get("problems", []) if isinstance(s.get("problems"), list) else []:
            flags.append(Flag("sound", "low", f"{sid}: {p}"))
    return flags


def _blind_prompt(seconds: float) -> str:
    return f"""You are a first-time viewer watching a short video, {seconds:.0f} seconds long, with the sound on. You have not read anything about it and nobody has told you what it is meant to be. Do not guess what the makers meant: say only what you saw and heard.
Retell the story as you understood it, in 3 to 5 sentences. Then list, with the time in seconds, every moment where you thought "who is that?", "where did that come from?", "what made that sound?" or "why did that happen?", and every jump of place or time that you could not follow. Say if you understood the ending.
Answer as JSON only:
{{"retelling": "3 to 5 sentences", "confusing": [{{"time_s": 12.5, "kind": "who" | "where_from" | "sound" | "why" | "jump" | "other", "what": "what confused you"}}], "ending_understood": "yes" | "partly" | "no"}}"""


def _calls(n: int) -> str:
    return f"{n} review call" + ("" if n == 1 else "s")


def _blind_units(seconds: float) -> int:
    """Review calls an estimate counts for `seconds` of film: BLIND_CALLS_PER_MINUTE per started minute."""
    return BLIND_CALLS_PER_MINUTE * max(1, math.ceil(seconds / 60))


def _blind_flags(reply: dict) -> list:
    flags = []
    for c in reply.get("confusing", []):
        if not isinstance(c, dict):
            continue
        try:
            at = float(c.get("time_s"))
        except (TypeError, ValueError):
            at = None
        flags.append(Flag("story", "medium",
                          f"({c.get('kind', 'other')}) {c.get('what', '')} [unconfirmed: one model's watch, check it on stills]", at))
    return flags


def _blind(root, cfg, edit: Path, reviewer, dry_run: bool) -> "Path | None":
    """`check-cuts <mp4> --blind`: one paid call with a small copy of the whole file, its sound, and no context."""
    media.require_ffmpeg()
    seconds = media.clip_duration(edit)
    if seconds > BLIND_MAX_SECONDS:
        raise ProjectError(f"{edit.name} is {seconds:.0f} s long; --blind takes at most {BLIND_MAX_SECONDS} s. "
                           "Nothing was paid.")
    units = _blind_units(seconds)
    price = cfg.prices["review_call"]
    if dry_run:
        print_dry_run("check-cuts --blind", [edit.name], units, price, root=root, cfg=cfg,
                      notes=[f"rough figure: {_calls(BLIND_CALLS_PER_MINUTE)} per started minute ({seconds:.0f} s = {units}); "
                             "billing is by tokens, so the real price may be more or less"])
        return None
    if reviewer is None:
        reviewer = GeminiReviewer(load_key(root), cfg.models["review"])  # a missing key stops before any work
    with tempfile.TemporaryDirectory() as tmp:
        small = Path(tmp) / "blind.mp4"
        _run(["ffmpeg", "-v", "error", "-y", "-i", str(edit), "-map", "0:v:0", "-map", "0:a:0?",
              "-vf", "scale='if(gt(iw,ih),-2,360)':'if(gt(iw,ih),360,-2)',fps=12", "-c:v", "libx264", "-crf", "30", "-pix_fmt", "yuv420p",
              "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-movflags", "+faststart", str(small)])
        data = small.read_bytes()
    if len(data) > BLIND_MAX_BYTES:
        raise ProjectError(f"the 360p copy of {edit.name} is {len(data) / 1048576:.1f} MB; --blind takes at most "
                           f"{BLIND_MAX_BYTES // 1048576} MB. Nothing was paid. Use a shorter file.")
    usd = units * price
    report = {"file": edit.name, "seconds": round(seconds, 2), "sent_bytes": len(data)}
    notes = ["Unconfirmed: this is one model's watch with no script. Confirm each moment on stills; never a verdict."]
    flags, billed = [], False
    with spend.reserve(root, cfg, usd, edit.stem):
        try:
            reply = reviewer.review([data], _blind_prompt(seconds), BLIND_SCHEMA, video_fps=BLIND_FPS)
            billed = True
            if not isinstance(reply.get("confusing", []), list):
                raise ValueError("confusing is not a list")
            reply["model"] = cfg.models["review"]
            report["blind"] = reply
            flags = _blind_flags(reply)
            notes.append(f"Retelling: {reply.get('retelling', '')}")
            notes.append(f"Ending understood: {reply.get('ending_understood', '?')}")
        except Exception as e:  # network, quota, or a reply that is not what was asked for
            billed = billed or (isinstance(e, ReviewFailed) and e.billed)
            reason = str(e)[:200] or type(e).__name__
            report["blind_error"] = reason
            notes.append(f"blind watch failed: {reason}")
        report["tokens"] = getattr(reviewer, "last_usage", None)
        if billed:  # money first: the spend line goes in before the reports are written
            spend.record(root, "check-cuts", f"{edit.stem}_blind", usd, f"blind watch, {units} review call(s)")
    name = f"{edit.stem}_blind"
    write_report(root, f"{KIND}/{name}", "report", flags,
                 {**report, "notes": notes, "summary": f"blind watch of {edit.name} ({seconds:.0f} s)"})
    for n in notes:
        print(n)
    sent = (report.get("tokens") or {}).get("prompt_tokens")
    if sent is not None:
        print(f"tokens sent: {sent}")
    for f in flags:
        print(f"  [{f.severity}] {f.category}" + (f" at {f.at:g}s" if f.at is not None else "") + f": {f.text}")
    folder = root / "qc" / KIND / name
    print(f"saved {folder.relative_to(root).as_posix()}/")
    return folder


def _frame_count(path) -> int:
    out = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                "stream=nb_read_frames", "-of", "csv=p=0", str(path)]).decode("utf-8", errors="replace")
    try:
        return int(out.strip().splitlines()[0])
    except (ValueError, IndexError):
        raise ProjectError(f"could not count the frames of {Path(path).name}") from None


def _regions(mask, level_a, level_b) -> list:
    """Runs of True windows in `mask` (runs at most ADDED_JOIN_S apart joined) as dicts start_s, end_s, diff_db (the
    largest level_a - level_b in the run) and level_db (the largest level_a)."""
    runs = []
    for i in (int(i) for i in mask.nonzero()[0]):
        if runs and (i - runs[-1][-1]) * ADDED_WINDOW_S <= ADDED_JOIN_S + 1e-9:
            runs[-1].append(i)
        else:
            runs.append([i])
    return [{"start_s": round(r[0] * ADDED_WINDOW_S, 2), "end_s": round((r[-1] + 1) * ADDED_WINDOW_S, 2),
             "diff_db": round(float(max(level_a[i] - level_b[i] for i in r)), 1),
             "level_db": round(float(max(level_a[i] for i in r)), 1)} for r in runs]


def added_sounds(mix_audio, base_audio) -> tuple:
    """(added, lowered): the sounds `mix_audio` adds to `base_audio` and the stretches it makes quieter (see the module
    docstring), over the shorter length. The added sounds come from the residual (mix minus base, sample by sample,
    low-passed at ADDED_LOWPASS_HZ), so one laid under loud narration is found too. added: start_s, end_s, gain_db (the sound's level against the base's),
    level_db (the sound's own level). lowered: start_s, end_s, drop_db, level_db (the base's level)."""
    import numpy as np

    w = int(SR * ADDED_WINDOW_S)
    m = min(len(mix_audio), len(base_audio))
    n = m // w
    if n == 0:
        return [], []

    def levels(x):
        rms = np.sqrt((x[:n * w].reshape(n, w).astype(np.float64) ** 2).mean(axis=1))
        return 20 * np.log10(rms + 1e-9)

    mix, base = levels(mix_audio), levels(base_audio)
    diff = np.asarray(mix_audio[:m], np.float64) - np.asarray(base_audio[:m], np.float64)
    spec = np.fft.rfft(diff)
    spec[np.fft.rfftfreq(m, 1 / SR) > ADDED_LOWPASS_HZ] = 0  # the re-encode's own errors lie mostly above this
    resid = levels(np.fft.irfft(spec, m))
    added = [{"start_s": r["start_s"], "end_s": r["end_s"], "gain_db": r["diff_db"], "level_db": r["level_db"]}
             for r in _regions((resid >= ADDED_FLOOR_DB) & (mix - base >= -ADDED_NOT_QUIETER_DB), resid, base)]
    lowered = [{"start_s": r["start_s"], "end_s": r["end_s"], "drop_db": r["diff_db"], "level_db": r["level_db"]}
               for r in _regions((base - mix >= ADDED_GAIN_DB) & (base >= ADDED_DUCK_FLOOR_DB), base, mix)]
    return added, lowered


def _added_to(root, mix: Path, base: Path, dry_run: bool) -> "Path | None":
    """`check-cuts <mix> --added-to <base>`: the sounds an effects mix adds to the file it was mixed onto. Free."""
    import numpy as np

    if not base.is_file():
        raise ProjectError(f"no such file to compare with: {base.name}")
    if dry_run:
        cfg = load_config(root)
        print_dry_run("check-cuts --added-to", [f"{mix.name} against {base.name}"], 0, cfg.prices["review_call"],
                      root=root, cfg=cfg)
        print("cost US$0 (free)")
        return None
    media.require_ffmpeg()
    fm, fb = _frame_count(mix), _frame_count(base)
    if fm != fb:
        raise ProjectError(f"{mix.name} has {fm} video frames and {base.name} has {fb}: compare the effects mix with the "
                           "file it was mixed onto, before any dissolve or fade that changes the length")
    mix_audio, base_audio = decode_audio(mix), decode_audio(base)
    added, lowered = added_sounds(mix_audio, base_audio)
    name = f"{mix.stem}_added"
    folder = root / "qc" / KIND / name
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("added_*.png"):  # strips of an earlier run
        old.unlink()
    notes = []
    n_win = max(1, min(len(mix_audio), len(base_audio)) // int(SR * ADDED_WINDOW_S))
    if sum(round((a["end_s"] - a["start_s"]) / ADDED_WINDOW_S) for a in added) > n_win / 2:
        notes.append(f"{mix.name} and {base.name} differ over most of their length: the base is probably not the file "
                     "the mix was made from, so the list below is not reliable")
        print(notes[-1])
    left_out = max(0, len(added) - ADDED_LIMIT)
    if left_out:
        added = sorted(sorted(added, key=lambda a: -a["level_db"])[:ADDED_LIMIT], key=lambda a: a["start_s"])
    with tempfile.TemporaryDirectory() as tmp:
        seen = {}
        for a in added:
            t = a["start_s"]
            png = folder / f"added_{t:05.2f}.png"
            tiles = []
            for d in (-0.2, 0, 0.2):
                k = min(max(round((t + d) * FPS), 0), fm - 1)
                if k not in seen:
                    seen[k] = frame(mix, k, Path(tmp) / f"f{k}.png")
                tiles.append(label(seen[k], f"{k / FPS:.2f}s"))
            imwrite(png, np.hstack(tiles))
            a["still"] = png.relative_to(root).as_posix()
            line = (f"added sound {t:.2f}s to {a['end_s']:.2f}s: {a['level_db']:.0f} dBFS laid on {base.name} "
                    f"({a['gain_db']:+.0f} dB against it), still {a['still']}")
            notes.append(line)
            print(line)
    if left_out:
        notes.append(f"{left_out} more added sound(s) left out: at most {ADDED_LIMIT} are listed")
        print(notes[-1])
    for lo in lowered:
        line = (f"quieter {lo['start_s']:.2f}s to {lo['end_s']:.2f}s: -{lo['drop_db']:.0f} dB against {base.name} "
                "(a duck or mute; information only)")
        notes.append(line)
        print(line)
    if not added and not lowered:
        notes.append("no sound added and none lowered (a sound quieter than -36 dBFS below 4 kHz is not listed)")
        print(notes[-1])
    summary = f"{len(added)} sound(s) added by {mix.name} to {base.name}, {len(lowered)} quieter stretch(es)"
    write_report(root, f"{KIND}/{name}", "report", [],
                 {"mix": mix.name, "base": base.name, "frames": fm, "added_sounds": added, "lowered_sounds": lowered,
                  "notes": notes, "summary": summary})
    print(f"saved {folder.relative_to(root).as_posix()}/")
    return folder


def check_cuts(root, cut: Path, *, listen: bool = False, blind: bool = False, reviewer=None,
               dry_run: bool = False, added_to: "Path | None" = None) -> "Path | None":
    """Measure the picture and sound at every cut of `cut`; returns the report folder qc/cuts/<cut stem>/
    (None for a dry run). With `blind`, any mp4 is watched whole by the reviewer with no context instead
    (qc/cuts/<stem>_blind/). With `added_to` (the file the cut was mixed onto), the sounds the cut adds are listed
    instead (qc/cuts/<stem>_added/); here a relative path is taken from the film root."""
    import cv2
    import numpy as np

    root = Path(root)
    edit = Path(cut)
    if not edit.is_absolute():
        edit = root / edit
    if not edit.is_file():
        raise ProjectError(f"no such cut: {cut}")
    if added_to is not None:
        if listen or blind:
            raise ProjectError("use --added-to on its own, not with --listen or --blind")
        base = Path(added_to)
        return _added_to(root, edit, base if base.is_absolute() else root / base, dry_run)
    if blind:
        if listen:
            raise ProjectError("use --blind or --listen, not both")
        return _blind(root, load_config(root), edit, reviewer, dry_run)
    edl = edit.with_suffix(".edl.json")
    if not edl.is_file():
        raise ProjectError(f"{edit.name} was not built with story-shorts cut (no edit list)")
    cfg = load_config(root)
    if dry_run:
        print_dry_run("check-cuts --listen" if listen else "check-cuts", [edit.name], 1 if listen else 0,
                      cfg.prices["review_call"], root=root, cfg=cfg)
        return None
    media.require_ffmpeg()
    if listen and reviewer is None:
        reviewer = GeminiReviewer(load_key(root), cfg.models["review"])  # a missing key stops before any work
    try:
        edl_data = json.loads(edl.read_text(encoding="utf-8"))
        rows = edl_data["shots"]
        total = rows[-1]["start_frame"] + rows[-1]["frames"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ProjectError(f"{edl.name} is not a usable edit list; rebuild the cut with story-shorts cut") from None
    gray = decode_gray(edit)
    audio = decode_audio(edit)
    print(f"{edit.name}: {len(gray)} frames, {len(audio) / SR:.2f}s audio; the edit list has {total} frames")
    stats = look_light.frame_stats(look_light.read_small(edit))  # exact colour: these values are compared
    if len(gray) != total or len(stats) != total:
        raise ProjectError(f"{edit.name} does not match its edit list; rebuild it with story-shorts cut")
    diffs = np.abs(np.diff(gray.astype(np.int16), axis=0)).mean(axis=(1, 2))  # diffs[i] = change from frame i to i+1

    folder = root / "qc" / KIND / edit.stem
    folder.mkdir(parents=True, exist_ok=True)
    for old in [*folder.glob("scene_*.png"), *folder.glob("join_*.png")]:  # pages and joins of an earlier run
        old.unlink()
    report = {"edit": edit.name, "shots": [], "cuts": []}
    for r in rows:
        a0, a1 = r["start_frame"] * SR // FPS, (r["start_frame"] + r["frames"]) * SR // FPS
        seg = audio[a0:a1]
        report["shots"].append({**r, "level_db": round(rms_db(seg), 1), "centroid_hz": round(centroid(seg[: SR * 4]), 0)})

    pairs, notes = [], []
    spec = look_light.read_spec(root)
    light_steps = look_light.cut_steps(root, spec, rows, stats)
    medium, high = cfg.checks["light_step_medium"], cfg.checks["light_step_high"]
    look_flags = []
    alone = alone_rows(rows)
    for k, (a, b) in enumerate(zip(rows, rows[1:])):
        n = b["start_frame"]  # first frame of b
        over = b.get("dissolve_frames", 0)
        around = [diffs[k] for k in range(max(n - 13, 0), min(n + 12, len(diffs))) if abs(k - (n - 1)) > 1]
        base = max(float(np.mean(around)) if around else 1.0, 0.4)
        cut_diff = float(diffs[n - 1])
        fa = frame(edit, n - 1, folder / f"{a['id']}_last.png")
        fb = frame(edit, n + over, folder / f"{b['id']}_first.png")
        step = light_steps[k]
        same = step["same_scene"]
        entry = {"cut": step["cut"], "time": round(n / FPS, 2), "frame": n, "same_scene": same,
                 "jump": round(cut_diff / base, 1), "cut_diff": round(cut_diff, 1), "normal_diff": round(base, 2),
                 **{key: step[key] for key in ("dL", "dp95", "da", "db")},
                 "move": camera_move(fa, fb) if same and not over else None,
                 **({"dissolve_frames": over} if over else {})}
        c = n * SR // FPS
        h = SR // 2
        before, after = audio[max(c - h, 0):c], audio[c:c + h]
        steps = np.abs(np.diff(audio[max(c - SR // 20, 0):c + SR // 20]))
        click = float(np.abs(audio[c] - audio[c - 1]) / (np.median(steps) + 1e-6)) if 0 < c < len(audio) and len(steps) else 0.0
        entry.update({"level_before_db": round(rms_db(before), 1), "level_after_db": round(rms_db(after), 1),
                      "level_jump_db": round(rms_db(after) - rms_db(before), 1),
                      "tone_before_hz": int(round(centroid(before))), "tone_after_hz": int(round(centroid(after))),
                      "click": round(click, 1)})
        if same:  # a hard cut is a change of place: expected, and the colour script plans it
            planned = step["planned"]
            entry["planned_change"] = planned
            hint = look_light.tone_fix(light_steps, k, medium) if abs(entry["dL"]) >= medium else ""
            look_flags += look_light.look_light_flags(step, planned=planned, where=f"at the cut {entry['cut']}",
                                                      at=entry["time"], checks=cfg.checks, hint=hint,
                                                      between=f"{a['id']}/{b['id']}")
            chroma = math.hypot(entry["da"], entry["db"])
            if planned and (abs(entry["dL"]) >= medium or chroma >= look_light.PROVISIONAL_LOOK_CHROMA):
                notes.append(f"{entry['cut']}: dL {entry['dL']:+.1f} da {entry['da']:+.1f} db {entry['db']:+.1f} "
                             f"is planned: {planned}")
        report["cuts"].append(entry)
        pairs.append((entry, fa, fb))
        mv = entry["move"]
        mv_s = (f"scale {mv['scale_pct']:+.1f}% rot {mv['rot_deg']:+.1f} shift {mv['dx_px']:+.0f},{mv['dy_px']:+.0f}px"
                if mv else (f"(dissolve {over / FPS:.2f}s)" if over else "(hard cut)" if not same else "move: no match"))
        line = (f"{entry['cut']:<10} {entry['time']:6.2f}s {'same' if same else 'HARD'}  jump x{entry['jump']:<5} "
                f"dL {entry['dL']:+5.1f} p95 {entry['dp95']:+5.1f} da {entry['da']:+4.1f} db {entry['db']:+5.1f}  "
                f"{mv_s:<42} "
                f"sound {entry['level_before_db']:6.1f} -> {entry['level_after_db']:6.1f} dB ({entry['level_jump_db']:+5.1f}), "
                f"tone {entry['tone_before_hz']:5d} -> {entry['tone_after_hz']:5d} Hz, click x{entry['click']}")
        print(line)
        notes.append(line)

    # a cut back to a scene is measured against the last shot of that scene, whether or not it is the neighbour
    report["returns"] = []
    for j, b in enumerate(alone):
        earlier = next((a for a in reversed(alone[:j]) if a["scene"] == b["scene"]), None)
        if earlier is None or earlier is alone[j - 1]:  # a neighbour is the cut loop's job
            continue
        end = earlier["start_frame"] + earlier["frames"]
        shift = look_light.step(stats[max(end - look_light.WINDOW_FRAMES, earlier["start_frame"]):end],
                                stats[b["start_frame"]:b["start_frame"] + min(look_light.WINDOW_FRAMES, b["frames"])])
        planned = look_light.change_planned(root, spec, earlier["id"], b["id"])
        at = round(b["start_frame"] / FPS, 2)
        report["returns"].append({"from": earlier["id"], "to": b["id"], "time": at, "same_scene": True,
                                  "dL": shift["dL"], "dp95": shift["dp95"], "da": shift["da"], "db": shift["db"],
                                  "planned_change": planned})
        look_flags += look_light.look_light_flags(
            shift, planned=planned, where=f"between the end of {earlier['id']} and the start of {b['id']}", at=at,
            checks=cfg.checks, between=f"{earlier['id']}/{b['id']}")
        line = (f"{earlier['id']}>{b['id']} (back to the scene) dL {shift['dL']:+.1f} p95 {shift['dp95']:+.1f} "
                f"da {shift['da']:+.1f} db {shift['db']:+.1f}" + (f" is planned: {planned}" if planned else ""))
        notes.append(line)
        print(line)

    # contact sheets: last frame | first frame | 50/50 blend (a shift shows as a double image)
    tiles = []
    for entry, fa, fb in pairs:
        ida, idb = entry["cut"].split(">")
        note = " (outside the dissolve)" if entry.get("dissolve_frames") else ""
        row = np.hstack([label(fa, f"{ida} last{note}"), label(fb, f"{idb} first{note}"),
                         label(cv2.addWeighted(fa, 0.5, fb, 0.5, 0), "blend")])
        imwrite(folder / f"cut_{ida}_{idb}.png", row)
        tiles.append(cv2.resize(row, (row.shape[1] // 2, row.shape[0] // 2), interpolation=cv2.INTER_AREA))
    for k in range(0, len(tiles), 6):
        group = tiles[k:k + 6]
        while len(group) % 2:
            group.append(np.zeros_like(tiles[0]))
        sheet = np.vstack([np.hstack(group[i:i + 2]) for i in range(0, len(group), 2)])
        imwrite(folder / f"sheet_{k // 6 + 1}.jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])

    spans = []
    for x in edl_data.get("narration", []):
        try:
            spans.append((float(x["at_s"]), float(x["at_s"]) + float(x["dur_s"])))
        except (KeyError, TypeError, ValueError):
            pass
    onsets, left_out, left_under = sound_onsets(audio, spans)
    seen = {}  # frame number -> image: each distinct frame is extracted once
    with tempfile.TemporaryDirectory() as tmp:
        def still(k):
            k = min(max(k, 0), total - 1)
            if k not in seen:
                seen[k] = frame(edit, k, Path(tmp) / f"f{k}.png")
            return seen[k]

        def shot_at(t):
            return next((r["id"] for r in rows if r["start_frame"] <= t * FPS < r["start_frame"] + r["frames"]), rows[-1]["id"])

        def strip(t, name):
            """Three stills around the second `t`, saved as `name`; its path in the film."""
            imwrite(folder / name, np.hstack([label(still(round((t + d) * FPS)), f"{t + d:.2f}s") for d in (-0.2, 0, 0.2)]))
            return (folder / name).relative_to(root).as_posix()

        for o in onsets:
            t = o["time_s"]
            o["shot"] = shot_at(t)
            line = f"{o['shot']} {t:.2f}s sound onset +{o['rise_db']:.0f} dB rise, {o['level_db']:.0f} dBFS"
            if o["under_narration"]:
                line += ", under narration (no still; pull one if you doubt it)"
            else:
                o["still"] = strip(t, f"onset_{t:05.2f}.png")
                line += f", still {o['still']}"
            notes.append(line)
            print("  " + line)
        report["laid_sounds"] = laid_sounds(root, rows, total)
        for a in report["laid_sounds"]:
            t = a["time_s"]
            a["shot"], a["still"] = shot_at(t), strip(t, f"laid_{t:05.2f}.png")
            line = f"{a['shot']} {t:.2f}s laid sound {a['sound']}, still {a['still']}"
            notes.append(line)
            print("  " + line)
        report["scene_sheets"], sheet_notes = scene_sheets(root, alone, folder, still)
    report["join_sheets"], join_notes = join_sheets.write(root, spec, edit, alone, folder)
    for line in sheet_notes + join_notes:
        notes.append(line)
        print("  " + line)
    if left_out or left_under:
        line = (f"{left_out + left_under} more onset(s) left out ({left_out} not under narration, {left_under} under narration): "
                f"at most {ONSET_LIMIT} are listed")
        notes.append(line)
        print("  " + line)
    report["sound_onsets"] = onsets

    report["look_limits"] = {"light_step_medium": medium, "light_step_high": high,
                             "look_chroma": look_light.PROVISIONAL_LOOK_CHROMA,
                             "window_s": look_light.WINDOW_FRAMES / FPS, "provisional": True}
    flags, billed = list(look_flags), False
    if listen:
        with spend.reserve(root, cfg, cfg.prices["review_call"], edit.stem):
            try:
                heard = _listen(root, edit, rows, total, reviewer)
                billed = True
                if not isinstance(heard.get("shots", []), list):
                    raise ValueError("shots is not a list")
                heard["model"] = cfg.models["review"]
                report["listen"] = heard
                flags = flags + _listen_flags(heard)
            except Exception as e:  # network, quota, or a reply that is not what was asked for
                billed = billed or (isinstance(e, ReviewFailed) and e.billed)
                reason = str(e)[:200] or type(e).__name__
                report["listen_error"] = reason
                notes.append(f"listening failed: {reason}")
            if billed:  # money first: the spend line goes in before the reports are written
                spend.record(root, "check-cuts", edit.stem, cfg.prices["review_call"], "review call")
    extra = {**report, "notes": notes, "summary": f"{len(report['cuts'])} cuts in {edit.name}"}
    write_report(root, f"{KIND}/{edit.stem}", "report", flags, extra)
    for f in flags:
        print(f"  [{f.severity}] {f.category}: {f.text}")
    if report.get("listen_error"):
        print(f"  listening failed: {report['listen_error']}")
    print("\nshot levels:", ", ".join(f"{r['id']} {r['level_db']} dB/{r['centroid_hz']:.0f} Hz" for r in report["shots"]))
    print(f"saved {folder.relative_to(root).as_posix()}/")
    return folder


def register(sub) -> None:
    p = sub.add_parser("check-cuts", help="Check the picture and sound either side of every cut of a rough cut.")
    p.add_argument("cut", help=f"the cut to check, e.g. {folders.EDIT}/roughcut_v7.mp4")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--listen", action="store_true",
                      help="also have the reviewer listen to the soundtrack (paid, about US$0.01)")
    mode.add_argument("--blind", action="store_true",
                      help=f"any mp4, no edit list needed: a model watches it whole with sound and no script "
                           f"(paid, a rough {_calls(BLIND_CALLS_PER_MINUTE)} per started minute; at most 180 s)")
    mode.add_argument("--added-to", metavar="BASE", help="the cut is an effects mix: list the sounds it adds to BASE, "
                      "the file it was mixed onto (same frames; free, no edit list needed)")
    p.add_argument("--dry-run", action="store_true", help="say what it would check and the estimate; send nothing")


def run(args) -> int:
    root = find_root()
    cut = Path(args.cut)
    base = Path(args.added_to) if args.added_to else None
    if base is not None and not base.is_absolute():
        base = Path.cwd() / base  # like the cut: relative to the current folder
    check_cuts(root, cut if cut.is_absolute() else Path.cwd() / cut, listen=args.listen, blind=args.blind, dry_run=args.dry_run,
               added_to=base)
    return 0
