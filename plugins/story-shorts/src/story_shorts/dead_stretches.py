"""Black, still and silent stretches of a finished export, as warnings with their time and shot.

The picture is read from the cut (no captions or letterbox, and its frames are the edit list's), the sound from the
export. What the edit list shows was meant (a hold, a muted or ducked shot, a reverse) is not reported, nor what a film
does on purpose: a dip to black, a fade, a dim shot, a title or last picture that stays (silent or not,
behind a fade or black too). A false alarm costs more
than a miss. The limits are provisional: one film's cuts and made-up clips."""
import json
from pathlib import Path

from story_shorts import look_light
from story_shorts.cut import read_audio, shot_gain
from story_shorts.media import FPS, SR
from story_shorts.project import ProjectError

BLACK_LUMA = 8  # a frame is black when 99% of it is darker than this (grey, 0-255); a dim night shot is not
BLACK_FRAMES = 18  # 0.75 s: a dip to black shows less black than this
FADE_FRAMES = 3 * FPS  # black at the very start or end of the film is a fade, unless it lasts longer than this
STILL_DIFF = 3.0  # still: no 8x8 block has moved this far (mean grey levels) from the stretch's first picture
STILL_FRAMES = 2 * FPS
# A fade is judged on the cut's own luma (BT.709 weights, in B G R order). The usual grey weighs a colour that clips
# differently at full and at dimmed brightness, so a saturated card did not match itself faded
LUMA = (0.0722, 0.7152, 0.2126)
# a fade of a still card matches it dimmed: all but the worst 2% of the blocks within STILL_DIFF (a saturated or finely
# detailed card encodes unevenly), and none past FADE_DIFF, which something moving in even one block is
FADE_DIFF = 4 * STILL_DIFF
DARK_LUMA = 40  # a frame whose 99th percentile is under this is too dark to call still
SILENT_PEAK = 10 ** (-60 / 20)
SILENT_S = 1.0


def _stretches(flags: list) -> list:
    """(first, end) of each run of true `flags`."""
    out, first = [], None
    for i, flag in enumerate([*flags, False]):
        if flag and first is None:
            first = i
        elif not flag and first is not None:
            out.append((first, i))
            first = None
    return out


def _picture(frames, held: set) -> tuple:
    """(black, still, meant) stretches of `frames` (BGR), as (first, end) frame numbers: `meant` are the title or ending
    cards and the fades at the film's ends, which are not reported. A still picture with only black or its own fade
    between it and the film's start or end is a card. `held` frames are never still."""
    import cv2
    import numpy as np

    black, still, small, anchor, first, n = [], [], [], None, 0, 0
    for n, frame in enumerate(frames, 1):
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        bright = np.percentile(grey, 99)
        black.append(bright < BLACK_LUMA)
        shrunk = cv2.resize(frame @ np.float32(LUMA), (grey.shape[1] // 8, grey.shape[0] // 8),
                            interpolation=cv2.INTER_AREA)
        # every frame is kept until the end, so at half the size; whole grey levels lose a saturated card behind a fade
        small.append(shrunk.astype(np.float16))
        usable = n - 1 not in held and bright >= DARK_LUMA
        if usable and anchor is not None:
            moved = cv2.resize(cv2.absdiff(grey, anchor).astype(np.float32),
                               (grey.shape[1] // 8, grey.shape[0] // 8), interpolation=cv2.INTER_AREA)
            if moved.max() < STILL_DIFF:
                continue
        if anchor is not None and n - 1 - first >= STILL_FRAMES:
            still.append((first, n - 1))
        anchor, first = (grey, n - 1) if usable else (None, n)
    if anchor is not None and n - first >= STILL_FRAMES:
        still.append((first, n))

    def faded(i, card):
        """True when frame i is black, or the picture of frame `card` dimmed: what a fade to or from black shows."""
        x, y = small[i].astype(np.float32), small[card].astype(np.float32)
        if black[i]:
            return True
        off = np.abs(x - y * ((x * y).sum() / (y * y).sum()))
        return np.percentile(off, 98) < STILL_DIFF and off.max() < FADE_DIFF

    cards, fades = [], []
    for a, b in still:
        before, after = all(faded(i, a) for i in range(a)), all(faded(i, a) for i in range(b, n))
        if before or after or b > n - FPS:
            cards.append((a, b))
            fades += [(0, a)] * before + [(b, n)] * after
    black = _stretches(black)
    # a picture that stands at the film's start or end is a title or an ending, and a short black there is a fade
    meant = cards + [(a, b) for a, b in black if (not a or b == n) and b - a <= FADE_FRAMES]
    still = [x for x in still if x not in cards]
    black = [(a, b) for a, b in black if (a, b) not in meant and b - a >= BLACK_FRAMES]
    return black, still, meant + fades


def _silences(sound, frames: int, meant: set) -> list:
    """(first, end) in seconds of each stretch of the first `frames` of the film with no sound at all, leaving out the
    `meant` frames."""
    import numpy as np

    window = SR // 10
    quiet = []
    for a in range(0, min(len(sound), frames * SR // FPS), window):
        covered = range(a * FPS // SR, (a + window - 1) * FPS // SR + 1)
        quiet.append(bool(np.abs(sound[a:a + window]).max() < SILENT_PEAK) and not meant.intersection(covered))
    return [(a / 10, b / 10) for a, b in _stretches(quiet) if (b - a) / 10 >= SILENT_S]


def dead_stretches(cut, out, music: bool = False) -> list:
    """The warnings for the export `out` of the cut `cut`, with a `music` track laid under it or not. The cut's edit
    list says what was meant and names the shots; without one nothing is said."""
    edl = Path(cut).with_suffix(".edl.json")
    if not edl.is_file():
        return []
    try:
        rows = json.loads(edl.read_text(encoding="utf-8"))["shots"]
        if not rows:
            return []
        held, meant = set(), set()  # frames meant to stand still; frames meant to be quiet
        for r in rows:
            end = r["start_frame"] + r["frames"]
            for op in r.get("ops", []):
                if op["op"] in ("hold", "pingpong"):
                    meant.update(range(end - op["frames"], end))
                    if op["op"] == "hold":
                        held.update(range(end - op["frames"], end))
            if shot_gain(r) < 1 or any(op["op"] == "reverse" for op in r.get("ops", [])):
                meant.update(range(r["start_frame"], end))

        def shot(second):
            frame = int(second * FPS)
            return next((r["id"] for r in reversed(rows) if r["start_frame"] <= frame), rows[0]["id"])

        def line(what, first, end, advice):
            return f"warn  {what} {end - first:.1f}s at {first:.2f}s ({shot(first)}): {advice}"

        black, still, cards = _picture(look_light.read_small(cut), held)
        for a, b in cards:
            meant.update(range(a, b))
        silent = "neither the take nor the music has sound here" if music else "the take may have no audio"
        total = rows[-1]["start_frame"] + rows[-1]["frames"]
        return ([line("black picture", a / FPS, b / FPS, "look there; a planned black is fine") for a, b in black]
                + [line("still picture", a / FPS, b / FPS, "trim the take unless the pause is meant")
                   for a, b in still]
                + [line("no sound at all", a, b, silent) for a, b in
                   _silences(read_audio(out), total, meant)])
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ProjectError) as e:
        return [f"note: the export was not checked for black, still or silent stretches: {e}"]
