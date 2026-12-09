"""clay_geometry: boxes, runs and angle differences (pure, no Blender)."""
import math

import pytest

from story_shorts import clay_geometry as geo


def test_box_of_and_seen_fraction():
    assert geo.box_of([(0.2, 0.9, 1), (0.6, 0.1, 2), (0.4, 0.5, 3)]) == [0.2, 0.1, 0.6, 0.9]
    assert geo.seen_fraction([0.2, 0.2, 0.4, 0.4]) == pytest.approx(1)
    assert geo.seen_fraction([0.5, 0.2, 1.5, 0.4]) == pytest.approx(0.5)  # half out on the right
    assert geo.seen_fraction([1.2, 0.2, 1.4, 0.4]) == 0
    assert geo.seen_fraction([-0.5, -0.5, 0.5, 0.5]) == pytest.approx(0.25)
    assert geo.seen_fraction([0.5, 0.5, 0.5, 0.5]) == 1  # a point inside


def test_box_overlap_is_over_the_smaller_box():
    big, small = [0, 0, 1, 1], [0.4, 0.4, 0.6, 0.6]
    assert geo.box_overlap(big, small) == pytest.approx(1)
    assert geo.box_overlap([0, 0, 0.5, 0.5], [0.25, 0, 0.75, 0.5]) == pytest.approx(0.5)
    assert geo.box_overlap([0, 0, 0.1, 0.1], [0.5, 0.5, 0.6, 0.6]) == 0
    assert geo.box_overlap([0.5, 0.5, 0.5, 0.5], big) == 0


def test_box_touch_margin():
    a, b = [0, 0, 0.4, 0.4], [0.41, 0, 0.8, 0.4]
    assert not geo.box_touch(a, b, 0)
    assert geo.box_touch(a, b, 0.01)
    assert geo.box_touch(a, [0.3, 0.3, 0.9, 0.9], 0)
    assert not geo.box_touch(a, [0.5, 0.5, 0.9, 0.9], 0.05)


def test_is_contact_reads_the_whole_character_name_as_the_first_word():
    for name in ("little_foot_head", "Little_Foot_body", "little_foot_root", "little_foot", "little_foot.001"):
        assert not geo.is_contact(name, "little_foot"), name
    for name in ("little_foot_foot_L", "Little_Foot_paw.001"):
        assert geo.is_contact(name, "little_foot"), name
    assert geo.is_contact("mira_foot_L", "mira") and not geo.is_contact("mira_body", "mira")


def test_is_contact_matches_the_names_case_insensitively():
    for name in ("mira_foot_L", "Mira_Foot_L", "fox_paw.001", "deer_hoof_R", "mira_feet", "mira_shoe_R", "mira_boot-L",
                 "mira leg foot", "mira_L_foot", "fox_paws", "deer_hooves", "mira_shoes", "mira_boots", "bot_contact_2",
                 "bot_Contact.001"):
        assert geo.is_contact(name), name
    for name in ("mira_body", "mira_eye_L", "footstool", "mira_footstool", "mira_footprint", "mira_bootlace",
                 "foot", "paw_mira", "mira", "", "bot_contactless", "bot_contacts_sheet"):
        assert not geo.is_contact(name), name


def test_median():
    assert geo.median([3, 1, 2]) == 2
    assert geo.median([4, 1, 2, 3]) == 2.5
    assert geo.median([]) is None


def test_runs_count_seconds_by_step():
    flags = [False, True, True, False, True, True, True]
    assert geo.runs(flags, 1 / 12) == [(1, 2, pytest.approx(2 / 12)), (4, 6, pytest.approx(3 / 12))]
    assert geo.runs([], 0.1) == []
    assert geo.runs([False, False], 0.1) == []


def test_runs_ones_and_twos_give_the_same_seconds():
    twos = geo.runs([True] * 6, 2 / 24)
    ones = geo.runs([True] * 12, 1 / 24)
    assert twos[0][2] == pytest.approx(ones[0][2]) == pytest.approx(0.5)


def test_runs_break_at_camera_changes_and_skip_unjudged():
    assert [r[:2] for r in geo.runs([True] * 6, 0.1, breaks=[3])] == [(0, 2), (3, 5)]
    # an unjudged drawing neither extends nor breaks a run
    assert geo.runs([True, None, True], 1.0) == [(0, 2, 2.0)]
    assert geo.runs([True, False, True], 1.0) == [(0, 0, 1.0), (2, 2, 1.0)]


def test_ang_diff_wraps():
    assert geo.ang_diff(179, -179) == pytest.approx(-2)
    assert abs(geo.ang_diff(-179, 179)) == pytest.approx(2)
    assert geo.ang_diff(10, 350) == pytest.approx(20)
    assert geo.ang_diff(180, 0) == 180
    assert geo.ang_diff(-180, 0) == 180
    assert geo.ang_diff(30, 30) == 0


# ---------------------------------------------------------------- facing

CAM = (0, -6, 1)  # looking +Y


@pytest.mark.parametrize("fwd, expected", [
    ((0, -1, 0), 0),  # yaw 0: local -Y toward the camera
    ((1, 0, 0), 90),  # yaw +90 about Z maps -Y to +X: profile facing screen right
    ((-1, 0, 0), -90),
    ((0, 1, 0), 180),
])
def test_facing_deg_sign_table_for_a_camera_looking_plus_y(fwd, expected):
    got = geo.facing_deg(fwd, (0, 0, 0), CAM)
    assert got == pytest.approx(expected) or (expected == 180 and abs(got) == pytest.approx(180))


def test_facing_deg_is_taken_against_the_line_of_sight_not_the_view_axis():
    # a character at the right frame edge facing straight down the view axis (toward -Y) turns a little to the
    # camera's right from where the lens sees it: the line of sight leans toward -X, so the angle is positive
    deg = geo.facing_deg((0, -1, 0), (4, 0, 0), CAM)
    assert deg == pytest.approx(math.degrees(math.atan2(4, 6)), abs=1e-6)
    # facing the camera exactly reads 0 wherever the character stands
    toward = (CAM[0] - 4, CAM[1] - 0, 0)
    assert geo.facing_deg(toward, (4, 0, 0), CAM) == pytest.approx(0)


def test_facing_deg_follows_the_camera_heading():
    # the camera swung 30 degrees about the character: the same body reads 30 degrees different
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    cam = (6 * s, -6 * c, 1)  # moved to the right of its first spot, still aimed at the origin
    assert geo.facing_deg((1, 0, 0), (0, 0, 0), cam) == pytest.approx(90 - 30)


def test_facing_deg_degenerate_gives_none():
    assert geo.facing_deg((0, -1, 0), (0, 0, 0), (0, 0, 10)) is None  # camera straight above
    assert geo.facing_deg((0, -0.05, 1), (0, 0, 0), CAM) is None  # forward nearly vertical
    assert geo.facing_deg((0, 0, 0), (0, 0, 0), CAM) is None
    assert geo.facing_deg((0, -1, 0), (0, -6, 1), CAM) is None  # character at the camera


def test_facing_labels_and_bins():
    assert geo.facing_label(0) == "front" and geo.facing_label(90) == "profile_right"
    assert geo.facing_label(-90) == "profile_left" and geo.facing_label(180) == "back"
    assert geo.facing_label(-179) == "back" and geo.facing_label(-135) == "away_left"
    assert geo.facing_label(22.4) == "front" and geo.facing_label(22.6) == "three_quarter_right"
    assert geo.facing_label(-22.6) == "three_quarter_left"
    assert geo.facing_label(None) == "unknown"
    assert geo.facing_label(30, bin_deg=10) == "unknown"


def test_facing_target_accepts_labels_numbers_and_numeric_strings():
    assert geo.facing_target("profile_right") == 90 and geo.facing_target("Profile Left") == -90
    assert geo.facing_target("three-quarter-right") == 45
    assert geo.facing_target(55) == 55 and geo.facing_target("55") == 55 and geo.facing_target(270) == -90
    assert geo.facing_target("sideways") is None and geo.facing_target(True) is None
    assert geo.facing_target(None) is None and geo.facing_target(float("nan")) is None


def test_ang_diff_wraps_across_180():
    assert geo.ang_diff(179, -179) == pytest.approx(-2)
    assert geo.ang_diff(-179, 179) == pytest.approx(2)


def test_angle_stats_go_round_the_circle():
    s = geo.angle_stats([175, -175, 179, -179, 180])
    assert abs(geo.ang_diff(s["median"], 180)) < 1
    assert abs(geo.ang_diff(s["min"], 180)) <= 5.01 and abs(geo.ang_diff(s["max"], 180)) <= 5.01
    assert geo.angle_stats([80, 87, 95]) == {"median": pytest.approx(87), "min": pytest.approx(80),
                                             "max": pytest.approx(95), "spread": pytest.approx(8)}
    assert geo.angle_stats([None]) is None


def test_angle_stats_median_is_a_reading_not_the_gap_between_two_facings():
    assert geo.angle_stats([0, 0, 0, 180, 180])["median"] == pytest.approx(0)
    cut = geo.angle_stats([10] * 5 + [170] * 5)
    assert cut["spread"] >= 160 and abs(cut["median"] - 90) > 70
    both = geo.angle_stats([0, 180])
    assert abs(both["median"] - 90) > 70 and both["spread"] == pytest.approx(180)
    assert geo.angle_stats([175, -175])["median"] == pytest.approx(180)
