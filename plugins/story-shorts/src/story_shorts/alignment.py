"""Image alignment for the take checks: how the camera moved from one frame to the next, and what is left of the
change once that move is taken out. Free (OpenCV and numpy, imported where used). `check_clip` judges a set snap on
any camera move with it, and any other measure that needs a move taken out shares it rather than grows its own.

The model is a 2x3 similarity matrix per step (cv2.estimateAffinePartial2D): a shift, one uniform scale and a rotation
of the whole frame, with no shear and no separate scale per axis, so a truck, a pan, a dolly or push-in (a scale), a
zoom, a crane arc or a roll all fit it. Perspective (a pan that skews the frame, an off-axis dolly) and parallax are
what it cannot explain, and they stay as a residual (the limits that read the residual were measured with this
model; a full affine fit would need them measured again). The fit keeps the dominant depth layer
(RANSAC), so a character or a nearer layer is an outlier and the part of the frame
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
    correlation, corners of `prev` followed into `nxt` by pyramidal Lucas-Kanade (4 levels), a similarity fit through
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


# ---------------------------------------------------------------- one picture against another

PATCH_SHORT = 360  # px: the short side the two pictures are compared at
PATCH_CELL = 60  # px: the side of one patch of the frame (a sixth of the short side)
PATCH_SEARCH = 0.15  # a patch is looked for within this share of the frame's width around where it sits
PATCH_BLUR = 3  # px of 360: the softening of the edge maps a patch is matched on (a restyle moves a line a few px)
PATCH_CONF = 0.3  # the correlation a patch's best place must reach to be used
PATCH_RATIO = 1.1  # and it must beat the best place elsewhere (not next to it) by this factor, or it is ambiguous
SHAPE_TOLERANCE = 0.02  # two pictures whose ratios are this near are the same shape: one is stretched onto the other


def fit_inside(frame_size, img):
    """`img` (BGR, any size) laid on a canvas of `frame_size` (width, height) as a picture of another shape is laid
    over a frame: stretched when the shapes agree within SHAPE_TOLERANCE, otherwise scaled to fit inside it and
    centred, never stretched. Returns the canvas and the rectangle (left, top, right, bottom) in px the picture covers."""
    import cv2
    import numpy as np

    fw, fh = frame_size
    h, w = img.shape[:2]
    if abs(w * fh / (h * fw) - 1) <= SHAPE_TOLERANCE:
        return cv2.resize(img, (fw, fh), interpolation=cv2.INTER_AREA), (0, 0, fw, fh)
    k = min(fw / w, fh / h)
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    canvas = np.zeros((fh, fw, 3), np.uint8)
    x, y = (fw - nw) // 2, (fh - nh) // 2
    canvas[y:y + nh, x:x + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
    return canvas, (x, y, x + nw, y + nh)


def _peak(score, around=None, skip=0):
    """(value, x, y) of the highest cell of `score`, outside the square of half-size `skip` about `around` if given."""
    import cv2
    import numpy as np

    s = score
    if around is not None:
        s = score.copy()
        x, y = around
        s[max(0, y - skip):y + skip + 1, max(0, x - skip):x + skip + 1] = -1.0
    _, hi, _, at = cv2.minMaxLoc(s)
    return float(hi), at[0], at[1]


def _subpixel(score, x, y):
    """The peak's place along each axis refined by a parabola through its neighbours."""
    out = []
    for lo, mid, hi, at in ((score[y, x - 1] if x > 0 else None, score[y, x], score[y, x + 1] if x + 1 < score.shape[1] else None, x),
                            (score[y - 1, x] if y > 0 else None, score[y, x], score[y + 1, x] if y + 1 < score.shape[0] else None, y)):
        d = 0.0
        if lo is not None and hi is not None and (lo - 2 * mid + hi) < -1e-9:
            d = 0.5 * (lo - hi) / (lo - 2 * mid + hi)
        out.append(at + max(-0.5, min(0.5, d)))
    return [float(v) for v in out]


def patch_shifts(frame, other, *, ignore=()):
    """How far each textured patch of `frame` sits from where `other` has it. Both are BGR uint8 images (any size);
    `other` is laid on the frame as `fit_inside` does, so a patch on the black margin is dropped. Both are turned into
    the softened Canny edge map `clay_compare` compares (it survives a restyle: the lines are drawn again, in another
    material, but they stand where they stood), cut into patches of PATCH_CELL px at PATCH_SHORT px on the short
    side, and each patch with enough edge (`clay_compare.MIN_EDGE_PX`) is searched for in `other` within PATCH_SEARCH
    of the frame's width by normalised correlation, the peak refined to a fraction of a pixel. A patch is `used`
    when its correlation reaches PATCH_CONF and beats the best place away from the peak by PATCH_RATIO (a repeating
    pattern has no one place). `ignore` is a list of boxes (left, top, right, bottom, percent of the frame) whose
    patches are dropped, for what is not a set piece (a character, who is not in the render).

    Returns (patches, size): a list of {box (percent of the frame), dx_pct, dy_pct (how far `other` has the piece
    right and down of where the frame has it, percent of the frame's width and height), shift_pct (the length of
    that move as a percent of the width), conf (correlation), used}, one per textured patch inside the area both
    pictures cover, and the (width, height) the pictures were compared at."""
    import cv2
    import numpy as np

    from story_shorts.clay_compare import MIN_EDGE_PX, _edges

    fh0, fw0 = frame.shape[:2]
    k = PATCH_SHORT / min(fw0, fh0)
    size = (max(2, round(fw0 * k)), max(2, round(fh0 * k)))
    a = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    b, rect = fit_inside(size, other)
    ea = _edges(a, PATCH_BLUR)
    if ea is None:
        return [], size
    eb = np.zeros_like(ea)
    left, top, right, bottom = rect
    crop = _edges(b[top:bottom, left:right], PATCH_BLUR)
    if crop is not None:
        eb[top:bottom, left:right] = crop
    w, h = size
    reach = round(PATCH_SEARCH * w)
    pad = cv2.copyMakeBorder(eb, reach, reach, reach, reach, cv2.BORDER_CONSTANT, value=0)
    skip = max(2, PATCH_CELL // 6)
    nx, ny = max(1, round(w / PATCH_CELL)), max(1, round(h / PATCH_CELL))
    out = []
    for j in range(ny):
        for i in range(nx):
            x0, x1 = round(i * w / nx), round((i + 1) * w / nx)
            y0, y1 = round(j * h / ny), round((j + 1) * h / ny)
            if x0 < left or y0 < top or x1 > right or y1 > bottom:
                continue
            box = [round(x0 / w * 100, 1), round(y0 / h * 100, 1), round(x1 / w * 100, 1), round(y1 / h * 100, 1)]
            if any(box[0] < ig[2] and box[2] > ig[0] and box[1] < ig[3] and box[3] > ig[1] for ig in ignore):
                continue
            tpl = ea[y0:y1, x0:x1]
            if tpl.sum() < MIN_EDGE_PX or tpl.std() < 1e-6:
                continue
            win = pad[y0:y1 + 2 * reach, x0:x1 + 2 * reach]
            score = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
            score = np.nan_to_num(score, nan=-1.0, posinf=-1.0, neginf=-1.0)
            # a place with no edge in it matches nothing (the correlation of a flat window is not defined)
            win_e = cv2.matchTemplate(win, np.ones((y1 - y0, x1 - x0), np.float32), cv2.TM_CCORR)
            score[win_e < MIN_EDGE_PX / 2] = -1.0
            best, px, py = _peak(score)
            rest = _peak(score, (px, py), skip)[0]
            sx, sy = _subpixel(score, px, py)
            dx, dy = sx - reach, sy - reach
            best = float(best)
            used = best >= PATCH_CONF and (rest <= 0 or best >= PATCH_RATIO * rest)
            out.append({"box": box, "dx_pct": round(dx / w * 100, 2), "dy_pct": round(dy / h * 100, 2),
                        "shift_pct": round(math.hypot(dx, dy) / w * 100, 2), "conf": round(best, 3), "used": used})
    return out, size
