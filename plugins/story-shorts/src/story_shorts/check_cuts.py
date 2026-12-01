"""Check every cut of an edit: the picture and the sound either side of each cut.

  story-shorts check-cuts 07_edit/roughcut_v7.mp4            local measurements only, free
  story-shorts check-cuts 07_edit/roughcut_v7.mp4 --listen   plus a reviewer listening to the soundtrack (~US$0.01)
  story-shorts check-cuts 08_exports/film_v3.mp4 --blind     any mp4: a model watches it with sound and no script (~US$0.01 a minute)

The cut must have been built with `story-shorts cut`: its edit list (<name>.edl.json, next to the
cut) gives the exact frame of every cut.

Picture, per cut (the last frame shown of shot A against the first frame of shot B):
  jump    the picture change at the cut, as a multiple of the normal frame-to-frame change
          around it. A chained cut should be close to 1; a hard cut is far above it.
  shift   for cuts inside a scene: the camera move between the two frames, from matched
          features (scale %, rotation, x/y shift in pixels of the frame).
  colour  the change in brightness (L*) and colour (a* green-red, b* blue-yellow) of the
          whole frame, CIELAB, 0-100 scale for L*.
Sound, per cut (the half second either side):
  level   loudness before and after (dBFS RMS) and the jump between them
  tone    spectral centroid before and after (Hz): a jump means the sound changes character
  click   the biggest sample-to-sample step at the cut against the median step near it
Sound onsets, over the whole cut (a free list, never a flag): every 20 ms window at -40 dBFS or louder that is
12 dB or more above the loudest window of the 0.25 s before it, at least 0.25 s apart, at most 16 (the strongest; those not under narration are picked first).
The first 0.25 s of the cut has no history and never lists one. Each onset not under narration gets a strip of
three stills (0.2 s before, at, 0.2 s after) for the reviewer to find the action that makes the sound; an onset under
narration is a note line only. The 12 dB and -40 dBFS come from synthetic tests, not from real film sound.
Writes qc/cuts/<cut name>/: report.json, report.md, a frame pair per cut and contact sheets.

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
from pathlib import Path

from story_shorts import folders, media, spend
from story_shorts.media import FPS, SR
from story_shorts.project import ProjectError, find_root, load_config, load_key
from story_shorts.review import Flag, GeminiReviewer, ReviewFailed, imread, imwrite, print_dry_run, write_report

KIND = "cuts"
ONSET_WINDOW_S = 0.02    # RMS window of the onset list
ONSET_HISTORY_S = 0.25   # a window is compared with the loudest one in this much time before it
ONSET_RISE_DB = 12.0     # ... and must be this far above it (from synthetic tests only; untested on real sound)
ONSET_FLOOR_DB = -40.0   # ... and be at least this loud (dBFS; from synthetic tests only)
ONSET_GAP_S = 0.25       # at least this far apart; the stronger one is kept
ONSET_LIMIT = 16         # the strongest this many are listed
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


def lab_mean(img):
    import cv2
    import numpy as np

    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    return lab[..., 0].mean() * 100 / 255, lab[..., 1].mean() - 128, lab[..., 2].mean() - 128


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
    k = out.shape[0] / 640  # the bar and the text were sized for a 640 px high frame
    cv2.rectangle(out, (0, 0), (out.shape[1], round(26 * k)), (0, 0, 0), -1)
    cv2.putText(out, text, (round(6 * k), round(19 * k)), cv2.FONT_HERSHEY_SIMPLEX, 0.55 * k, (255, 255, 255),
                max(1, round(k)), cv2.LINE_AA)
    return out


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


def _blind_units(seconds: float) -> int:
    return max(1, math.ceil(seconds / 60))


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
                      notes=[f"rough figure: one review call per started minute ({seconds:.0f} s = {units}); "
                             "video may cost more or less"])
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
            reply = reviewer.review([data], _blind_prompt(seconds), BLIND_SCHEMA)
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
        if billed:  # money first: the spend line goes in before the reports are written
            spend.record(root, "check-cuts", f"{edit.stem}_blind", usd, f"blind watch, {units} review call(s)")
    name = f"{edit.stem}_blind"
    write_report(root, f"{KIND}/{name}", "report", flags,
                 {**report, "notes": notes, "summary": f"blind watch of {edit.name} ({seconds:.0f} s)"})
    for n in notes:
        print(n)
    for f in flags:
        print(f"  [{f.severity}] {f.category}" + (f" at {f.at:g}s" if f.at is not None else "") + f": {f.text}")
    folder = root / "qc" / KIND / name
    print(f"saved {folder.relative_to(root).as_posix()}/")
    return folder


def check_cuts(root, cut: Path, *, listen: bool = False, blind: bool = False, reviewer=None,
               dry_run: bool = False) -> "Path | None":
    """Measure the picture and sound at every cut of `cut`; returns the report folder qc/cuts/<cut stem>/
    (None for a dry run). With `blind`, any mp4 is watched whole by the reviewer with no context instead
    (qc/cuts/<stem>_blind/)."""
    import cv2
    import numpy as np

    root = Path(root)
    edit = Path(cut)
    if not edit.is_absolute():
        edit = root / edit
    if not edit.is_file():
        raise ProjectError(f"no such cut: {cut}")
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
    if len(gray) != total:
        raise ProjectError(f"{edit.name} does not match its edit list; rebuild it with story-shorts cut")
    diffs = np.abs(np.diff(gray.astype(np.int16), axis=0)).mean(axis=(1, 2))  # diffs[i] = change from frame i to i+1

    folder = root / "qc" / KIND / edit.stem
    folder.mkdir(parents=True, exist_ok=True)
    report = {"edit": edit.name, "shots": [], "cuts": []}
    for r in rows:
        a0, a1 = r["start_frame"] * SR // FPS, (r["start_frame"] + r["frames"]) * SR // FPS
        seg = audio[a0:a1]
        report["shots"].append({**r, "level_db": round(rms_db(seg), 1), "centroid_hz": round(centroid(seg[: SR * 4]), 0)})

    pairs, notes = [], []
    for a, b in zip(rows, rows[1:]):
        n = b["start_frame"]  # first frame of b
        around = [diffs[k] for k in range(max(n - 13, 0), min(n + 12, len(diffs))) if abs(k - (n - 1)) > 1]
        base = max(float(np.mean(around)) if around else 1.0, 0.4)
        cut_diff = float(diffs[n - 1])
        fa = frame(edit, n - 1, folder / f"{a['id']}_last.png")
        fb = frame(edit, n, folder / f"{b['id']}_first.png")
        la, lb = lab_mean(fa), lab_mean(fb)
        same = a["scene"] == b["scene"]
        entry = {"cut": f"{a['id']}>{b['id']}", "time": round(n / FPS, 2), "frame": n, "same_scene": same,
                 "jump": round(cut_diff / base, 1), "cut_diff": round(cut_diff, 1), "normal_diff": round(base, 2),
                 "dL": round(float(lb[0] - la[0]), 1), "da": round(float(lb[1] - la[1]), 1),
                 "db": round(float(lb[2] - la[2]), 1),
                 "move": camera_move(fa, fb) if same else None}
        c = n * SR // FPS
        h = SR // 2
        before, after = audio[max(c - h, 0):c], audio[c:c + h]
        steps = np.abs(np.diff(audio[max(c - SR // 20, 0):c + SR // 20]))
        click = float(np.abs(audio[c] - audio[c - 1]) / (np.median(steps) + 1e-6)) if 0 < c < len(audio) and len(steps) else 0.0
        entry.update({"level_before_db": round(rms_db(before), 1), "level_after_db": round(rms_db(after), 1),
                      "level_jump_db": round(rms_db(after) - rms_db(before), 1),
                      "tone_before_hz": int(round(centroid(before))), "tone_after_hz": int(round(centroid(after))),
                      "click": round(click, 1)})
        report["cuts"].append(entry)
        pairs.append((entry, fa, fb))
        mv = entry["move"]
        mv_s = (f"scale {mv['scale_pct']:+.1f}% rot {mv['rot_deg']:+.1f} shift {mv['dx_px']:+.0f},{mv['dy_px']:+.0f}px"
                if mv else ("(hard cut)" if not same else "move: no match"))
        line = (f"{entry['cut']:<10} {entry['time']:6.2f}s {'same' if same else 'HARD'}  jump x{entry['jump']:<5} "
                f"dL {entry['dL']:+5.1f} da {entry['da']:+4.1f} db {entry['db']:+5.1f}  {mv_s:<42} "
                f"sound {entry['level_before_db']:6.1f} -> {entry['level_after_db']:6.1f} dB ({entry['level_jump_db']:+5.1f}), "
                f"tone {entry['tone_before_hz']:5d} -> {entry['tone_after_hz']:5d} Hz, click x{entry['click']}")
        print(line)
        notes.append(line)

    # contact sheets: last frame | first frame | 50/50 blend (a shift shows as a double image)
    tiles = []
    for entry, fa, fb in pairs:
        ida, idb = entry["cut"].split(">")
        row = np.hstack([label(fa, f"{ida} last"), label(fb, f"{idb} first"), label(cv2.addWeighted(fa, 0.5, fb, 0.5, 0), "blend")])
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

        for o in onsets:
            t = o["time_s"]
            o["shot"] = next((r["id"] for r in rows if r["start_frame"] <= t * FPS < r["start_frame"] + r["frames"]), rows[-1]["id"])
            line = f"{o['shot']} {t:.2f}s sound onset +{o['rise_db']:.0f} dB rise, {o['level_db']:.0f} dBFS"
            if o["under_narration"]:
                line += ", under narration (no still; pull one if you doubt it)"
            else:
                name = f"onset_{t:05.2f}.png"
                imwrite(folder / name, np.hstack([label(still(round((t + d) * FPS)), f"{t + d:.2f}s") for d in (-0.2, 0, 0.2)]))
                o["still"] = (folder / name).relative_to(root).as_posix()
                line += f", still {o['still']}"
            notes.append(line)
            print("  " + line)
    if left_out or left_under:
        line = (f"{left_out + left_under} more onset(s) left out ({left_out} not under narration, {left_under} under narration): "
                f"at most {ONSET_LIMIT} are listed")
        notes.append(line)
        print("  " + line)
    report["sound_onsets"] = onsets

    flags, billed = [], False
    if listen:
        with spend.reserve(root, cfg, cfg.prices["review_call"], edit.stem):
            try:
                heard = _listen(root, edit, rows, total, reviewer)
                billed = True
                if not isinstance(heard.get("shots", []), list):
                    raise ValueError("shots is not a list")
                heard["model"] = cfg.models["review"]
                report["listen"] = heard
                flags = _listen_flags(heard)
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
                      help="any mp4, no edit list needed: a model watches it whole with sound and no script "
                           "(paid, about US$0.01 a minute; at most 180 s)")
    p.add_argument("--dry-run", action="store_true", help="say what it would check and the estimate; send nothing")


def run(args) -> int:
    root = find_root()
    cut = Path(args.cut)
    check_cuts(root, cut if cut.is_absolute() else Path.cwd() / cut, listen=args.listen, blind=args.blind, dry_run=args.dry_run)
    return 0
