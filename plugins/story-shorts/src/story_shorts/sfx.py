"""The sound effects a shot's "sfx" names as a "file" (wav, flac, mp3): what the cut and `prompts` need of one
(`entry_sound`), and where its hit is (`hit_s`)."""
from pathlib import Path

from story_shorts import edit_ops, folders
from story_shorts.media import SR
from story_shorts.project import ProjectError

OUT_DIR = f"{folders.EDIT}/sfx"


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
