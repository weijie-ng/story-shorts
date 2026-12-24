"""The export's sound at a stated loudness: a measured gain and a true-peak limiter, measured again after encoding.

One gain over the whole film keeps its own balance, and the limiter holds only the peaks that gain pushes past the
ceiling. ffmpeg's loudnorm is not used: when a peak is in the way it changes the gain over time. The limits are
provisional: one film's cuts and made-up sounds."""
import re
import subprocess
from pathlib import Path

from story_shorts import media
from story_shorts.media import SR
from story_shorts.project import ProjectError

LUFS = -14.0  # what streaming platforms play at
TOLERANCE_LU = 0.5
MAX_BOOST_DB = 15.0  # a nearly silent film is not blown up into noise
TRUE_PEAK_DB = -1.0  # dBTP the encoded sound stays under
CEILING_DB = -1.5  # where the limiter holds, leaving the encoder room
SILENT_LUFS = -69.0  # ebur128 reads -70 for what it cannot measure
LIMIT_WARN_DB = 6.0  # past this the limiter can be heard at work
MAX_LIMIT_DB = 10.0  # the most it is asked to take off: a film of a few loud moments is left short of the target
_LAG = 960  # the limiter's 5 ms look-ahead at 192 kHz, padded on and trimmed off so the sound stays with the picture


def measure(source: list) -> tuple:
    """(integrated loudness in LUFS, true peak in dBTP) of the sound that ffmpeg reads with the input args `source`."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *source, "-vn", "-af",
                        "ebur128=peak=true:framelog=verbose", "-f", "null", "-"],
                       stdin=subprocess.DEVNULL, capture_output=True)
    summary = r.stderr.decode("utf-8", "replace").rpartition("Summary:")[2]
    lufs, peak = (re.search(rf"\b{key}:\s+(-?inf|nan|-?[\d.]+)", summary) for key in ("I", "Peak"))
    if r.returncode != 0 or not lufs or not peak:
        raise ProjectError(f"ffmpeg could not measure the loudness: {media.stderr_tail(r.stderr)}")
    return float(lufs.group(1)), float(peak.group(1))


def _encode(raw: list, gain: float, ceiling: float, out: Path) -> None:
    limiter = f"alimiter=limit={10 ** (ceiling / 20):.6f}:attack=5:release=60:level=false"  # level: no auto-gain
    media.capture(["ffmpeg", "-v", "error", "-y", *raw, "-af",
                   f"volume={gain:.2f}dB,aresample=192000,apad=pad_len={_LAG},{limiter},"  # 192 kHz: true peaks
                   f"atrim=start_sample={_LAG},asetpts=PTS-STARTPTS,aresample={SR}",
                   "-c:a", "aac", "-b:a", "192k", str(out)])


def set_loudness(sound, target: float, tmp: Path, music: bool = False) -> tuple:
    """(the .m4a in `tmp` of `sound`, (n, 2) float samples at SR, brought to `target` LUFS; the lines that say what was
    done). `music` says a track is in it already. The file is None for a silent sound, which is left as it is."""
    import numpy as np

    pcm, out = Path(tmp) / "loudness.f32", Path(tmp) / "loudness.m4a"
    pcm.write_bytes(sound.astype(np.float32).tobytes())
    raw = ["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(pcm)]
    before, peak = measure(raw)
    if before <= SILENT_LUFS:
        return None, ["note: the sound is silent, so its loudness was left as it is"]

    def most(ceiling):
        return min(MAX_BOOST_DB, ceiling - peak + MAX_LIMIT_DB)

    gain, ceiling = min(target - before, most(CEILING_DB)), CEILING_DB
    for attempt in range(3):
        _encode(raw, gain, ceiling, out)
        after, true_peak = measure(["-i", str(out)])
        over, short = true_peak - TRUE_PEAK_DB, target - after
        lower = ceiling - (over + 0.1 if over > 0 else 0)
        louder = min(gain + short, most(lower))
        # short of the target because of the limiter: more gain only feeds it, so none is added past what is heard
        louder = min(louder, max(gain, lower - peak + LIMIT_WARN_DB))
        if attempt == 2 or (over <= 0 and (abs(short) <= TOLERANCE_LU or louder == gain)):
            break
        gain, ceiling = louder, lower

    at = int(np.abs(sound).max(axis=1).argmax()) / SR
    limited = max(0.0, peak + gain - ceiling)
    said = f"sound: {before:.1f} -> {after:.1f} LUFS ({gain:+.1f} dB), true peak {true_peak:.1f} dBTP"
    if limited >= 0.1:
        said += f"; the limiter took up to {limited:.1f} dB off the loudest moment ({at:.2f}s)"
    lines = [said]
    if limited > LIMIT_WARN_DB:
        lines.append(f"warn  sound: the limiter takes a lot off ({limited:.1f} dB): listen at {at:.2f}s, or ask for a "
                     "lower --loudness")
    if target - after > TOLERANCE_LU:
        if gain >= MAX_BOOST_DB:
            add = "narration" if music else "narration or music"
            why = (f"the largest boost is +{MAX_BOOST_DB:g} dB, so the film is very quiet: add {add}, or use "
                   "--loudness off")
        elif limited > MAX_LIMIT_DB - 0.05:  # the gain was capped by what the limiter may be asked to take
            why = f"its peaks leave no more room (the limiter takes at most {MAX_LIMIT_DB:g} dB off them)"
        else:
            why = (f"its peaks leave no more room: the limiter already takes {limited:.1f} dB off them, and more gain "
                   "would only be taken off again")
        lines.append(f"warn  sound: {after:.1f} LUFS, short of {target:g}: {why}")
    if true_peak > TRUE_PEAK_DB:
        lines.append(f"warn  sound: true peak {true_peak:.1f} dBTP is over {TRUE_PEAK_DB:g}: listen for distortion")
    return out, lines
