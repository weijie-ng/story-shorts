"""When each phrase of a recorded line is spoken, from the recording's loudness alone (free, no model).

The envelope of the WAV gives where the speech starts and ends and where it pauses. Each boundary between phrases is
first placed by character share of the speech, then moved to a pause within SNAP_S of it; the phrases between two
such pauses share that stretch by character count. A recording with no pause, or no sound at all, is shared by
character count alone."""
import re
import wave
from pathlib import Path

from story_shorts.captions import SENTENCE_END, timed
from story_shorts.project import ProjectError

HOP_S = 0.01
SILENCE_DB = 30  # this far under the line's loud parts is silence,
FLOOR_DB = -60  # and so is anything this quiet (dB of full scale)
MIN_PAUSE_S = 0.12  # a shorter gap is a stop consonant, not a pause
SNAP_S = 0.6  # how far a boundary moves to reach a pause


def _speech(wav) -> "tuple[float, float, list[tuple[float, float]]]":
    """(start_s, end_s, pauses) of the speech in a 16-bit PCM WAV; the whole file and no pause when it is silent."""
    import numpy as np

    name = Path(wav).name
    try:
        with wave.open(str(wav)) as w:
            rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            data = w.readframes(w.getnframes())
    except (OSError, EOFError, wave.Error) as e:
        raise ProjectError(f"could not read {name}: {e}") from None
    if width != 2:
        raise ProjectError(f"{name}: expected a 16-bit WAV")
    samples = np.frombuffer(data, "<i2").reshape(-1, channels).mean(axis=1) / 32768
    hop = max(1, round(rate * HOP_S))
    blocks = len(samples) // hop
    power = np.mean(samples[:blocks * hop].reshape(blocks, hop) ** 2, axis=1)
    db = 10 * np.log10(power + 1e-12)
    heard = db[db > FLOOR_DB]
    if not heard.size:
        return 0.0, len(samples) / rate, []
    voiced = np.flatnonzero(db > max(FLOOR_DB, np.percentile(heard, 95) - SILENCE_DB))
    step = hop / rate
    pauses = [(float((a + 1) * step), float(b * step)) for a, b in zip(voiced[:-1], voiced[1:])
              if (b - a - 1) * step >= MIN_PAUSE_S - 1e-9]
    return float(voiced[0] * step), float((voiced[-1] + 1) * step), pauses


def phrase_times(wav, phrases) -> "list[tuple[float, float]]":
    """(start_s, end_s) in the recording for each of `phrases` (the line's words in order, split as captions.phrases
    splits them). At a pause the earlier phrase ends where the sound stops and the next starts where it returns."""
    phrases = list(phrases)
    if not phrases:
        return []
    start, end, pauses = _speech(wav)
    shares = [a for a, _, _ in timed(phrases, start, end - start)][1:]  # the boundaries by character share
    near = sorted((max(a - t, t - b, 0.0), i, j) for i, t in enumerate(shares) for j, (a, b) in enumerate(pauses)
                  if max(a - t, t - b, 0.0) <= SNAP_S)
    taken = {}  # boundary -> pause, the closest pairs first, both in order
    for _, i, j in near:
        if i not in taken and all((i - k) * (j - m) > 0 for k, m in taken.items()):
            taken[i] = j
    out, low, first = [], start, 0
    for i, j in [*sorted(taken.items()), (len(phrases) - 1, None)]:
        high = end if j is None else pauses[j][0]
        out += [(round(a, 3), round(b, 3)) for a, b, _ in timed(phrases[first:i + 1], low, high - low)]
        if j is not None:
            low, first = pauses[j][1], i + 1
    return out


def bare(word: str) -> str:
    """`word` as it is compared: no punctuation, no case."""
    return re.sub(r"[^\w']", "", word.replace("’", "'")).strip("'").casefold()


def word_index(text: str, word: str) -> int:
    """Where `word` (its first occurrence, case and punctuation ignored) is among the words of the line `text`;
    ProjectError when the line does not have it."""
    said = [bare(w) for w in text.split()]
    want = bare(word)
    if not want or want not in said:
        raise ProjectError(f"{word!r} is not a word of the line {text!r}")
    return said.index(want)


def word_onset(wav, text: str, word: str) -> float:
    """The second in the recording at which `word` (its first occurrence in the line `text`, case and punctuation
    ignored) begins: its clause is found as in phrase_times, the word by character share within the clause.
    ProjectError when the line does not have the word."""
    words = text.split()
    at = word_index(text, word)
    clauses = [[]]
    for w in words:  # pauses fall at punctuation, so the clauses are what the envelope can find
        clauses[-1].append(w)
        if SENTENCE_END.search(w):
            clauses.append([])
    clauses = [c for c in clauses if c]
    for clause, (start, end) in zip(clauses, phrase_times(wav, [" ".join(c) for c in clauses])):
        if at < len(clause):
            return round(timed(clause, start, end - start)[at][0], 3)
        at -= len(clause)
