"""`story-shorts sfx`: a sound effect made from words by a local ComfyUI (Stable Audio 3 small SFX), free, and what the
cut needs of a sound file that a shot's "sfx" names (`entry_sound`, `hit_s`).

A take is cut to exactly the length asked, with a short fade at the end, and brought to PEAK_DBFS so that "gain_db"
means the same for every sound. It is written as 48 kHz stereo 16 bit WAV, which is what the cut mixes, so none of the
generator's tags come with it, under a new number and never over a file; the .json beside it holds what makes it again.
Only the command needs a ComfyUI: a file of the user's own (wav, flac, mp3) is laid the same way."""
import math
import random
import re
import wave
from itertools import count
from pathlib import Path

from story_shorts import comfy, edit_ops, folders, media, records
from story_shorts.media import SR
from story_shorts.project import ProjectError, _slugify, find_root

OUT_DIR = f"{folders.EDIT}/sfx"
PEAK_DBFS = -6.0  # every take's loudest sample: room for the shot's own sound and narration under it
QUIET_DBFS = -45.0  # a take that comes back below this is noise more than a sound: it is kept as it came
FADE_S = 0.02  # at the end, so that the cut to length does not click
MIN_S, MAX_S = 0.1, 120  # the longest the model was tried with
MODEL_MIN_S = 1.0  # the shortest ComfyUI's latent takes; a shorter sound is cut from it
TAKES = 3  # a take costs seconds and nothing else, and they differ a lot
TRACK = "TrackType: SFX"  # the model's prompt guide: it says which kind of sound is asked for
STAYS = "stays in that ComfyUI's history and temp folder"  # for comfy.destination


def hit_s(samples, rate: int = SR) -> float:
    """The second of `samples` (mono, or (n, channels)) at which the loudest onset starts: the biggest jump in level
    over the 50 ms before it, such as a door's slam rather than the creak before it or the ring after it. 0 for
    silence. check-cuts' sound_onsets does not serve: it lists no onset in the first 0.25 s, where a hit often is."""
    import numpy as np

    mono = np.abs(np.asarray(samples, np.float64))
    if mono.ndim == 2:
        mono = mono.max(axis=1)
    if not mono.any():
        return 0.0
    hop, win = rate // 1000, rate // 100  # a 10 ms window, every 1 ms
    power = np.concatenate([[0.0], np.cumsum(mono ** 2)])
    starts = np.arange(0, len(mono), hop)
    level = np.sqrt(np.maximum(power[np.minimum(starts + win, len(mono))] - power[starts], 0) / win)
    before = np.zeros_like(level)  # the loudest window of the 50 ms that end where each window starts
    for lag in range(win // hop, 6 * win // hop + 1):
        before[lag:] = np.maximum(before[lag:], level[:-lag])
    at = int(starts[np.argmax(level - before)])
    near = mono[at:at + 3 * win]  # the window reaches the jump up to 10 ms early: find the jump itself
    return float((at + np.argmax(near >= near.max() / 2)) / rate)


def entry_sound(root, where: str, entry: dict) -> dict:
    """What the edit list records of the "sfx" `entry` that names a "file": its path in the film, the range of it that
    plays and the second of the shot at which that range's loudest onset then falls. ProjectError, starting with
    `where`, for a file that is missing, outside the film, without sound or shorter than the range."""
    from story_shorts.cut import read_audio  # lazily: the cut imports this module

    root = Path(root).resolve()
    path = (root / entry["file"]).resolve()
    shown = f'{where}: "sfx" file {entry["file"]}'
    if not path.is_relative_to(root):
        raise ProjectError(f"{shown} is not inside the film folder; copy it into {OUT_DIR}/")
    if not path.is_file():
        raise ProjectError(f"{shown} does not exist")
    try:
        samples = read_audio(path)
    except ProjectError as e:
        raise ProjectError(f"{shown} is not a sound ffmpeg can read ({e})") from None
    if not samples.any():
        raise ProjectError(f"{shown} has no sound")
    length = len(samples) / SR
    in_s, out_s = entry.get("in_s") or 0, entry.get("out_s")
    if in_s >= length:
        raise ProjectError(f"{shown} starts at {in_s:g}s, past its end ({length:.2f}s)")
    if out_s is None:
        out_s = round(length, 6)  # to the sample
    elif out_s > length + 1e-3:
        raise ProjectError(f"{shown} goes to {out_s:g}s, past its end ({length:.2f}s)")
    hit = entry["at_s"] + hit_s(samples[round(in_s * SR):round(out_s * SR)])
    return {"file": path.relative_to(root).as_posix(), "in_s": in_s, "out_s": out_s, "hit_at_s": round(hit, 3)}


def check_files(root, shots: list, name: str) -> None:
    """Refuse a "sfx" entry of one of the `shots` of shots.json (`name`) that names a "file" the cut could not lay, so
    that `prompts` says it before there is a cut. Entries that name a take are the cut's to check."""
    for shot in shots:
        edit = shot.get("edit")
        entries = edit.get("sfx") if isinstance(edit, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and entry.get("file") is not None:
                where = f"{name}: {shot['id']}"
                edit_ops.check_sfx(entry, where)
                entry_sound(root, where, entry)


def _take(data: bytes, seconds: float) -> tuple:
    """(samples, hit_s, note): ComfyUI's sound `data` cut to `seconds`, faded at the end and brought to PEAK_DBFS;
    `note` says why it was not, else ""."""
    import numpy as np

    try:
        raw = media.capture(["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"],
                            data)
    except ProjectError as e:
        raise ProjectError(f"ComfyUI returned something that is not a sound ({e})") from None
    made = np.frombuffer(raw, np.float32).reshape(-1, 2)
    x = np.zeros((round(seconds * SR), 2), np.float32)
    x[:len(made)] = made[:len(x)]  # ComfyUI's sound is a little longer than asked
    fade = min(len(x), round(FADE_S * SR))
    x[len(x) - fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
    peak = float(np.abs(x).max())
    db = 20 * math.log10(peak) if peak else -math.inf
    note = ""
    if db < QUIET_DBFS:
        note = (f"near silent (peak {db:.0f} dBFS), so it is kept as it came, not raised: try other words or another "
                "--seed")
    else:
        x *= 10 ** (PEAK_DBFS / 20) / peak
    return x, hit_s(x), note


def _save(folder: Path, name: str, samples) -> Path:
    """Write the take as the next <name>_v<N>.wav. The file is created exclusively, so two runs never share a number."""
    import numpy as np

    folder.mkdir(parents=True, exist_ok=True)
    used = [int(m.group(1)) for f in folder.iterdir() if (m := re.fullmatch(rf"{re.escape(name)}_v(\d+)\..+", f.name))]
    pcm = np.clip(np.rint(samples * 32768), -32768, 32767).astype("<i2")
    for n in count(max(used, default=0) + 1):
        path = folder / f"{name}_v{n}.wav"
        try:
            with open(path, "xb") as fh, wave.open(fh, "wb") as out:
                out.setnchannels(2)
                out.setsampwidth(2)
                out.setframerate(SR)
                out.writeframes(pcm.tobytes())
            return path
        except FileExistsError:
            continue


def make(root, words: str, seconds: float, *, name: str = None, takes: int = TAKES, seed: int = None,
         dry_run: bool = False) -> list:
    """Make `takes` sounds of `words` in 07_edit/sfx/; returns their paths."""
    root = Path(root)
    words = " ".join((words or "").split())
    if not words:
        raise ProjectError('say what is heard, such as "a wooden door closing softly"')
    if not MIN_S <= seconds <= MAX_S:
        raise ProjectError(f"--seconds must be from {MIN_S:g} to {MAX_S:g}")
    if takes < 1:
        raise ProjectError("--takes must be 1 or more")
    if seed is None:
        seed = random.randrange(1, 1_000_000)
    elif seed < 0:
        raise ProjectError("--seed must be 0 or more")
    name = name or "-".join(_slugify(words).split("-")[:4])[:40]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise ProjectError(f"--name goes into a file name: letters, digits, - and _ (not {name!r})")
    media.require_ffmpeg()
    prompt = f"{TRACK}, {words}"
    client, graph, why = comfy.ready(root, "sfx")
    to = f", to {comfy.destination(client.url, STAYS)}" if client else ""
    seeds = f"seed {seed}" if takes == 1 else f"seeds {seed} to {seed + takes - 1}"
    print(f"{OUT_DIR}/{name}: {takes} take(s) of {seconds:g} s, {seeds}{to}", flush=True)  # the wait may be long
    if dry_run:
        print(f"prompt: {prompt}")
        print("local ComfyUI: ready" if client else f"local ComfyUI: not usable ({why or 'turned off'})")
        print("dry run: nothing sent")
        return []
    if client is None:
        raise ProjectError(f"sfx needs a local ComfyUI with Stable Audio 3 Small SFX: {why or 'turned off'}. Without "
                           f'it, put a sound file (wav, flac or mp3) in {OUT_DIR}/ and name it as "file" in the '
                           'shot\'s "sfx"')
    graph["3"]["inputs"]["text"] = prompt
    graph["5"]["inputs"]["seconds"] = max(seconds, MODEL_MIN_S)
    made = []
    for n in range(seed, seed + takes):
        graph["6"]["inputs"]["seed"] = n
        samples, hit, note = _take(client.fetch(client.run(graph, "8")[0]), seconds)
        path = _save(root / OUT_DIR, name, samples)
        records.write_json(path.with_suffix(".json"), {
            "words": words, "prompt": prompt, "seconds": seconds, "seed": n,
            "model": graph["1"]["inputs"]["ckpt_name"], "hit_s": round(hit, 3)})
        made.append(path)
        print(f"saved {OUT_DIR}/{path.name}: {seconds:g} s, hit at {hit:.3f} s, seed {n}", flush=True)
        if note:
            print(f"warn  {path.name}: {note}", flush=True)
    entry = f'{{"file": "{OUT_DIR}/{made[0].name}", "at_s": T}}'
    print(f'lay one in a shot\'s "edit": {{"sfx": [{entry}]}}, where T is the second of the shot for the hit, less the '
          "file's hit second")
    return made


def register(sub) -> None:
    p = sub.add_parser("sfx", help=f"Make a sound effect from words with a local ComfyUI (free), into {OUT_DIR}/.")
    p.add_argument("words", help='what is heard, such as "a wooden door closing softly"')
    p.add_argument("--seconds", type=float, required=True, help=f"its exact length, {MIN_S:g} to {MAX_S:g}")
    p.add_argument("--name", help="the files' name (default: the first words)")
    p.add_argument("--takes", type=int, default=TAKES, help=f"how many sounds (default {TAKES})")
    p.add_argument("--seed", type=int, help="the first take's seed; the next takes count up from it (default: random)")
    p.add_argument("--dry-run", action="store_true", help="print what would be sent; send and write nothing")


def run(args) -> int:
    make(find_root(), args.words, args.seconds, name=args.name, takes=args.takes, seed=args.seed,
         dry_run=args.dry_run)
    return 0
