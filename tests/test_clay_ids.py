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
    open_ = np.zeros((4, 4, 3), dtype=np.uint8)
    open_[:, :] = (1, 0, 0)          # id 1 fills the open drawing
    full[:, :] = (1, 0, 0)
    full[0, :3] = (2, 0, 0)          # id 2 covers three pixels of id 1
    full[1, :1] = (3, 0, 0)          # id 3 covers one
    full[2, :2] = (1, 1, 0)          # id 257 covers two, above max_id below
    full[3, :2] = (0, 0, 0)          # the background shows through two: not a cover
    got = clay_ids.cover_counts(open_, full, 3)
    assert got == {(1, 2): 3, (1, 3): 1}
    assert clay_ids.cover_counts(open_, full, 257)[(1, 257)] == 2


def test_cover_counts_is_empty_when_nothing_differs_and_ignores_the_background_under():
    img = np.zeros((2, 2, 3), dtype=np.uint8)
    img[0, 0] = (4, 0, 0)
    assert clay_ids.cover_counts(img, img, 5) == {}
    open_ = np.zeros((2, 2, 3), dtype=np.uint8)  # an empty open drawing: the mover covers no object
    assert clay_ids.cover_counts(open_, img, 5) == {}


def test_cover_counts_refuses_two_shapes():
    with pytest.raises(ValueError):
        clay_ids.cover_counts(np.zeros((2, 2, 3), np.uint8), np.zeros((3, 2, 3), np.uint8), 3)
