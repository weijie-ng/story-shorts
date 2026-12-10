"""clay_ids: the pure helpers of the visible-area pass (no Blender)."""
import numpy as np
import pytest

from story_shorts import clay_ids


def test_id_rgb_round_trips_for_every_id_up_to_65535():
    for n in range(1, clay_ids.MAX_ID + 1):
        r, g = clay_ids.id_rgb(n)
        assert 0 <= r <= 255 and 0 <= g <= 255
        assert r + 256 * g == n


def test_id_counts_counts_each_colour_and_drops_background_and_unknown_ids():
    img = np.zeros((4, 5, 3), dtype=np.uint8)  # id 0 everywhere: the background
    img[0, :3] = (1, 0, 0)                      # id 1, three pixels
    img[1, :2] = (2, 0, 0)                      # id 2, two pixels
    img[2, 0] = (0, 1, 0)                       # id 256, one pixel
    img[3, :4] = (9, 0, 0)                      # id 9, above max_id
    counts = clay_ids.id_counts(img, 5)
    assert counts == [0, 3, 2, 0, 0, 0]
    assert clay_ids.id_counts(img, 256)[256] == 1
    assert len(clay_ids.id_counts(img, 256)) == 257


def test_id_counts_of_a_blank_image_is_all_zero():
    assert clay_ids.id_counts(np.zeros((2, 2, 3), dtype=np.uint8), 3) == [0, 0, 0, 0]


def test_id_percentage_caps_the_long_side_at_640():
    assert clay_ids.ID_LONG_SIDE == 640
    assert clay_ids.id_percentage(720, 1280) == 50
    assert clay_ids.id_percentage(1280, 720) == 50
    assert clay_ids.id_percentage(360, 640) == 100
    assert clay_ids.id_percentage(640, 360) == 100
    assert clay_ids.id_percentage(360, 360) == 100
    assert clay_ids.id_percentage(1080, 1920) == 33


def test_id_map_reads_the_two_bytes():
    img = np.zeros((1, 3, 3), dtype=np.uint8)
    img[0, 1] = (5, 0, 0)
    img[0, 2] = (1, 2, 0)
    assert clay_ids.id_map(img).tolist() == [[0, 5, 513]]


def test_cover_counts_pairs_what_one_object_covers_of_another():
    full = np.zeros((4, 4, 3), dtype=np.uint8)
    held_ = np.zeros((4, 4, 3), dtype=np.uint8)
    held_[:, :] = (1, 0, 0)          # id 1 fills the held drawing
    full[:, :] = (1, 0, 0)
    full[0, :3] = (2, 0, 0)          # id 2 covers three pixels of id 1
    full[1, :1] = (3, 0, 0)          # id 3 covers one
    full[2, :2] = (1, 1, 0)          # id 257 covers two, above max_id below
    full[3, :2] = (0, 0, 0)          # the background shows through two: not a cover
    got = clay_ids.cover_counts(held_, full, 3)
    assert got == {(1, 2): 3, (1, 3): 1}
    assert clay_ids.cover_counts(held_, full, 257)[(1, 257)] == 2


def test_cover_counts_is_empty_when_nothing_differs_and_ignores_the_background_under():
    img = np.zeros((2, 2, 3), dtype=np.uint8)
    img[0, 0] = (4, 0, 0)
    assert clay_ids.cover_counts(img, img, 5) == {}
    held_ = np.zeros((2, 2, 3), dtype=np.uint8)  # an empty held drawing: the mover covers no object
    assert clay_ids.cover_counts(held_, img, 5) == {}


def test_cover_counts_refuses_two_shapes():
    with pytest.raises(ValueError):
        clay_ids.cover_counts(np.zeros((2, 2, 3), np.uint8), np.zeros((3, 2, 3), np.uint8), 3)


# ---- far_counts and edge_counts: what a mover uncovers away from itself, and along a newly shown edge

def _img(h, w, paint):
    """An (h, w, 3) uint8 id image; `paint` is [(id, y0, y1, x0, x1)] drawn in order over the background."""
    a = np.zeros((h, w, 3), dtype=np.uint8)
    for n, y0, y1, x0, x1 in paint:
        a[y0:y1, x0:x1, 0], a[y0:y1, x0:x1, 1] = clay_ids.id_rgb(n)
    return a


FLOOR, MOVER, BLOCK = 1, 2, 3


def test_far_radius_is_a_share_of_the_long_side():
    assert clay_ids.far_radius((360, 640)) == round(0.02 * 640)
    assert clay_ids.far_radius((640, 360)) == clay_ids.far_radius((360, 640))
    assert clay_ids.far_radius((10, 10)) == 1


def test_a_wake_beside_the_mover_is_not_far_and_a_jump_is():
    # the held pass has the mover at columns 10..20; the full pass has it moved right by k
    held = _img(40, 100, [(FLOOR, 0, 40, 0, 100), (MOVER, 10, 20, 10, 20)])
    near = _img(40, 100, [(FLOOR, 0, 40, 0, 100), (MOVER, 10, 20, 14, 24)])
    assert clay_ids.cover_counts(near, held, 255)[(FLOOR, MOVER)] == 4 * 10  # the wake: columns 10..14
    assert clay_ids.far_counts(near, held, FLOOR, MOVER, 5) == 0
    away = _img(40, 100, [(FLOOR, 0, 40, 0, 100), (MOVER, 10, 20, 40, 50)])
    assert clay_ids.far_counts(away, held, FLOOR, MOVER, 5) == 10 * 10  # all of it is 20 px or more from the mover


def test_a_door_that_opens_away_leaves_a_far_patch():
    held = _img(60, 120, [(FLOOR, 0, 60, 0, 120), (MOVER, 20, 40, 10, 14)])      # a closed strip
    full = _img(60, 120, [(FLOOR, 0, 60, 0, 120), (MOVER, 20, 24, 10, 50)])      # the leaf lies open far along
    # the strip's pixels are uncovered: its rows 24..40 are 0 to 16 px from the leaf (rows 20..24)
    gone = clay_ids.cover_counts(full, held, 255)[(FLOOR, MOVER)]
    assert gone == 16 * 4 + 0  # strip rows 20..40 minus the rows where the leaf still is (20..24 x cols 10..14)
    far = clay_ids.far_counts(full, held, FLOOR, MOVER, 5)
    assert far == 4 * (40 - 29)  # rows 29..39 are more than 5 below the leaf's last row (23)
    assert clay_ids.far_counts(full, held, FLOOR, MOVER, 100) == 0


def test_a_fan_that_turns_in_place_has_no_far_patch():
    held = _img(60, 60, [(FLOOR, 0, 60, 0, 60), (MOVER, 28, 32, 10, 50)])   # the blade lies flat ...
    full = _img(60, 60, [(FLOOR, 0, 60, 0, 60), (MOVER, 24, 36, 20, 40)])   # ... and has turned about its hub
    assert clay_ids.cover_counts(full, held, 255)[(FLOOR, MOVER)] > 0       # its tips show floor now
    assert clay_ids.far_counts(full, held, FLOOR, MOVER, 12) == 0


def test_far_and_edge_are_zero_when_nothing_is_uncovered_and_refuse_two_shapes():
    a = _img(10, 10, [(FLOOR, 0, 10, 0, 10)])
    assert clay_ids.far_counts(a, a, FLOOR, MOVER, 3) == 0 and clay_ids.edge_counts(a, a, FLOOR, MOVER) == 0
    with pytest.raises(ValueError):
        clay_ids.far_counts(a, _img(10, 11, []), FLOOR, MOVER, 3)
    with pytest.raises(ValueError):
        clay_ids.edge_counts(a, _img(10, 11, []), FLOOR, MOVER)


def test_edge_reach_is_a_share_of_the_long_side():
    assert clay_ids.edge_reach((360, 640)) == 2 and clay_ids.edge_reach((640, 360)) == 2
    assert clay_ids.edge_reach((10, 10)) == 1 and clay_ids.edge_reach((1920, 1080)) > 2


def test_an_uncovered_patch_by_a_block_is_edge_and_one_on_plain_floor_is_not():
    base = [(FLOOR, 0, 60, 0, 120), (BLOCK, 0, 60, 60, 120)]  # a block fills the right half
    held = _img(60, 120, base + [(MOVER, 20, 40, 52, 60)])    # the mover hides a strip of floor against the block ...
    full = _img(60, 120, base)                                 # ... and has left
    assert clay_ids.cover_counts(full, held, 255)[(FLOOR, MOVER)] == 20 * 8
    # only the columns within 2 px of the floor/block boundary (cols 57 to 59) are along an edge
    assert clay_ids.edge_counts(full, held, FLOOR, MOVER, 2) == 20 * 3
    plain = _img(60, 120, [(FLOOR, 0, 60, 0, 120), (MOVER, 20, 40, 20, 28)])
    assert clay_ids.edge_counts(_img(60, 120, [(FLOOR, 0, 60, 0, 120)]), plain, FLOOR, MOVER) == 0


def test_the_movers_own_boundary_is_not_an_edge():
    held = _img(60, 60, [(FLOOR, 0, 60, 0, 60), (MOVER, 20, 40, 20, 40)])
    full = _img(60, 60, [(FLOOR, 0, 60, 0, 60), (MOVER, 20, 40, 22, 42)])
    assert clay_ids.edge_counts(full, held, FLOOR, MOVER) == 0
