"""Looks into the lens: the head's direction from five landmarks, the iris from a face mesh (the mesh a stand-in)."""
import importlib.util
import math
import sys
import types

import numpy as np
import pytest

from story_shorts import faces, gaze


def _landmarks(yaw, pitch=0.0, size=(1280, 720), x=0.0):
    f = float(max(size))
    a, b = math.radians(yaw), math.radians(pitch)
    ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    points = np.array(gaze._HEAD_3D, dtype=float) @ (ry @ rx).T + np.array([x, 0, 600.0])
    return points[:, :2] / points[:, 2:] * f + np.array([size[0] / 2, size[1] / 2])


@pytest.mark.parametrize("yaw", [0, 15, 30, -45, 60])
def test_the_head_angle_is_read_from_the_landmarks(yaw):
    assert gaze.head_off(_landmarks(yaw), (1280, 720)) == pytest.approx(abs(yaw), abs=1)


def test_the_angle_is_to_the_camera_not_to_the_screen():
    """A head square to the screen but off to one side is turned from its line of sight."""
    assert gaze.head_off(_landmarks(0, x=300), (1280, 720)) == pytest.approx(math.degrees(math.atan(0.5)), abs=1.5)


@pytest.mark.parametrize("yaw,looks", [(0, True), (60, False)])
def test_noise_in_the_height_of_the_nose_does_not_change_the_answer(yaw, looks):
    """A detector places the nose a few pixels high or low; that reads as a tilt of tens of degrees."""
    face = faces.Face((573, 300, 707, 434), 0.9, _landmarks(yaw), None)
    for dy in (-12, -6, 0, 6, 12):
        face.landmarks[2][1] = _landmarks(yaw)[2][1] + dy
        look = gaze.Reader(why="a test").look(np.zeros((720, 1280, 3), np.uint8), face)
        assert look["head_deg"] == pytest.approx(yaw, abs=5)
        assert (look["severity"] == "medium") is looks and (look["head_deg"] > faces.TURNED_DEG) is not looks


def _eyes(shift=0.0):
    """Mesh points with both eyes 40 px wide, the iris `shift` of the width right of centre, level."""
    points = np.zeros((478, 2))
    for (left, right, top, bottom, iris), x in zip(gaze._EYES, (100, 200)):
        points[left], points[right] = (x, 100), (x + 40, 100)
        points[top], points[bottom] = (x + 20, 92), (x + 20, 108)
        points[iris] = (x + 20 + shift * 40, 100)
    return points


def test_the_iris_says_where_the_eyes_point():
    assert gaze.iris_off(_eyes(), np.eye(3)) == pytest.approx(0, abs=0.1)
    assert gaze.iris_off(_eyes(0.21), np.eye(3)) == pytest.approx(30, abs=0.5)
    assert gaze.iris_off(np.zeros((478, 2)), np.eye(3)) is None


class _Landmarker:
    def __init__(self, shift, yaw=0.0):
        self.shift, self.yaw = shift, yaw

    def detect(self, image):
        points = _eyes(self.shift) / 384
        turn = np.eye(4)
        a = math.radians(self.yaw)
        turn[:3, :3] = [[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]]
        return types.SimpleNamespace(face_landmarks=[[types.SimpleNamespace(x=x, y=y) for x, y in points]],
                                     facial_transformation_matrixes=[turn])


@pytest.fixture
def fake_mediapipe(monkeypatch):
    module = types.ModuleType("mediapipe")
    module.Image = lambda image_format, data: data
    module.ImageFormat = types.SimpleNamespace(SRGB="srgb")
    monkeypatch.setitem(sys.modules, "mediapipe", module)


@pytest.mark.parametrize("shift,yaw,severity", [(0.0, 0, "high"), (0.1, 0, "medium"), (0.25, 0, None),
                                                (0.0, 70, None)])
def test_an_iris_look_is_ranked_by_how_near_the_lens_it_is(fake_mediapipe, shift, yaw, severity):
    face = faces.Face((100, 100, 220, 220), 0.9, _landmarks(30), None)
    look = gaze.Reader(_Landmarker(shift, yaw)).look(np.zeros((360, 640, 3), np.uint8), face)
    assert look["basis"] == "iris" and look["severity"] == severity


def test_without_mediapipe_only_the_head_is_read_and_it_is_said(monkeypatch, tmp_path):
    monkeypatch.setenv(faces.CACHE_ENV, str(tmp_path))
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "mediapipe" else real(name, *a))
    reader = gaze.load_reader()
    assert reader.basis == "head" and "head direction only" in reader.note and "not installed" in reader.note
    ok, note = gaze.available()
    assert not ok and "check-faces --setup" in note and "Apache-2.0" in note
    face = faces.Face((100, 100, 220, 220), 0.9, _landmarks(5), None)
    look = reader.look(np.zeros((720, 1280, 3), np.uint8), face)
    assert look == {"basis": "head", "head_deg": pytest.approx(5, abs=1), "off_deg": pytest.approx(5, abs=1),
                    "severity": "medium"}


def test_looks_close_in_time_are_one_stretch():
    looks = [{"t": t, "severity": s, "off_deg": d} for t, s, d in
             [(1.0, "medium", 15), (1.25, "high", 5), (3.0, "medium", 14)]]
    assert [(a, b, w["off_deg"]) for a, b, w in gaze.ranges(looks, 0.25)] == [(1.0, 1.25, 5), (3.0, 3.0, 14)]


def test_a_deliberate_look_is_not_flagged():
    looks = [{"t": 0.0, "name": "ann", "severity": "high", "off_deg": 3, "basis": "iris"},
             {"t": 0.0, "name": None, "severity": "medium", "off_deg": 15, "basis": "iris"}]
    assert faces.lens_flags(looks, True) == []
    assert faces.lens_flags(looks, {"ann"}) == []  # a face that cannot be named may be any of those meant to look
    other, = faces.lens_flags(looks, {"ben"})
    assert other.who == "ann" and other.severity == "high" and '"to_camera"' in other.text
    assert sorted(f.severity for f in faces.lens_flags(looks)) == ["high", "medium"]


@pytest.mark.parametrize("spread,size", [(0, (1280, 720)), (4, (1280, 720)), (15, (3840, 2160)), (20, (3840, 2160))])
def test_a_face_too_small_to_read_has_no_reading_and_raises_nothing(spread, size):
    """A false detection a few pixels across: OpenCV asserts on points so bunched."""
    points = np.array([(0, 0), (1, 0), (0.5, 0.5), (0.1, 1), (0.9, 1)], dtype=float) * spread + 300
    face = faces.Face((300, 300, 300 + spread, 300 + spread), 0.9, points, None)
    look = gaze.Reader(why="a test").look(np.zeros((size[1], size[0], 3), np.uint8), face)
    assert look["severity"] is None and look["head_deg"] == 90


def test_the_iris_model_is_read_only_when_it_is_the_pinned_file(monkeypatch, tmp_path):
    monkeypatch.setenv(faces.CACHE_ENV, str(tmp_path))
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: True if name == "mediapipe" else real(name, *a))
    assert "is not there" in gaze.available()[1]
    (tmp_path / gaze.LANDMARKER).write_bytes(b"another version")
    ok, note = gaze.available()
    assert not ok and "not the file that was pinned" in note
    assert "/latest/" not in faces.IRIS.url and len(faces.IRIS.sha256) == 64
