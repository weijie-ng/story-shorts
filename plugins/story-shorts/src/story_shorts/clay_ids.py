"""Pure helpers for the visible-area pass of the clay measurement (numpy, no bpy).

The pass renders every drawing once more with each object in its own flat colour, then counts the pixels of each
colour. An object's id is an integer 1..MAX_ID written as the colour (red = id % 256, green = id // 256, blue 0);
the background is id 0. `blender_lib/clay_measure.py` does the Blender side; this module is kept apart so its
numbers are tested without Blender.
"""
import numpy as np

ID_LONG_SIDE = 640  # the long side of the id render, in pixels
MAX_ID = 65535      # red and green carry 8 bits each


def id_percentage(res_x: int, res_y: int) -> int:
    """The render percentage that puts the long side of a `res_x` x `res_y` frame at ID_LONG_SIDE pixels, at most
    100 (a small frame is rendered whole)."""
    return max(1, min(100, ID_LONG_SIDE * 100 // max(res_x, res_y, 1)))


def id_rgb(n: int) -> tuple:
    """The (red, green) bytes of object id `n`."""
    if not 1 <= n <= MAX_ID:
        raise ValueError(f"object id {n} is outside 1..{MAX_ID}")
    return n % 256, n // 256


def id_counts(rgb, max_id: int) -> list:
    """Pixels per id from an (h, w, 3) uint8 image: a list indexed by id, length `max_id + 1`. Id 0 (the
    background) counts as 0, and a pixel with an id above `max_id` is dropped."""
    a = np.asarray(rgb)
    ids = a[..., 0].astype(np.int64) + 256 * a[..., 1].astype(np.int64)
    counts = np.bincount(ids.ravel(), minlength=max_id + 1)[: max_id + 1]
    out = [int(v) for v in counts]
    out[0] = 0
    return out
