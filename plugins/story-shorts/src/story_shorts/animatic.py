"""`story-shorts animatic`: the whole film cut from free pictures, to be watched and approved as one sequence before
any paid take. Free: no model is called.

Each shot of 05_prompts/shots.json shows the best free picture it has, in film order: its driver render (a driver
shot), its clay, its start frame, its camera-only stills (the first, then the last), else a card with its id and
action. A clay or driver runs its own length, any other shot its "dur". Where a shot's "edit" picks, reorders or adds
frames ("from", "drop", "reverse", "speed", "hold_s", "pingpong_s") the picture runs on the cut's own timeline
(edit_ops), an edit-only shot on its source shot's picture, and "dissolve_s" blends it into the shot before, as the
cut does. Each picture is labelled with the shot and what it is.
Recorded narration is laid at each line's place; --narration also writes every line's words on the picture, recorded or
not (an unrecorded line lasts words / 2 a second).

Writes 07_edit/animatic/animatic_vNN.mp4, animatic_vNN.md (each shot's length, picture and declared states, and what
differs across each join) and animatic.json, and registers the `animatic` gate over animatic.json and the pictures. The
json holds nothing that changes from run to run, so running again with the same film keeps an approval."""
import json
import re
import subprocess
import tempfile
import textwrap
from pathlib import Path

from story_shorts import (approvals, clay, continuity, driver_files, edit_ops, folders, gates, look_light, media,
                          shot_fields)
from story_shorts.join_sheets import sans
from story_shorts.project import ProjectError, find_root, load_config

DIR = f"{folders.EDIT}/animatic"
MANIFEST = f"{DIR}/animatic.json"
CARD_WORDS = 40  # as much of the action as a card shows


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _free_pictures(root: Path, shot: dict, sid: str) -> list:
    """[(kind, [film-relative paths])] of the free pictures shot `sid` has, best first for its route."""
    frames = next((p for n in shot.get("frames") or [] if n != "-"
                   if (p := root / folders.FRAMES / f"{n}.png").is_file()), None)
    stills = clay.stills_paths(root, sid)
    found = {"driver": [driver_files.driver_paths(root, sid).mp4], "clay": [clay.clay_paths(root, sid).mp4],
             "start frame": [frames] if frames else [],
             "stills": [p for p in (stills.first, stills.last) if p.is_file()]}
    order = {"driver": ("driver", "clay", "start frame", "stills"), "frames": ("start frame", "stills", "clay")}
    out = []
    for kind in order.get(shot.get("route", "blender"), ("clay", "start frame", "stills")):
        if found[kind] and found[kind][0].is_file():
            out.append((kind, [_rel(root, p) for p in found[kind]]))
    return out


def _own_length(root: Path, sid: str, kind: str) -> "float | None":
    """The length of a clay or driver render, which its take is cut to; None for a still."""
    if kind == "driver":
        return driver_files.seconds(root, sid)
    if kind == "clay":
        try:
            return float(json.loads(clay.clay_paths(root, sid).json.read_text(encoding="utf-8"))["real_s"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
    return None


def _planned_s(shot: dict, sid: str) -> float:
    dur = str(shot.get("dur", ""))
    if not dur.endswith("s") or not dur[:-1].isdigit():
        raise ProjectError(f'{sid} has no "dur" in whole seconds in {folders.PROMPTS}/shots.json, such as "5s"')
    return float(dur[:-1])


def _entry(root: Path, spec: dict, raw: dict) -> dict:
    """The shot of the shots.json row `raw` as the animatic shows it."""
    sid = raw["id"]
    shot = look_light.merged(spec, sid)
    edit = raw.get("edit") or {}
    source = edit["from"]["shot"] if shot_fields.is_edit_only(raw) else sid
    kind, files = next(iter(_free_pictures(root, look_light.merged(spec, source), source)), ("card", []))
    entry = {"id": sid, "kind": kind, "files": files}
    if edit_ops.retimes(edit):  # the frames the cut would show of its take, read from the picture that stands for it
        length = 0 if edit.get("from") else _own_length(root, sid, kind) or _planned_s(shot, sid)
        row = edit_ops.planned_row(edit, length)
        if not row["frames"]:
            raise ProjectError(f'{sid}: "drop" leaves no frames')
        entry["range"] = row["range"]
        seconds = row["frames"] / media.FPS
    else:
        seconds = _own_length(root, sid, kind) or _planned_s(shot, sid)
    if timeline := {k: edit[k] for k in (*edit_ops.RETIMING, "dissolve_s") if edit.get(k) not in (None, False)}:
        entry["edit"] = timeline
    entry["seconds"] = round(max(seconds, 1 / media.FPS), 3)
    if kind == "card":
        action = re.sub(r"\{(\w+)\}", lambda m: m[1].replace("_", " ").title(), str(shot.get("action", "")))
        entry["card"] = " ".join(action.split()[:CARD_WORDS])  # a {NAME} is read as the name: the user reads the card
    for key in ("state_in", "state_out", "state_reason"):
        if key in shot:
            entry[key] = shot[key]
    return entry


def _narration(root: Path, shots: list) -> list:
    """The lines of 01_story/narration.json, each with its offset in its shot as `cut` works it out (narration_place:
    a line may be anchored to a beat of its shot, measured in its recording); [] when the film has none. `shots` are
    the animatic's entries, so that a beat of a re-timed shot is heard where its picture is."""
    from story_shorts import narration_place
    from story_shorts.narrate import NARRATION_FILE, VO_DIR, _load_narration  # lazily: the TTS imports

    if not (root / NARRATION_FILE).is_file():
        return []
    out, retimed = [], {e["id"]: e for e in shots if "range" in e}
    for x in _load_narration(root)["lines"]:
        wav = root / VO_DIR / f"{x['id']}.wav"
        offset = narration_place.offset_s(root, x, wav=wav if wav.is_file() else None, row=retimed.get(x.get("shot")))
        out.append({"id": x["id"], "shot": x.get("shot", ""), "offset_s": offset, "text": x["text"]})
    return out


def plan(root) -> dict:
    """What the animatic of the film as it is now shows: the shots in order and the narration."""
    from story_shorts import cut  # lazily: the cut's imports

    root = Path(root)
    rows = cut._shots(root)  # refuses a missing or malformed shots.json
    spec = look_light.read_spec(root)
    shots = [_entry(root, spec, r) for r in rows]
    return {"shots": shots, "narration": _narration(root, shots)}


def _dump(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def check_current(root) -> None:
    """Refuse (ProjectError) to approve an animatic that no longer shows the film: a picture it was cut from, or the
    shots, lengths or words, changed after it was made, so the user watched something else."""
    record = gates.entry(root, "animatic")
    if record is None or MANIFEST not in record["files"]:
        return  # nothing made yet: the gate says so itself
    changed = [p for p, digest in record["files"].items()
               if (Path(root) / p).is_file() and approvals._sha256(Path(root) / p) != digest]
    if changed or outdated(root):
        what = ", ".join(changed) or "the shots, their lengths or the narration"
        raise ProjectError(f"{what} changed after the animatic was made, so it no longer shows the film: run "
                           "`story-shorts animatic` again, have the user watch it, then approve it")


def outdated(root) -> bool:
    """Whether the film has changed since the animatic was made: other shots, lengths, states, words or pictures. False
    when there is no animatic."""
    try:
        made = (Path(root) / MANIFEST).read_text(encoding="utf-8")
    except OSError:
        return False
    return made != _dump(plan(root))


# ---------------------------------------------------------------- pictures

def _video(path: Path, size: tuple) -> list:
    """Every frame of `path` at 24 fps, fitted on black to `size`."""
    import numpy as np

    from story_shorts.check_cuts import _fit_tile, _run

    w, h = media.clip_size(path)
    k = min(size[0] / w, size[1] / h)
    fit = (max(2, round(w * k / 2) * 2), max(2, round(h * k / 2) * 2))
    raw = _run(media.decode_args(path, fit, filters=f"fps={media.FPS}"))
    return [_fit_tile(f, size) for f in np.frombuffer(raw, np.uint8).reshape(-1, fit[1], fit[0], 3)]


def _card(text: str, size: tuple):
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, (40, 40, 40))
    px = max(12, size[0] // 22)
    wrapped = "\n".join(textwrap.wrap(text, width=max(10, int(size[0] / (px * 0.55)))))
    ImageDraw.Draw(img).multiline_text((size[0] // 2, size[1] // 2), wrapped, font=sans(px), fill=(235, 235, 235),
                                       anchor="mm", align="center")
    return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)


def _segment(root: Path, entry: dict, size: tuple) -> list:
    """The frames of one shot, as many as its length."""
    from story_shorts.check_cuts import _fit_tile, label
    from story_shorts.review import imread

    n = max(1, round(entry["seconds"] * media.FPS))
    if entry["kind"] == "card":
        source = [_card(f"{entry['id']}: {entry['card'] or 'no picture yet'}", size)]
    elif entry["kind"] in ("driver", "clay"):
        source = _video(root / entry["files"][0], size)
    else:
        pictures = [imread(root / f) for f in entry["files"]]
        if any(p is None for p in pictures):
            raise ProjectError(f"{entry['id']}: could not read {', '.join(entry['files'])}")
        fitted = [_fit_tile(p, size) for p in pictures]
        source = [fitted[i * len(fitted) // n] for i in range(n)]  # the first still, then the last
    if "range" in entry and entry["kind"] in ("driver", "clay") and source:
        positions = edit_ops.plan(*entry["range"], entry["edit"]).positions()  # a slow-down takes the nearest frame
        source = [source[min(int(x + 0.5), len(source) - 1)] for x in positions]
    if not source:
        raise ProjectError(f"{entry['id']}: {', '.join(entry['files'])} has no frames")
    text = f"{entry['id']}  {entry['kind']}"
    return [label(source[min(i, len(source) - 1)], text) for i in range(n)]


def _overlay(frame, caption):
    """`caption` (an RGBA image of the frame's size) over a BGR `frame`."""
    import numpy as np

    top = np.asarray(caption, np.float32)
    alpha = top[:, :, 3:] / 255.0
    return (frame * (1 - alpha) + top[:, :, 2::-1] * alpha).astype(np.uint8)


def _rows(film: dict) -> list:
    """The animatic's shots placed as the cut's edit list places them: a dissolve starts a shot over the end of the one
    before it."""
    from story_shorts import cut  # lazily: the cut's imports

    rows, start = [], 0
    for entry in film["shots"]:
        row = {"id": entry["id"], "frames": max(1, round(entry["seconds"] * media.FPS)), "start_frame": start}
        if dissolve := (entry.get("edit") or {}).get("dissolve_s"):
            cut._dissolve(row, rows, dissolve)
        rows.append(row)
        start = row["start_frame"] + row["frames"]
    return rows


def _lines(root: Path, film: dict, rows: list) -> list:
    """Each narration line's place in the sequence: id, at_s, dur_s, text and its recording (None for none)."""
    from story_shorts.narrate import VO_DIR, WPS, wav_seconds

    starts = {r["id"]: r["start_frame"] / media.FPS for r in rows}
    out = []
    for line in film["narration"]:
        if line["shot"] not in starts:
            print(f"warn  narration {line['id']}: its shot {line['shot']!r} is not in {folders.PROMPTS}/shots.json")
            continue
        wav = root / VO_DIR / f"{line['id']}.wav"
        wav = wav if wav.is_file() else None
        at_s = starts[line["shot"]] + line["offset_s"]
        if at_s < 0:  # as `cut` lays it; a line placed before the first frame would not be heard at all
            print(f"warn  narration {line['id']}: would start {-at_s:.2f}s before the film; it starts with the film")
            at_s = 0.0
        out.append({"id": line["id"], "at_s": at_s, "text": line["text"],
                    "dur_s": wav_seconds(wav) if wav else len(line["text"].split()) / WPS, "wav": wav})
    return out


def _write_video(root: Path, film: dict, rows: list, out: Path, narration_text: bool) -> int:
    """Write the sequence, placed as `rows` say, to `out`; returns its frame count."""
    import numpy as np

    from story_shorts.captions import render_caption
    from story_shorts.cut import _blend, lay_narration

    aspect = load_config(root).aspect
    size = media.frame_size(aspect, "360p")
    lines = _lines(root, film, rows)
    words = [(round(x["at_s"] * media.FPS), round((x["at_s"] + x["dur_s"]) * media.FPS),
              render_caption(x["text"], size[0], size[1], aspect)) for x in lines] if narration_text else []
    total = 0
    with tempfile.TemporaryDirectory() as tmp:
        silent, sound = Path(tmp) / "video.mp4", Path(tmp) / "sound.f32"
        with tempfile.TemporaryFile() as log:
            encoder = subprocess.Popen(media.encode_args(size, media.FPS) + [str(silent)], stdin=subprocess.PIPE,
                                       stderr=log)
            try:
                held = None  # the frames a dissolve takes from the shot before
                for i, entry in enumerate(film["shots"]):  # one shot in memory at a time
                    frames = _segment(root, entry, size)
                    if rows[i].get("dissolve_frames"):
                        _blend(held, frames)
                    out_of = rows[i + 1].get("dissolve_frames", 0) if i + 1 < len(rows) else 0
                    held = frames[len(frames) - out_of:]
                    for frame in frames[:len(frames) - out_of]:
                        for first, last, caption in words:
                            if first <= total < last:
                                frame = _overlay(frame, caption)
                        encoder.stdin.write(frame.tobytes())
                        total += 1
            finally:
                encoder.stdin.close()
                encoder.wait()
            if encoder.returncode != 0:
                log.seek(0)
                raise ProjectError(f"ffmpeg failed: {log.read().decode('utf-8', 'replace').strip()[-400:]}")
        mix = np.zeros((total * media.SR // media.FPS, 2), np.float32)
        placed = [{**x, "speech": (x["at_s"], x["at_s"] + x["dur_s"])} for x in lines if x["wav"]]
        sound.write_bytes(np.clip(lay_narration(mix, placed), -1, 1).astype(np.float32).tobytes())
        media._ffmpeg(["-y", "-i", str(silent), "-f", "f32le", "-ar", str(media.SR), "-ac", "2", "-i", str(sound),
                       "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(out)])
    return total


# ---------------------------------------------------------------- the state table

def _cell(state: dict) -> str:
    return "; ".join(continuity.describe(state)).replace("|", "/") if state else ""


def _table(root: Path, film: dict, placed: list, name: str) -> str:
    rows = [f"# Animatic {name}", "", "| Shot | At | Length | Picture | At the start | At the end |",
            "|---|---|---|---|---|---|"]
    for e, at in zip(film["shots"], (r["start_frame"] / media.FPS for r in placed)):
        rows.append(f"| {e['id']} | {at:.2f}s | {e['seconds']:.2f}s | {e['kind']} | "
                    f"{_cell(continuity.state_of(e, 'state_in'))} | {_cell(continuity.state_of(e, 'state_out'))} |")
    rows += ["", "## Joins", ""]
    for j in continuity.joins(look_light.read_spec(root)):
        said = [f"{d.text} (NOT EXPLAINED)" for d in j.unexplained] + [f"{d.text} (planned)" for d in j.explained]
        if not (j.state_out and j.state_in):
            said = said or ["not checked: a state is not declared"]
        reason = j.reason if isinstance(j.reason, str) else ", ".join(f"{k}: {v}" for k, v in (j.reason or {}).items())
        said = "; ".join(said) or "nothing differs"
        rows.append(f"- {j.before}>{j.after}: {said}" + (f". {reason}" if reason else ""))
    return "\n".join(rows) + "\n"


# ---------------------------------------------------------------- the command

def build(root, *, narration_text: bool = False) -> Path:
    """Write the next animatic and its table, register the gate, and return the mp4."""
    root = Path(root)
    media.require_ffmpeg()
    film = plan(root)
    if not film["shots"]:
        raise ProjectError(f"{folders.PROMPTS}/shots.json has no shots to show")
    folder = root / DIR
    folder.mkdir(parents=True, exist_ok=True)
    n = 1
    while any((folder / f"animatic_v{n:02d}{end}").exists() for end in (".mp4", ".md")):
        n += 1
    out = folder / f"animatic_v{n:02d}.mp4"
    placed = _rows(film)  # refuses a dissolve the cut would refuse, before anything is written
    frames = _write_video(root, film, placed, out, narration_text)
    out.with_suffix(".md").write_text(_table(root, film, placed, out.stem), encoding="utf-8", newline="\n")
    (root / MANIFEST).write_text(_dump(film), encoding="utf-8", newline="\n")
    gates.register(root, "animatic", [MANIFEST, *dict.fromkeys(f for e in film["shots"] for f in e["files"])])
    cards = [e["id"] for e in film["shots"] if e["kind"] == "card"]
    print(f"saved {_rel(root, out)}: {len(film['shots'])} shots, {frames / media.FPS:.2f}s; states and joins in "
          f"{_rel(root, out.with_suffix('.md'))}")
    if cards:
        print(f"note: no picture yet for {', '.join(cards)}: shown as a card")
    for line in continuity.warnings(look_light.read_spec(root)):
        print(line)
    if gates.gate_state(root, "animatic") == "approved":
        print("animatic gate: approved (nothing it covers has changed)")
    else:
        print(f"have the user watch {_rel(root, out)} as one sequence and, after their yes, run "
              "`story-shorts approve animatic`")
    return out


def register(sub) -> None:
    text = "Cut the whole film from free pictures (driver, clay, frames, cards) to approve before the paid takes. Free."
    p = sub.add_parser("animatic", help=text)
    p.add_argument("--narration", action="store_true",
                   help="also write every narration line's words on the picture, recorded or not")


def run(args) -> int:
    build(find_root(), narration_text=args.narration)
    return 0
