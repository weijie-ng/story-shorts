"""A free tone match: a per-frame brightness and colour curve that brings a shot's light to its neighbour's.

Each frame's L* (CIELAB, 0 to 100) bends in two smoothstep bands, BLACK_L to MID_L and MID_L to TOP_L, so that its mean
and its highlights (95th percentile) move by what the match asks; blacks stay put. a* and b* move by the colour step
and lose chroma as the frame gets darker. Skin and other warm colours keep their hue and take only part of the
brightness change. The amounts come from smoothed per-frame statistics, so the correction cannot flicker, and are then
corrected by measuring what the curve really did (blacks, protected colours and clipping all leave a remainder).

The band edges, the warm colours that are protected and the smoothing were set on one shot of one film: provisional."""
from story_shorts import look_light
from story_shorts.edit_ops import curve_points
from story_shorts.look_light import WINDOW_FRAMES

BLACK_L, MID_L, TOP_L = 6.0, 30.0, 70.0
A_MAX, B_MAX = 15.0, 24.0  # the most each band moves; the curve stays monotonic below 16 and 26.7
WARM_SHIFT = 0.6   # skin and other warm pixels move at most this far in a* and b*
WARM_LIGHT = 0.5   # ... and take this share less of the brightness change
PASSES = 2         # rounds of correcting the curve by what it did
NEGLIGIBLE = 0.05  # a frame asked to move less than this (L*, a*, b*) is left untouched


def _ss(x, a, b):
    import numpy as np

    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _warm(a, b):
    import numpy as np

    return np.clip((a - 3) / 4, 0, 1) * np.clip((b - 2) / 4, 0, 1)


def _lab(bgr):
    import cv2
    import numpy as np

    return cv2.cvtColor(bgr.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)


def _bgr(lab):
    import cv2
    import numpy as np

    return np.clip(np.rint(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR) * 255), 0, 255).astype(np.uint8)


def _bend(lab, low, high, da, db):
    """`lab` with the two bands lowered by `low` and `high` L* (a negative amount raises them) and a*, b* moved."""
    import numpy as np

    light, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    warm = _warm(a, b)
    keep = np.maximum(warm, np.clip((b - 4) / 8, 0, 1))  # yellow-brown surfaces hold their colour too
    move = 1 - keep + keep * min(1.0, WARM_SHIFT / (np.hypot(da, db) + 1e-9))
    seen = _ss(light, 2, 14)  # no colour shift in the blacks
    out = np.empty_like(lab)
    out[..., 0] = light - (1 - WARM_LIGHT * warm) * (low * _ss(light, BLACK_L, MID_L) + high * _ss(light, MID_L, TOP_L))
    chroma = np.clip(out[..., 0] / np.maximum(light, 1), 0.6, 1.0)  # chroma falls with brightness ...
    chroma = chroma + (1 - chroma) * keep                          # ... except on the protected colours
    out[..., 1] = a * chroma + da * move * seen
    out[..., 2] = b * chroma + db * move * seen
    return out


def _smooth(values):
    """A running median of 12 frames, then a mean of 9, down the rows of an (n, k) array."""
    import numpy as np

    n = len(values)
    median = np.array([np.median(values[max(0, i - 6):i + 6], axis=0) for i in range(n)])
    return np.array([median[max(0, i - 4):i + 5].mean(axis=0) for i in range(n)])


def _ramp(n: int):
    """0 over the first frames of n, 1 over the last, linear between: how far each frame is from the shot's head
    towards its tail. The held ends are the measured second, or a third of a shot too short for that."""
    import numpy as np

    held = min(WINDOW_FRAMES, n // 3)
    return np.clip((np.arange(n) - held) / max(n - 1 - 2 * held, 1), 0, 1)


def match(frames, start=None, end=None):
    """Bend `frames` (n, h, w, 3 BGR uint8) in place so that the first second has the mean statistics `start` and the
    last the mean statistics `end` (look_light.frame_stats rows: mean L*, p95 L*, a*, b*); None keeps the shot's own
    level at that end. The correction runs linearly from one end to the other, so changes of light inside the shot
    stay. Returns `frames`."""
    import numpy as np

    n = len(frames)
    small = [look_light.shrink(f) for f in frames]
    stats = look_light.frame_stats(small)
    window = min(WINDOW_FRAMES, n)
    head = start - stats[:window].mean(axis=0) if start is not None else np.zeros(4)
    tail = end - stats[-window:].mean(axis=0) if end is not None else np.zeros(4)
    u = _ramp(n)[:, None]
    want = head * (1 - u) + tail * u  # (n, 4): what each frame's mean L*, p95 L*, a* and b* should move by

    content = np.empty((n, 4))  # how much of each frame's mean, and of its p95, each band moves
    for i, frame in enumerate(small):
        lab = _lab(frame)
        share = 1 - WARM_LIGHT * _warm(lab[..., 1], lab[..., 2])
        content[i] = ((share * _ss(lab[..., 0], BLACK_L, MID_L)).mean(), (share * _ss(lab[..., 0], MID_L, TOP_L)).mean(),
                      _ss(stats[i, 1], BLACK_L, MID_L), _ss(stats[i, 1], MID_L, TOP_L))
    m1, m2, p1, p2 = _smooth(content).T
    # Least squares for the two amounts: the mean (weighted) and the p95 move as wanted. A small pull of the two towards
    # each other keeps the system solvable when both say the same thing (a flat picture, or nothing in one band).
    weight, pull, ridge = 4.0, 0.01, 1e-6
    a11 = weight * m1 * m1 + p1 * p1 + pull + ridge
    a12 = weight * m1 * m2 + p1 * p2 - pull
    a22 = weight * m2 * m2 + p2 * p2 + pull + ridge
    r1 = -(weight * m1 * want[:, 0] + p1 * want[:, 1])
    r2 = -(weight * m2 * want[:, 0] + p2 * want[:, 1])
    det = a11 * a22 - a12 * a12
    curve = np.column_stack([(a22 * r1 - a12 * r2) / det, (a11 * r2 - a12 * r1) / det, want[:, 2], want[:, 3]])
    limit = np.array([A_MAX, B_MAX, np.inf, np.inf])
    curve = np.clip(curve, -limit, limit)

    for _ in range(PASSES):
        left = np.empty((n, 3))  # what the curve still misses of L*, a*, b*
        for i, frame in enumerate(small):
            lab = _lab(frame)
            moved = (_lab(_bgr(_bend(lab, *curve[i]))) - lab).mean(axis=(0, 1))
            left[i] = want[i, [0, 2, 3]] - moved
        left = _smooth(left)
        curve[:, :2] -= (left[:, 0] / np.maximum(m1 + m2, 0.2))[:, None]
        curve[:, 2:] += left[:, 1:]
        curve = np.clip(curve, -limit, limit)  # after the correction too, so it can never fold the curve

    for i in range(n):
        if np.abs(want[i, [0, 2, 3]]).max() >= NEGLIGIBLE or abs(want[i, 1]) >= NEGLIGIBLE:
            frames[i] = _bgr(_bend(_lab(frames[i]), *curve[i]))
    return frames


def apply_curve(frames, points):
    """Map the L* of every frame of `frames` through the curve [[in, out], ...] (edit_ops.curve_points), in place;
    colour is left as it is. Returns `frames`."""
    import numpy as np

    xs, ys = curve_points(points)
    for i in range(len(frames)):
        lab = _lab(frames[i])
        lab[..., 0] = np.interp(lab[..., 0], xs, ys)
        frames[i] = _bgr(lab)
    return frames


def apply(frames, value, before=None, after=None):
    """The "tone" `value` of a shot (edit_ops.check_tone) on its `frames`, in place. `before` and `after` are the
    frame_stats of the previous shot's last second and the next shot's first; a match uses the sides it names and
    ignores a side that is None. Returns `frames`."""
    if isinstance(value, dict):
        return apply_curve(frames, value["curve"])
    start = before.mean(axis=0) if before is not None and value != "match_next" else None
    end = after.mean(axis=0) if after is not None and value != "match_prev" else None
    return frames if start is None and end is None else match(frames, start, end)
