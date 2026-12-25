"""`story-shorts export`: the rough cut to the finished film in 08_exports/.

Captions burned in (phrases of at most five words, each from the moment its words are spoken in the line's recording;
01_story/captions.json hides, moves or retimes them), an optional music bed at
MUSIC_DB ducked under the narration (with no narration the level follows what is under it; --music-db names it), and
the 2.39 letterbox when story-shorts.toml asks for it. The sound is brought to
--loudness (loudness.py). The picture stays in the cut's own colour. After the export, warnings name an unplanned light
step at or above [checks] light_step_high and black, still or silent stretches (dead_stretches.py)."""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from story_shorts import folders, look_light, media, voice_onsets
from story_shorts.captions import OVERRIDES, cues as line_cues, overrides, phrases, render_caption
from story_shorts.cut import DUCK_DB, OWN_SOUND, _tail, duck_envelope, read_audio
from story_shorts.dead_stretches import dead_stretches
from story_shorts.known_flaws import cut_flaw_lines, latest_cut, next_numbered
from story_shorts.loudness import LUFS, set_loudness
from story_shorts.media import FPS, SR, clip_duration, clip_size, has_audio, require_ffmpeg
from story_shorts.project import ProjectError, find_root, load_config

MUSIC_DB = -18.0
SEAM_S = 2.0  # a short music track repeats with a crossfade this long ...
SILENT_END = 10 ** (-50 / 20)  # ... from which its silent head and tail are taken off (both provisional)
SHORT_END_S = 5.0  # music that stops this little before the film does is not repeated (provisional)
# with no narration: the bed is at MUSIC_DB when the takes' own sound is heard (cut.OWN_SOUND) for OWN_S in all, at
# EFFECTS_DB when only laid effects are, and else keeps its own level (all provisional)
OWN_S = 1.0
EFFECTS_DB = -10.0
EXPORT_DIR = folders.EXPORTS
LETTERBOX_RATIO = 2.39


def band_height(width: int) -> int:
    """Height of the 2.39 picture band: round(width / 2.39), made even."""
    b = round(width / LETTERBOX_RATIO)
    return b + (b % 2)


def _narration_spans(cut: Path) -> list[dict]:
    edl = cut.with_suffix(".edl.json")
    if not edl.is_file():
        return []
    return json.loads(edl.read_text(encoding="utf-8")).get("narration") or []


def _spoken(root: Path, line: str, phrase_list: list, dur_s: float) -> "list | None":
    """When each phrase is spoken in the line's recording (voice_onsets), or None, with a note, when the recording is
    not there or is no longer the one the cut was built with."""
    from story_shorts.narrate import VO_DIR

    path = Path(root) / VO_DIR / f"{line}.wav"
    if not path.is_file():
        print(f"note: {VO_DIR}/{line}.wav is missing, so the captions of {line} are timed by their length")
        return None
    try:
        with wave.open(str(path)) as w:
            seconds = w.getnframes() / w.getframerate()
        if abs(seconds - dur_s) > 0.05:
            print(f"warn  {VO_DIR}/{line}.wav changed since the cut was built (run story-shorts cut again), so the "
                  f"captions of {line} are timed by their length")
            return None
        return voice_onsets.phrase_times(path, phrase_list)
    except (OSError, EOFError, wave.Error, ProjectError) as e:
        print(f"note: the captions of {line} are timed by their length: {path.name} could not be read "
              f"({str(e) or type(e).__name__})")
        return None


def _one_at_a_time(lines: list) -> list:
    """The Cues of `lines`, (line id, its Cues) in the order the lines are placed, with no two lines on top of each
    other: from where a later line's first caption starts in the same place, an earlier line's is over."""
    out = []
    for i, (line, shown) in enumerate(lines):
        ends, lost = {}, []  # {the later line: where it starts}, the phrases it leaves no time for
        for cue in shown:
            start, later = min(((c.start, other) for other, theirs in lines[i + 1:] for c in theirs
                                if (c.dx, c.dy) == (cue.dx, cue.dy)), default=(cue.end, None))
            if start >= cue.end - 0.001:
                out.append(cue)
                continue
            ends.setdefault(later, start)
            if start > cue.start + 0.001:
                out.append(cue._replace(end=start))
            else:
                lost.append(cue.text)
        for later, start in ends.items():
            print(f"warn  captions {line} and {later} would be on screen at once: {line}'s end at {start:.2f}s, where "
                  f"{later}'s start")
        if lost:
            print(f"warn  captions {line}: {', '.join(map(repr, lost))} would start after that and are not shown "
                  "(move one of the lines, then cut again)")
    return out


def caption_cues(root: Path, cut: Path) -> list:
    """The Cues of every narration line of the cut, from its EDL, 01_story/narration.json and captions.json."""
    from story_shorts.narrate import NARRATION_FILE, _load_narration, line_hash
    placed = _narration_spans(cut)
    if not placed or not (Path(root) / NARRATION_FILE).is_file():
        return []
    lines = {x["id"]: x for x in _load_narration(root)["lines"]}
    changed = overrides(root)
    for line in changed:
        if line not in lines:
            print(f"warn  {OVERRIDES}: {line} is not a line of {NARRATION_FILE}")
    out = []
    for p in sorted(placed, key=lambda p: p["at_s"]):
        if p["id"] not in lines:
            continue
        over = changed.get(p["id"], {})
        if over.get("text_sha1") and over["text_sha1"] != (now := line_hash(lines[p["id"]])):
            print(f"warn  {OVERRIDES}: {p['id']} was written for other words (its text_sha1 is stale; the line's is "
                  f"now {now}): the overrides are still applied, so check them")
        phrase_list = phrases(lines[p["id"]]["text"])
        out.append((p["id"], line_cues(phrase_list, p["at_s"], p["dur_s"],
                                       None if over.get("hide") else _spoken(root, p["id"], phrase_list, p["dur_s"]),
                                       over, p["id"])))
    return _one_at_a_time(out)


def _off_picture(image, cue, w: int, h: int, bar: int) -> bool:
    """True when the moved caption's text reaches past the frame, or into a letterbox bar of height `bar`."""
    box = image.getchannel("A").point(lambda a: 255 if a > 128 else 0).getbbox()  # the letters, not their shadow
    if box is None:
        return False
    x, y = round(cue.dx * w), round(cue.dy * h)
    return box[0] + x < 0 or box[2] + x > w or box[1] + y < bar or box[3] + y > h - bar


def _duck_envelope(n: int, spans):
    """The music's gain per sample: ducked under each (at_s, dur_s) narration span."""
    return duck_envelope(n, [(at, at + dur) for at, dur in spans])


def loop_bed(bed, n: int) -> tuple:
    """(n samples of the music `bed`, the seconds at which it starts over). A track whose sound stops at most
    SHORT_END_S, and at most a tenth of n, before n samples keeps its own ending, with silence after it. A shorter one
    loses its silent ends and repeats, each repeat crossfaded into the one before at equal power."""
    import numpy as np

    if len(bed) >= n:
        return bed[:n], []
    loud = np.nonzero(np.abs(bed).max(axis=1) >= SILENT_END)[0]
    if len(loud) and n - loud[-1] <= min(SHORT_END_S * SR, n // 10):
        return np.pad(bed, ((0, n - len(bed)), (0, 0))), []
    if len(loud) and loud[-1] - loud[0] >= SR:  # less than a second of sound is left as it is
        bed = bed[loud[0]:loud[-1] + 1]
    x = min(round(SEAM_S * SR), len(bed) // 4)
    turn = np.linspace(0, np.pi / 2, x, dtype=np.float32)[:, None]
    head = bed[:x] * np.sin(turn)
    out = np.zeros((n + len(bed), 2), np.float32)
    out[:len(bed)] = bed
    seams, at = [], len(bed) - x
    while at + x < n:
        out[at:at + x] = out[at:at + x] * np.cos(turn) + head
        out[at + x:at + len(bed)] = bed[x:]
        seams.append(at / SR)
        at += len(bed) - x
    return out[:n], seams


def _bed_db(cut: Path, sound) -> tuple:
    """(the bed's level under the cut's `sound` when no narration is laid, why). The takes' own sound is as the cut
    counted it; for an edit list without the count, what lies outside its "sfx" ranges; without an edit list, all.
    An earlier version's cut has no count, so it says to cut again where an effect may hide the takes' sound."""
    import numpy as np

    edl = cut.with_suffix(".edl.json")
    record = json.loads(edl.read_text(encoding="utf-8")) if edl.is_file() else {}
    rows = record.get("shots") or []
    laid = np.zeros(len(sound), bool)
    for r in rows:
        for x in r.get("ops", []):
            if x["op"] == "sfx":
                at = r["start_frame"] * SR // FPS + round(x["at_s"] * SR)
                laid[max(0, at):max(0, at + round((x["out_s"] - x["in_s"]) * SR))] = True
    window = SR // 10
    takes = effects = 0
    for a in range(0, len(sound), window):
        if np.sqrt(np.square(sound[a:a + window]).mean()) >= OWN_SOUND:
            if laid[a:a + window].any():
                effects += 1
            else:
                takes += 1
    if record.get("own_sound_s", takes * window / SR) >= OWN_S:  # the cut's own count, where it wrote one
        return MUSIC_DB, "the takes have sound of their own"
    if effects:
        if "own_sound_s" not in record:
            print("warn  music: an earlier version of story-shorts made this cut, so it does not say how much sound "
                  "the takes have under the laid effects; run `story-shorts cut` again, then export, or the music may "
                  "be louder than it should")
        return EFFECTS_DB, f"laid effects, and under {OWN_S:g} s of the takes' own sound"
    return 0.0, f"no laid effect heard, and under {OWN_S:g} s of the takes' own sound"


def mix_music(cut: Path, music: Path, spans, db: "float | None" = None):
    """The cut's own sound plus the music (looped or cut to length, faded out over its last second) at `db` dB, by
    default MUSIC_DB (with no narration, _bed_db), and ducked by DUCK_DB more under each narration span;
    stereo float samples at SR. Says where a
    repeated track starts over, or that a slightly short one ends before the film."""
    import numpy as np
    base = read_audio(cut)
    n = max(len(base), round(clip_duration(cut) * SR))
    mix = np.zeros((n, 2), np.float32)
    mix[:len(base)] = base[:n]
    track = read_audio(music)
    if not len(track):
        raise ProjectError(f"{music} has no audio")
    bed, seams = loop_bed(track, n)
    if seams:
        times = ", ".join(f"{t:.1f}s" for t in seams[:6]) + (f" and {len(seams) - 6} more" if len(seams) > 6 else "")
        print(f"music: {len(track) / SR:.1f}s of music for a {n / SR:.1f}s film: repeated with a crossfade at {times}; "
              "listen there")
    end = n if seams else min(n, len(track))
    if n - end >= SR // 10:  # under 0.1 s is not heard, and the two lengths would read the same
        print(f"music: {len(track) / SR:.1f}s of music for a {n / SR:.1f}s film: not repeated, so it ends before the "
              "film does; listen there")
    fade = min(end, SR)
    bed[end - fade:end] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
    if db is not None:
        level = db
        why = "as --music-db asks" + (f", and lowered {-DUCK_DB:g} dB more under each narration line" if spans else "")
    elif spans:
        level, why = MUSIC_DB, "ducked under the narration"
    else:
        level, why = _bed_db(cut, mix)
        why = f"with no narration: {why}"
    print(f"music: {f'at {level:g} dB' if level else 'at its own level'}, {why}")
    mix += bed * np.float32(10 ** (level / 20)) * _duck_envelope(n, spans)[:, None]
    return mix


def run_export(root, *, cut: Path | None = None, music: Path | None = None, captions: bool = True,
               loudness: "float | None" = LUFS, music_db: "float | None" = None) -> Path:
    """Write 08_exports/<slug>_vN.mp4 from the latest rough cut (or `cut`); returns its path. `loudness` is the LUFS
    the sound is brought to, None to leave it at its own level; `music_db` the music's level, None for the one the film
    calls for."""
    if music is None and music_db is not None:
        raise ProjectError("--music-db sets the level of the music: give --music too")
    require_ffmpeg()
    root = Path(root)
    cfg = load_config(root)
    cut = Path(cut) if cut is not None else latest_cut(root)
    if cut is None:
        raise ProjectError("no rough cut to export: run `story-shorts cut` first")
    if not cut.is_file():
        raise ProjectError(f"{cut} does not exist")
    if music is not None and not Path(music).is_file():
        raise ProjectError(f"music file {music} does not exist")
    w, h = clip_size(cut)
    cues = caption_cues(root, cut) if captions else []
    spans = [(p["at_s"], p["dur_s"]) for p in _narration_spans(cut)]
    out = next_numbered(root / EXPORT_DIR, cfg.slug)
    out.parent.mkdir(parents=True, exist_ok=True)
    letter = cfg.letterbox == "2.39" and cfg.aspect == "16:9"
    tmp = Path(tempfile.mkdtemp(prefix="export_", dir=out.parent))
    try:
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(cut)]
        tags = media.colour_tags(cut)
        bar = (h - band_height(w)) // 2 if letter else 0
        for i, cue in enumerate(cues):
            png = tmp / f"cap{i:04d}.png"
            image = render_caption(cue.text, w, h, cfg.aspect, cfg.letterbox)
            if (cue.dx or cue.dy) and _off_picture(image, cue, w, h, bar):
                print(f"warn  {OVERRIDES}: the caption {cue.text!r} is moved off the picture and is cut off")
            image.save(png)
            cmd += ["-i", str(png)]
        steps, last = [], "[0:v]"
        for i, cue in enumerate(cues):
            steps.append(f"[{i + 1}:v]{media.encode_filter(tags, 'yuva420p')}[c{i}]")  # RGB -> the film's own matrix
            steps.append(f"{last}[c{i}]overlay=x={round(cue.dx * w)}:y={round(cue.dy * h)}:"
                         f"enable='between(t,{cue.start:.3f},{cue.end:.3f})'[v{i}]")
            last = f"[v{i}]"
        if letter:
            steps.append(f"{last}drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,"
                         f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill[vout]")
            last = "[vout]"
        audio = ["-map", "0:a?", "-c:a", "copy"]
        mix = mix_music(cut, Path(music), spans, music_db) if music is not None else None
        made, said = None, []
        if loudness is not None and (mix is not None or has_audio(cut)):
            made, said = set_loudness(read_audio(cut) if mix is None else mix, loudness, tmp,
                                      music=mix is not None)
        if made:
            cmd += ["-i", str(made)]
            audio = ["-map", f"{len(cues) + 1}:a", "-c:a", "copy"]
        elif mix is not None:  # its own level, only turned down when it would clip
            peak = float(abs(mix).max())
            if peak > 10 ** (-1 / 20):
                mix *= 10 ** (-1 / 20) / peak
            raw = tmp / "sound.f32"
            raw.write_bytes(mix.tobytes())
            cmd += ["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(raw)]
            audio = ["-map", f"{len(cues) + 1}:a", "-c:a", "aac", "-b:a", "192k"]
        if steps:
            cmd += ["-filter_complex", ";".join(steps), "-map", last, "-sws_flags", media.EXACT,
                    "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"]
        else:
            cmd += ["-map", "0:v", "-c:v", "copy"]
        part = tmp / out.name  # written whole, then moved: a failure never leaves half a film at `out`
        cmd += [*audio, str(part)]  # no -shortest: it drops the last frames of a re-encoded picture
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
        if r.returncode != 0:
            raise ProjectError(f"ffmpeg failed: {_tail(r.stderr)}")
        os.replace(part, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for line in said:
        print(line)
    return out


def light_step_warnings(root, cut) -> list:
    """A warning for each cut inside one scene, with no planned change, whose light step is at or above [checks]
    light_step_high. The cut's edit list says where the cuts are; without one there is nothing to say."""
    edl = Path(cut).with_suffix(".edl.json")
    if not edl.is_file():
        return []
    try:
        rows = json.loads(edl.read_text(encoding="utf-8"))["shots"]
        if not any(a.get("scene") == b.get("scene") for a, b in zip(rows, rows[1:])):
            return []  # nothing to compare, so the cut is not decoded
        checks = load_config(root).checks
        high, medium = checks["light_step_high"], checks["light_step_medium"]
        steps = look_light.cut_steps(root, look_light.read_spec(root), rows,
                                     look_light.frame_stats(look_light.read_small(cut)))
        return [f"warn  unplanned light step of {s['dL']:+.1f} L* at {s['cut']} ({s['frame'] / FPS:.2f}s), at or above "
                f"{high:g}: {look_light.tone_fix(steps, k, medium)}, or plan the change" for k, s in enumerate(steps)
                if s["same_scene"] and s["planned"] is None and abs(s["dL"]) >= high]
    except (ValueError, KeyError, TypeError, AttributeError, ProjectError) as e:
        return [f"note: the light steps of the cut were not measured: {e}"]


def _loudness(text: str) -> "float | None":
    """The --loudness value: LUFS from -40 to -5, or None for "off"."""
    if text == "off":
        return None
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not -40 <= value <= -5:
        raise argparse.ArgumentTypeError(f"{text!r}: give a loudness from -40 to -5 LUFS, or off")
    return value


def _music_db(text: str) -> float:
    """The --music-db value: dB on the track's own level, from -60 (not heard) to 12 (for a quietly made track)."""
    try:
        value = float(text)
    except ValueError:
        value = float("nan")
    if not -60 <= value <= 12:
        raise argparse.ArgumentTypeError(f"{text!r}: give a level from -60 to 12 dB (0 is the track's own)")
    return value


def register(sub) -> None:
    p = sub.add_parser("export", help="Finish the film: captions, optional music bed and the 2.39 letterbox.")
    p.add_argument("--cut", help=f"the cut to export (default: the latest {folders.EDIT}/roughcut_vN.mp4)")
    p.add_argument("--music", help=f"a music file at {MUSIC_DB:g} dB, ducked under the narration "
                                   f"(with none and silent takes: {EFFECTS_DB:g} dB under laid effects, else its own "
                                   "level); one far shorter than the film repeats with a crossfade")
    p.add_argument("--music-db", type=_music_db, metavar="DB",
                   help="the music's level in dB on the track's own (-60 to 12), in place of the one the film calls for; "
                        f"each narration line still lowers it {-DUCK_DB:g} dB more. --loudness then levels the whole mix")
    p.add_argument("--loudness", type=_loudness, default=LUFS, metavar="LUFS|off",
                   help=f"the loudness of the finished film (default {LUFS:g}); off leaves the sound at its own level")
    p.add_argument("--no-captions", action="store_true", help="leave the captions out")


def _shown(root: Path, path: Path) -> str:
    """`path` as the film names it, or in full when it is outside the film."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def run(args) -> int:
    root = find_root()
    cut = Path(args.cut) if args.cut else latest_cut(root)
    out = run_export(root, cut=cut, music=Path(args.music) if args.music else None, captions=not args.no_captions,
                     loudness=args.loudness, music_db=args.music_db)
    print(f"saved {_shown(root, out)} (from {_shown(root, cut)})")
    for line in light_step_warnings(root, cut) + dead_stretches(cut, out, music=bool(args.music)) + cut_flaw_lines(root, cut):
        print(line)
    return 0
