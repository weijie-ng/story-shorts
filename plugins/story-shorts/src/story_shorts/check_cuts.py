"""Check every cut of an edit: the picture and the sound either side of each cut.

  story-shorts check-cuts 07_edit/roughcut_v7.mp4            local measurements only, free
  story-shorts check-cuts 07_edit/roughcut_v7.mp4 --listen   plus a reviewer listening to the soundtrack (~US$0.01)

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
Writes qc/cuts/<cut name>/: report.json, report.md, a frame pair per cut and contact sheets.
"""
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


def check_cuts(root, cut: Path, *, listen: bool = False, reviewer=None, dry_run: bool = False) -> "Path | None":
    """Measure the picture and sound at every cut of `cut`; returns the report folder qc/cuts/<cut stem>/
    (None for a dry run)."""
    import cv2
    import numpy as np

    root = Path(root)
    edit = Path(cut)
    if not edit.is_absolute():
        edit = root / edit
    if not edit.is_file():
        raise ProjectError(f"no such cut: {cut}")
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
        rows = json.loads(edl.read_text(encoding="utf-8"))["shots"]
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
    p.add_argument("--listen", action="store_true",
                   help="also have the reviewer listen to the soundtrack (paid, about US$0.01)")
    p.add_argument("--dry-run", action="store_true", help="say what it would check and the estimate; send nothing")


def run(args) -> int:
    root = find_root()
    cut = Path(args.cut)
    check_cuts(root, cut if cut.is_absolute() else Path.cwd() / cut, listen=args.listen, dry_run=args.dry_run)
    return 0
