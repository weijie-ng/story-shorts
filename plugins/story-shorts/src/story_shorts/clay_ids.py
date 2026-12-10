"""Pure helpers for the visible-area pass of the clay measurement (numpy, no bpy).

The pass renders every drawing once more with each object in its own flat colour, then counts the pixels of each
colour. An object's id is an integer 1..MAX_ID written as the colour (red = id % 256, green = id // 256, blue 0);
the background is id 0. `blender_lib/clay_measure.py` does the Blender side; this module is kept apart so its
numbers are tested without Blender.

The pass renders a drawing twice: once as it is (the full drawing) and once from the same view with the scene at
its base frame and the characters hidden (the held drawing, where every moving set object sits at its base pose).
`id_counts` counts what each object shows in one drawing; `cover_counts` finds, for each pair of objects, the pixels
where one drawing shows one and the other shows another. Called both ways it gives what a mover covers and what it
uncovers. `far_counts` and `edge_counts` split what a mover uncovers into the part away from the mover's own
footprint and the part along a newly shown edge, which is what a restyle would redraw (a patch beside the mover is
its wake or its sweep and reads as the same surface).
"""
import numpy as np

ID_LONG_SIDE = 640  # the long side of the id render, in pixels
MAX_ID = 65535      # red and green carry 8 bits each
FAR_SHARE = 0.02    # "away from the mover": further than this share of the frame's long side (about 13 px at 640)
EDGE_SHARE = 0.003  # "along an edge": within this share of the frame's long side of an object boundary (2 px at 640)


def id_percentage(res_x: int, res_y: int) -> int:
    """The render percentage that puts the long side of a `res_x` x `res_y` frame at ID_LONG_SIDE pixels, at most
    100 (a small frame is rendered whole)."""
    return max(1, min(100, ID_LONG_SIDE * 100 // max(res_x, res_y, 1)))


def id_rgb(n: int) -> tuple:
    """The (red, green) bytes of object id `n`."""
    if not 1 <= n <= MAX_ID:
        raise ValueError(f"object id {n} is outside 1..{MAX_ID}")
    return n % 256, n // 256


def id_map(rgb):
    """The (h, w) int64 array of object ids in an (h, w, 3) uint8 image."""
    a = np.asarray(rgb)
    return a[..., 0].astype(np.int64) + 256 * a[..., 1].astype(np.int64)


def id_counts(rgb, max_id: int) -> list:
    """Pixels per id from an (h, w, 3) uint8 image: a list indexed by id, length `max_id + 1`. Id 0 (the
    background) counts as 0, and a pixel with an id above `max_id` is dropped."""
    counts = np.bincount(id_map(rgb).ravel(), minlength=max_id + 1)[: max_id + 1]
    out = [int(v) for v in counts]
    out[0] = 0
    return out


def cover_counts(under_rgb, over_rgb, max_id: int) -> dict:
    """`{(under, over): pixels}` for two images of one view: the pixels where `under_rgb` shows object `under` and
    `over_rgb` shows a different object `over`. Pixels of the background (id 0) on either side, and ids above
    `max_id`, are dropped."""
    a, b = id_map(under_rgb), id_map(over_rgb)
    if a.shape != b.shape:
        raise ValueError(f"the first image is {a.shape} and the second {b.shape}")
    keep = (a != b) & (a > 0) & (b > 0) & (a <= max_id) & (b <= max_id)
    keys, counts = np.unique(a[keep] * (max_id + 1) + b[keep], return_counts=True)
    return {(int(k) // (max_id + 1), int(k) % (max_id + 1)): int(n) for k, n in zip(keys, counts)}


def far_radius(shape) -> int:
    """The pixels FAR_SHARE of the long side of an image of `shape` (h, w), at least 1."""
    return max(1, round(FAR_SHARE * max(shape[0], shape[1])))


def edge_reach(shape) -> int:
    """The pixels EDGE_SHARE of the long side of an image of `shape` (h, w), at least 1."""
    return max(1, round(EDGE_SHARE * max(shape[0], shape[1])))


def _grow(mask, steps: int):
    """`mask` grown by `steps` pixels in every direction (a square reach), by array shifts: numpy only."""
    out = np.asarray(mask, dtype=bool).copy()
    for _ in range(max(0, steps)):
        g = out.copy()
        g[1:] |= out[:-1]
        g[:-1] |= out[1:]
        out = g.copy()
        out[:, 1:] |= g[:, :-1]
        out[:, :-1] |= g[:, 1:]
    return out


def _uncovered(full_rgb, held_rgb, under: int, over: int):
    full, held = id_map(full_rgb), id_map(held_rgb)
    if full.shape != held.shape:
        raise ValueError(f"the first image is {full.shape} and the second {held.shape}")
    return full, (full == under) & (held == over)


def far_counts(full_rgb, held_rgb, under: int, over: int, radius: int) -> int:
    """The pixels of object `under` that the held image shows as `over` and the full image shows as `under` (what
    `over` uncovers of it), that lie more than `radius` pixels from every pixel `over` shows in the full image."""
    full, gone = _uncovered(full_rgb, held_rgb, under, over)
    if not gone.any():
        return 0
    return int((gone & ~_grow(full == over, radius)).sum())


def edge_counts(full_rgb, held_rgb, under: int, over: int, reach: int = None) -> int:
    """The pixels `over` uncovers of `under` (as in `far_counts`) within `reach` pixels of a boundary between two
    objects in the full image, not counting a boundary `over` has: a silhouette the piece newly shows against
    something else, where a restyle draws a step or a thicker edge. The background (id 0) is an object here. `reach`
    is `edge_reach` of the image unless given."""
    full, gone = _uncovered(full_rgb, held_rgb, under, over)
    reach = edge_reach(full.shape) if reach is None else reach
    if not gone.any():
        return 0
    other = full != over
    edge = np.zeros(full.shape, dtype=bool)
    down = (full[1:] != full[:-1]) & other[1:] & other[:-1]  # a boundary between row r and r + 1
    edge[1:] |= down
    edge[:-1] |= down
    right = (full[:, 1:] != full[:, :-1]) & other[:, 1:] & other[:, :-1]
    edge[:, 1:] |= right
    edge[:, :-1] |= right
    return int((gone & _grow(edge, reach)).sum())
