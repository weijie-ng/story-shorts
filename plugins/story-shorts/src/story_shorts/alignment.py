"""Image alignment for the take checks: how the camera moved from one frame to the next, and what is left of the
change once that move is taken out. Free (OpenCV and numpy, imported where used). `check_clip` judges a set snap on
any camera move with it, and any other measure that needs a move taken out shares it rather than grows its own.

The model is a 2x3 affine matrix per step: a shift, a scale, a rotation and a shear of the whole frame, so a truck, a
pan, a dolly or push-in (a scale), a zoom, a crane arc or a roll all fit it. Parallax is what it cannot explain: the
fit keeps the dominant depth layer (RANSAC), so a character or a nearer layer is an outlier and the part of the frame
that moved differently stays as a steady residual that a rule comparing a step with its neighbours absorbs."""
import math

GRID = (360, 640)  # (width, height) of the frames the fit is made on
BLOCK_GRID = (180, 320)  # the grid of the 8x8 blocks of `aligned_blocks`, the one `check_clip` uses for pops
CORNERS = 400  # most corners tracked from one frame to the next
INLIER_PX = 1.0  # a tracked corner within this many px of the fitted move is an inlier
REFINE_LIMITS = (0.5, 0.3)  # px: the passes that refit on the corners closest to the fit
HELPS = 0.9  # a fit leaves at most this share of the frame difference, or it is noise (the step is unfit)
SMALL_MOVE = 1.0  # px of 360: a move under this that does not help is taken as no move
MIN_INLIERS = 12
MIN_SHARE = 0.3  # inliers over tracked corners: under this the step is unfit
IDENTITY_SHIFT = 0.15  # px of 360: a fit that moves the frame less than this, and scales it less than IDENTITY_SCALE,
IDENTITY_SCALE = 0.001  # is a still camera: identity, so a still step reduces exactly to the raw frame difference
BLOCK_INSIDE = 0.9  # a block with less than this share inside the warped frame is not judged
MOVE_PX = 0.5  # px of 360: a step moves the camera when its largest corner displacement is this much
MOVE_SCALE = 0.0005  # mean log scale a step: a dolly or zoom when the clip's mean is this much
MOVE_ROLL = 0.0005  # mean radians a step (0.03 degrees): a roll or arc when the clip's mean is this much
FIT_SHARE = 0.5  # share of the steps that must be fitted for the clip's camera to be named
MOVE_SHARE = 0.3  # share of fitted steps that must move for the clip to be a moving one

KINDS = ("still", "pan", "tilt", "dolly or zoom", "roll or arc", "mixed", "unfit")


class Fit:
    """One step's fit: `matrix` 2x3 (maps a point of the first frame to the second) or None when unfit; `inliers`,
    the corners that agree with it; `share`, those over the corners tracked."""

    __slots__ = ("matrix", "inliers", "share")

    def __init__(self, matrix, inliers: int = 0, share: float = 0.0):
        self.matrix, self.inliers, self.share = matrix, inliers, share

    def __repr__(self) -> str:
        return f"Fit({self.matrix!r}, inliers={self.inliers}, share={self.share:.2f})"


def identity():
    import numpy as np

    return np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])


def _snap_to_identity(m):
    if (abs(m[0, 2]) < IDENTITY_SHIFT and abs(m[1, 2]) < IDENTITY_SHIFT and abs(m[0, 0] - 1) < IDENTITY_SCALE
            and abs(m[1, 1] - 1) < IDENTITY_SCALE and abs(m[0, 1]) < IDENTITY_SCALE
            and abs(m[1, 0]) < IDENTITY_SCALE):
        return identity()
    return m


def fit_step(prev, nxt) -> Fit:
    """The move of the picture from `prev` to `nxt`, both grey uint8 frames of GRID. Pre-shifted by phase
    correlation, corners of `prev` followed into `nxt` by pyramidal Lucas-Kanade (4 levels), an affine fit through
    them with RANSAC. A fit with fewer than MIN_INLIERS inliers or an inlier share under MIN_SHARE has no matrix (the
    step is unfit: it is counted, never judged as a move)."""
    import cv2
    import numpy as np

    window = cv2.createHanningWindow((prev.shape[1], prev.shape[0]), cv2.CV_32F)
    (dx, dy), _ = cv2.phaseCorrelate(prev.astype(np.float32), nxt.astype(np.float32), window)
    pts = cv2.goodFeaturesToTrack(prev, CORNERS, 0.01, 8)
    if pts is None or len(pts) < MIN_INLIERS:
        return Fit(None)
    guess = pts + np.array([dx, dy], np.float32)
    flow, ok, _ = cv2.calcOpticalFlowPyrLK(prev, nxt, pts, guess.copy(), winSize=(21, 21), maxLevel=3,
                                           flags=cv2.OPTFLOW_USE_INITIAL_FLOW)
    ok = ok.ravel() == 1
    if ok.sum() < MIN_INLIERS:
        return Fit(None)
    a, b = pts[ok].reshape(-1, 2), flow[ok].reshape(-1, 2)
    m, inl = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=INLIER_PX, maxIters=500)
    if m is None:
        return Fit(None)
    for limit in REFINE_LIMITS:  # a nearer layer inside the loose limit pulls the fit: refit on the tight corners
        err = np.linalg.norm(a @ m[:, :2].T + m[:, 2] - b, axis=1)
        near = err <= limit
        if near.sum() < MIN_INLIERS:
            break
        m2, _ = cv2.estimateAffinePartial2D(a[near], b[near], method=cv2.LMEDS)
        if m2 is None:
            break
        m = m2
    inl = (np.linalg.norm(a @ m[:, :2].T + m[:, 2] - b, axis=1) <= INLIER_PX).astype(np.uint8)
    n, share = int(inl.sum()), float(inl.sum()) / len(a)
    if n < MIN_INLIERS or share < MIN_SHARE:
        return Fit(None, n, share)
    m = _snap_to_identity(m)
    if not (m == identity()).all() and not _helps(prev, nxt, m):
        # a move that does not make the frames agree better: a small one is the still camera's noise, a large one is
        # a fit of nothing (a blank wall, a blur), which is not judged
        return Fit(identity(), n, share) if move_px(m) < SMALL_MOVE else Fit(None, n, share)
    return Fit(m, n, share)


def _helps(prev, nxt, m) -> bool:
    """Whether taking `m` out leaves the frames closer (in the median grey-level difference) than leaving them as they are, by HELPS."""
    import numpy as np

    img, inside = warped(nxt.astype(np.float32), m, (prev.shape[1], prev.shape[0]))
    ok = inside > 0.99
    if not ok.any():
        return False
    before = float(np.median(np.abs(prev.astype(np.float32) - nxt)[ok]))  # (the median: a redrawn band does not decide it)
    return float(np.median(np.abs(prev.astype(np.float32) - img)[ok])) <= HELPS * before


def warped(nxt, matrix, size):
    """`nxt` (a float32 grey frame of `size`, width x height) warped back onto the frame before it by `matrix`, and
    the mask of the pixels that lie inside it (1.0 inside)."""
    import cv2
    import numpy as np

    flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    img = cv2.warpAffine(nxt, matrix, size, flags=flags, borderMode=cv2.BORDER_REPLICATE)
    mask = cv2.warpAffine(np.ones(nxt.shape[:2], np.float32), matrix, size, flags=flags, borderValue=0)
    return img, mask


def aligned_blocks(prev, nxt, fit: Fit):
    """The mean absolute grey change in each 8x8 block of the BLOCK_GRID frame between `prev` and `nxt` warped back
    onto it by `fit`: an array rows x columns, the same shape and meaning as one entry of `frame_series`'s `blocks`
    (so `find_pop_regions` can read it). `prev` and `nxt` are grey frames of BLOCK_GRID (any numeric type). A block
    with less than BLOCK_INSIDE of its pixels inside the warped frame is NaN (not judged). An unfit step (no matrix)
    is taken as no move."""
    import numpy as np

    prev = np.asarray(prev, dtype=np.float32)
    nxt = np.asarray(nxt, dtype=np.float32)
    m = identity() if fit.matrix is None else np.asarray(fit.matrix, dtype=np.float64).copy()
    m[:, 2] *= BLOCK_GRID[0] / GRID[0]  # the fit is on GRID; the linear part is the same on a smaller grid
    h, w = prev.shape[0] // 8 * 8, prev.shape[1] // 8 * 8
    if (m == identity()).all():
        diff, inside = np.abs(prev - nxt), np.ones_like(prev)
    else:
        img, inside = warped(nxt, m, (prev.shape[1], prev.shape[0]))
        diff = np.abs(prev - img)
    out = diff[:h, :w].reshape(h // 8, 8, w // 8, 8).mean(axis=(1, 3)).astype(np.float32)
    cover = inside[:h, :w].reshape(h // 8, 8, w // 8, 8).mean(axis=(1, 3))
    out[cover < BLOCK_INSIDE] = np.nan
    return out


def corner_move(matrix, size=GRID):
    """How far each of the four corners of the frame moves under `matrix`: an array (4, 2) of px (x, y), zeros for
    None (an unfit step has no move)."""
    import numpy as np

    w, h = size
    corners = np.array([[0, 0], [w, 0], [0, h], [w, h]], dtype=np.float64)
    if matrix is None:
        return np.zeros((4, 2))
    m = np.asarray(matrix, dtype=np.float64)
    return corners @ m[:, :2].T + m[:, 2] - corners


def move_px(matrix, size=GRID) -> float:
    """The largest corner displacement of `matrix`, px of GRID."""
    import numpy as np

    return float(np.abs(corner_move(matrix, size)).max())


def step_motion(matrix) -> tuple:
    """(tx, ty, log scale, rotation in radians) of a step's matrix: the move of the frame's centre, its scale and its
    rotation. Zeros for None."""
    import numpy as np

    if matrix is None:
        return 0.0, 0.0, 0.0, 0.0
    m = np.asarray(matrix, dtype=np.float64)
    c = np.array([GRID[0] / 2, GRID[1] / 2])
    centre = m[:, :2] @ c + m[:, 2] - c
    scale = 0.5 * math.log(max(abs(float(np.linalg.det(m[:, :2]))), 1e-9))
    return float(centre[0]), float(centre[1]), scale, math.atan2(float(m[1, 0] - m[0, 1]), float(m[0, 0] + m[1, 1]))


def camera_kind(fits) -> str:
    """What the camera did over the clip, from the fits of its steps: "still", "pan" (a shift; "tilt" when the
    vertical part is the larger), "dolly or zoom" (the frame scales), "roll or arc" (it turns), "mixed" (it scales and
    turns), or "unfit" when fewer than FIT_SHARE of the steps could be fitted. The mean motion of the fitted steps is read against MOVE_PX,
    MOVE_SCALE and MOVE_ROLL; a shift counts only when at least MOVE_SHARE of the fitted steps move."""
    import numpy as np

    got = [f.matrix for f in fits if f.matrix is not None]
    if not got or len(got) < FIT_SHARE * len(fits):
        return "unfit"
    motion = np.array([step_motion(m) for m in got])
    scaled = float(np.abs(motion[:, 2]).mean()) >= MOVE_SCALE
    turned = float(np.abs(motion[:, 3]).mean()) >= MOVE_ROLL
    shifted = float(np.mean([move_px(m) >= MOVE_PX for m in got])) >= MOVE_SHARE
    if scaled and turned:
        return "mixed"
    if scaled:
        return "dolly or zoom"
    if turned:
        return "roll or arc"
    if not shifted:
        return "still"
    return "tilt" if abs(float(motion[:, 1].mean())) > abs(float(motion[:, 0].mean())) else "pan"
