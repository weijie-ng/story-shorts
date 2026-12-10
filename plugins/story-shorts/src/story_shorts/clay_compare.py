"""How far a Blender take has drifted from the clay clip it was restyled from.

Omni keeps the layout, motion and timing of a clay clip when the restyle works, but it can redraw the layout or
shift the timing. Two free measurements at 360p: how well the edges match (Canny edge maps, softened so a restyle's
new line work still lines up, correlated at samples every half second) and how many seconds the take's motion is
shifted against the clay's (best alignment of the two motion-energy curves within +/-0.5 s)."""
import math
from pathlib import Path

from story_shorts import media
from story_shorts.cut import read_frames

MAX_SHIFT_S = 0.5
# Below this many Canny edge pixels a frame is blank (black, a fade): nothing to compare, so a sample where both
# frames are blank is skipped instead of scoring 0.
MIN_EDGE_PX = 30
# Std of the clay's motion-energy curve (mean grey-level change per frame) below which it is static: the curves are
# then codec noise and any lag is arbitrary, so the offset is 0. Measured: two real clay clips 3.6 and 3.9, a
# synthetic moving-shapes clip 1.2; a still with noise is about 0.1.
ENERGY_STD_FLOOR = 0.3
# The best lag must beat lag 0's correlation by this much to be reported.
LAG_MARGIN = 0.1


def _size(clip, short=360) -> tuple:
    """(w, h) of the clay's frame scaled so its short side is `short` px (even numbers)."""
    w, h = media.clip_size(clip)
    k = short / min(w, h)
    return max(2, round(w * k / 2) * 2), max(2, round(h * k / 2) * 2)


def _edges(frame, blur: float = 8):
    """The Canny edge map of a BGR frame softened by a Gaussian of `blur` px (None for a blank frame)."""
    import cv2
    e = cv2.Canny(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 60, 140).astype("float32") / 255.0
    if e.sum() < MIN_EDGE_PX:
        return None
    return cv2.GaussianBlur(e, (0, 0), blur)  # a restyle moves thin lines several px: compare softened edge maps


def _corr(a, b) -> float:
    import numpy as np
    a, b = a - a.mean(), b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / d) if d > 1e-9 else 0.0


def _energy(frames):
    """Mean grey-level change from each frame to the next, on a small copy."""
    import cv2
    import numpy as np
    g = np.stack([cv2.cvtColor(cv2.resize(f, (90, 160)), cv2.COLOR_BGR2GRAY) for f in frames]).astype("float32")
    return np.abs(np.diff(g, axis=0)).mean(axis=(1, 2))


def _lag_corr(clay_e, take_e, lag: int):
    import numpy as np
    a, b = (clay_e[:len(clay_e) - lag], take_e[lag:]) if lag >= 0 else (clay_e[-lag:], take_e[:lag])
    n = min(len(a), len(b))
    if n < 4:
        return None
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / d) if d > 1e-9 else 0.0


def _best_shift(clay_e, take_e, max_lag: int) -> int:
    """Frames the take lags the clay (positive: later): the lag within +/-max_lag with the best correlation, but 0
    when the clay is static or no lag beats lag 0 by LAG_MARGIN."""
    if len(clay_e) < 4 or float(clay_e.std()) < ENERGY_STD_FLOOR:
        return 0
    scores = {lag: _lag_corr(clay_e, take_e, lag) for lag in range(-max_lag, max_lag + 1)}
    scores = {k: v for k, v in scores.items() if v is not None}
    if 0 not in scores:
        return 0
    best = max(scores, key=lambda k: (scores[k], -abs(k)))
    return best if scores[best] > scores[0] + LAG_MARGIN else 0


def clay_drift(take: Path, clay: Path, real_s: float, *, step_s: float = 0.5) -> dict:
    """Compare the first `real_s` seconds of `take` with `clay`.

    Returns {"edge_corr": [one correlation per sample, every step_s; samples where both frames are blank are left out],
    "mean_edge_corr": float, or None when every sample was blank,
    "offset_s": seconds the take's motion lags the clay's (negative: it leads)}."""
    import numpy as np
    size = _size(clay)
    n = max(2, math.ceil(real_s * media.FPS))
    a, b = read_frames(clay, n, size=size), read_frames(take, n, size=size)
    n = min(len(a), len(b))
    if n < 2:
        return {"edge_corr": [], "mean_edge_corr": None, "offset_s": 0.0}
    a, b = a[:n], b[:n]
    step = max(1, round(step_s * media.FPS))
    corr = []
    for i in range(0, n, step):
        ea, eb = _edges(a[i]), _edges(b[i])
        if ea is None and eb is None:
            continue  # both blank (black head, fade): nothing to compare
        corr.append(round(_corr(ea, eb), 3) if ea is not None and eb is not None else 0.0)
    lag = _best_shift(_energy(a), _energy(b), round(MAX_SHIFT_S * media.FPS))
    return {"edge_corr": corr, "mean_edge_corr": round(float(np.mean(corr)), 3) if corr else None,
            "offset_s": round(lag / media.FPS, 3)}
