"""The alignment of one frame with the one before it: the move of the camera under any kind of move, and what is left
of a frame once that move is taken out. Pure numpy and OpenCV, no encoded clips."""
import math

import numpy as np
import pytest

from story_shorts import alignment as al

W, H = al.GRID


def _canvas(seed, w=1100, h=1500, share=1.0):
    """A textured grey canvas (blurred noise and hard-edged shapes) and its alpha (1 where it is drawn)."""
    import cv2

    rs = np.random.RandomState(seed)
    base = cv2.GaussianBlur(rs.rand(h // 6, w // 6).astype(np.float32), (0, 0), 1.2)
    base = cv2.resize(base, (w, h), interpolation=cv2.INTER_CUBIC)
    img = 40 + 180 * (base - base.min()) / (base.max() - base.min() + 1e-6)
    for _ in range(160):
        x, y, a, b, g = rs.randint(0, w), rs.randint(0, h), rs.randint(10, 70), rs.randint(10, 70), rs.randint(20, 235)
        cv2.rectangle(img, (x, y), (x + a, y + b), float(g), -1) if rs.rand() < 0.5 else cv2.circle(img, (x, y), a // 2, float(g), -1)
    alpha = np.ones((h, w), np.float32)
    if share < 1.0:  # a layer that covers only part of the frame: a nearer wall or a prop
        alpha[:] = 0
        cv2.rectangle(alpha, (int(w * 0.35), int(h * 0.25)), (int(w * (0.35 + share)), int(h * 0.75)), 1.0, -1)
    return img.astype(np.float32), alpha


def _scene(seed=1):
    """Three depth layers: the far set (all the frame), a mid layer (about a tenth of it), a near piece (a twentieth)."""
    return [(1.0, *_canvas(seed)), (1.6, *_canvas(seed + 1, share=0.2)), (2.2, *_canvas(seed + 2, share=0.12))]


def _motion(tx=0.0, ty=0.0, zoom=1.0, roll=0.0, about=(W / 2, H / 2)):
    """The 2x3 matrix that moves the picture on the frame: scale `zoom` and turn `roll` degrees about `about`, then shift."""
    c, s = zoom * math.cos(math.radians(roll)), zoom * math.sin(math.radians(roll))
    a = np.array([[c, -s], [s, c]])
    t = np.array(about) - a @ np.array(about) + np.array([tx, ty])
    return np.hstack([a, t[:, None]])


def _render(layers, pose, t):
    """A grey uint8 frame of the scene, W x H, at step `t` of the camera move `pose`; a nearer layer (factor f) shifts
    and scales f times as much, and turns as much (a roll is the same for everything)."""
    import cv2

    frame = None
    for f, img, alpha in layers:
        g = np.vstack([pose(t, f), [0, 0, 1]]) @ np.array([[1, 0, -150.0], [0, 1, -250.0], [0, 0, 1]])
        d = cv2.warpAffine(img, g[:2], (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        a = cv2.warpAffine(alpha, g[:2], (W, H), flags=cv2.INTER_LINEAR)
        frame = d if frame is None else frame * (1 - a) + d * a
    return np.clip(frame, 0, 255).astype(np.uint8)


def _step(m0, m1):
    """The truth: the 2x3 matrix that takes a point of the far layer from pose m0 to pose m1."""
    a, b = np.vstack([m0, [0, 0, 1]]), np.vstack([m1, [0, 0, 1]])
    return (b @ np.linalg.inv(a))[:2]


def _corner_error(got, want):
    return float(np.abs(al.corner_move(got) - al.corner_move(want)).max())


MOVES = {
    "shift": lambda t, f=1.0: _motion(tx=-3.0 * t * f, ty=-1.0 * t * f),
    "zoom": lambda t, f=1.0: _motion(zoom=1.004 ** (t * f)),
    "push in off centre": lambda t, f=1.0: _motion(zoom=1.004 ** (t * f), about=(W * 0.7, H * 0.35)),
    "crane arc": lambda t, f=1.0: _motion(tx=-2.0 * t * f, ty=0.5 * t * f, roll=0.15 * t),
}


@pytest.mark.parametrize("name", sorted(MOVES))
def test_the_fit_recovers_the_move_of_the_set_under_any_kind_of_camera_move(name):
    layers, t = _scene(), 5
    frames = [_render(layers, MOVES[name], i) for i in (t, t + 1)]
    fit = al.fit_step(*frames)
    assert fit.matrix is not None and fit.inliers >= al.MIN_INLIERS
    assert _corner_error(fit.matrix, _step(MOVES[name](t), MOVES[name](t + 1))) < 0.3


def test_a_character_sized_block_that_moves_against_the_camera_is_an_outlier_not_the_fit():
    layers = _scene()
    a, b = _render(layers, MOVES["shift"], 5), _render(layers, MOVES["shift"], 6)
    a[260:380, 120:230] = 30
    b[260:380, 150:260] = 30  # a dark figure that walks the other way across the camera's move
    fit = al.fit_step(a, b)
    assert fit.matrix is not None
    assert _corner_error(fit.matrix, _step(MOVES["shift"](5), MOVES["shift"](6))) < 0.5


def test_a_flat_grey_frame_has_no_fit():
    flat = np.full((H, W), 120, np.uint8)
    fit = al.fit_step(flat, flat.copy())
    assert fit.matrix is None


def test_a_duplicate_frame_is_the_identity():
    frame = _render(_scene(), MOVES["shift"], 5)
    fit = al.fit_step(frame, frame.copy())
    assert fit.matrix is not None and (fit.matrix == al.identity()).all()


def test_a_correctly_fitted_step_leaves_a_small_residual_everywhere():
    import cv2

    layers = _scene()
    a, b = _render(layers, MOVES["zoom"], 5), _render(layers, MOVES["zoom"], 6)
    fit = al.fit_step(a, b)
    small = [cv2.resize(x, al.BLOCK_GRID, interpolation=cv2.INTER_AREA) for x in (a, b)]
    blocks = al.aligned_blocks(small[0], small[1], fit)
    assert blocks.shape == (40, 22)
    far = np.nanmax(blocks)  # (the nearer layers move differently: their parallax is a residual, bounded)
    assert far < 25
    assert np.nanmedian(blocks) < 3.0
    raw = np.abs(small[0].astype(float) - small[1])[:, :176].reshape(40, 8, 22, 8).mean(axis=(1, 3))
    assert np.nanmedian(blocks) < 0.5 * np.median(raw)


def test_aligned_blocks_do_not_judge_the_edge_the_warp_leaves_empty():
    import cv2

    layers = _scene()
    a, b = _render(layers, lambda t, f=1.0: _motion(tx=-8.0 * t * f), 0), _render(layers, lambda t, f=1.0: _motion(tx=-8.0 * t * f), 1)
    fit = al.fit_step(a, b)
    small = [cv2.resize(x, al.BLOCK_GRID, interpolation=cv2.INTER_AREA) for x in (a, b)]
    blocks = al.aligned_blocks(small[0], small[1], fit)
    assert np.isnan(blocks[:, -1]).all() or np.isnan(blocks[:, 0]).all()
    assert not np.isnan(blocks[:, 10]).any()


def test_an_identity_fit_is_the_raw_difference():
    import cv2

    layers = _scene()
    a, b = _render(layers, MOVES["shift"], 5), _render(layers, MOVES["shift"], 5)
    b[300:400, 100:200] = 255
    small = [cv2.resize(x, al.BLOCK_GRID, interpolation=cv2.INTER_AREA) for x in (a, b)]
    blocks = al.aligned_blocks(small[0], small[1], al.Fit(al.identity(), 99, 1.0))
    raw = np.abs(small[0].astype(np.float32) - small[1])[:, :176].reshape(40, 8, 22, 8).mean(axis=(1, 3))
    assert np.allclose(blocks, raw)


@pytest.mark.parametrize("name, kind", [("shift", "pan"), ("zoom", "dolly or zoom"), ("crane arc", "roll or arc")])
def test_the_camera_kind_names_the_move(name, kind):
    layers = _scene()
    frames = [_render(layers, MOVES[name], i) for i in range(0, 8)]
    fits = [al.fit_step(frames[i], frames[i + 1]) for i in range(7)]
    assert al.camera_kind(fits) == kind


def test_the_camera_kind_of_still_and_unfit_clips():
    ident = al.Fit(al.identity(), 80, 0.9)
    assert al.camera_kind([ident] * 10) == "still"
    assert al.camera_kind([al.Fit(None)] * 10) == "unfit"
    vertical = al.Fit(np.array([[1.0, 0, 0], [0, 1.0, -3.0]]), 80, 0.9)
    assert al.camera_kind([vertical] * 10) == "tilt"
    both = al.Fit(_motion(zoom=1.004, roll=0.15), 80, 0.9)
    assert al.camera_kind([both] * 10) == "mixed"
    assert set(al.KINDS) >= {"still", "pan", "tilt", "dolly or zoom", "roll or arc", "mixed", "unfit"}


# ---------------------------------------------------------------- one picture against another (patch_shifts)

def _set_render(shift_x=0, scale=1.0, size=(540, 960), seed=3, layout=0):
    """A flat-shaded 'render' of boxes and discs (BGR), moved by `shift_x` px and scaled about its centre."""
    import cv2

    rs = np.random.RandomState(seed + 100 * layout)
    img = np.full((size[1], size[0], 3), 90, np.uint8)
    for _ in range(26):
        x, y = rs.randint(0, size[0] - 120), rs.randint(0, size[1] - 160)
        a, b, g = rs.randint(50, 120), rs.randint(60, 160), int(rs.randint(20, 235))
        (cv2.rectangle(img, (x, y), (x + a, y + b), (g, g, g), -1) if rs.rand() < 0.6
         else cv2.circle(img, (x + a // 2, y + a // 2), a // 2, (g, g, g), -1))
    m = np.float32([[scale, 0, shift_x + size[0] / 2 * (1 - scale)], [0, scale, size[1] / 2 * (1 - scale)]])
    return cv2.warpAffine(img, m, size, borderMode=cv2.BORDER_REPLICATE)


def _restyled(img, seed=9):
    """The same picture painted another way: other fills, texture noise and thicker outlines."""
    import cv2

    rs = np.random.RandomState(seed)
    out = (255 - img.astype(np.float32)) * 0.6 + 40
    out += cv2.GaussianBlur(rs.randn(*img.shape[:2]).astype(np.float32), (0, 0), 1.5)[:, :, None] * 9
    edge = cv2.dilate(cv2.Canny(img, 40, 120), np.ones((3, 3), np.uint8))
    out[edge > 0] = (30, 30, 30)
    return np.clip(out, 0, 255).astype(np.uint8)


def _used(patches):
    return [p for p in patches if p["used"]]


def test_a_picture_repainted_in_place_has_no_shift():
    render = _set_render()
    patches, _ = al.patch_shifts(_restyled(render), render)
    used = _used(patches)
    assert len(used) >= 10
    assert abs(float(np.median([p["shift_pct"] for p in used]))) < 0.5


@pytest.mark.parametrize("pct", [3, 6])
def test_a_shifted_picture_reads_its_shift_in_percent_of_the_width(pct):
    render = _set_render()
    moved = _set_render(shift_x=-render.shape[1] * pct / 100)  # the frame has everything this far left of the render
    used = _used(al.patch_shifts(_restyled(moved), render)[0])
    assert len(used) >= 10
    assert abs(float(np.median([p["dx_pct"] for p in used])) - pct) < 0.7
    assert abs(float(np.median([p["dy_pct"] for p in used]))) < 0.7


def test_a_scaled_picture_has_a_shift_that_grows_with_the_distance_from_the_centre():
    render = _set_render()
    used = _used(al.patch_shifts(_restyled(_set_render(scale=1.04)), render)[0])
    left = [p["dx_pct"] for p in used if p["box"][2] <= 40]
    right = [p["dx_pct"] for p in used if p["box"][0] >= 60]
    assert left and right and np.median(left) > np.median(right) + 1.5  # the render has them nearer the centre


def test_another_layout_is_not_read_as_a_confident_small_shift():
    patches, _ = al.patch_shifts(_restyled(_set_render()), _set_render(layout=1))
    used = _used(patches)
    assert len(used) < 6 or float(np.median([p["shift_pct"] for p in used])) > 3


def test_a_flat_picture_has_no_trusted_patch():
    flat = np.full((640, 360, 3), 128, np.uint8)
    assert _used(al.patch_shifts(flat, _set_render())[0]) == []
    assert al.patch_shifts(_set_render(), flat)[0] == [] or _used(al.patch_shifts(_set_render(), flat)[0]) == []


def test_a_picture_of_another_shape_is_fitted_and_the_black_margin_patches_are_dropped():
    frame = _restyled(_set_render())  # 540 x 960
    wide = _set_render(size=(960, 540))  # another shape: scaled to fit inside the frame, centred on black
    patches, size = al.patch_shifts(frame, wide)
    assert size == (360, 640)
    top = (640 - 360 * 540 // 960) / 2 / 640 * 100
    assert patches and all(p["box"][1] >= top - 1 and p["box"][3] <= 100 - top + 1 for p in patches)


def test_an_ignored_box_drops_the_patches_inside_it():
    render = _set_render()
    every = al.patch_shifts(_restyled(render), render)[0]
    some = al.patch_shifts(_restyled(render), render, ignore=[(0, 0, 100, 50)])[0]
    assert len(some) < len(every) and all(p["box"][3] > 50 for p in some)
