"""Does a face look into the lens? Read from a detected human face, free and local.

With the optional `mediapipe` package and its face_landmarker.task file (Apache-2.0, fetched by `check-faces --setup`)
in the models' cache, the iris
says where the eyes point ("iris"). Without them only the head's turn to the left or right is estimated from the
detector's five landmarks ("head"): coarser, and said so wherever it is reported.

The limits are provisional and come from few tries: a lead, never a verdict. Printed or drawn faces and animals are
not read reliably."""
import math

LANDMARKER = "face_landmarker.task"
LANDMARKER_URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/"
                  "face_landmarker.task")
EYE_CONTACT_DEG = 12  # a gaze this close to the lens is eye contact (high)
NEAR_LENS_DEG = 20  # and this close is near it (medium)
EYES_BLIND_DEG = 55  # a head turned further cannot put its eyes on the lens
HEAD_LOOK_DEG = 15  # by the head alone, only a nearly full front is said to face the lens (medium)
EYEBALL = 0.42  # the eyeball's radius over the eye's width
MIN_SPREAD_PX = 12  # five landmarks closer together than this: a pixel of noise turns the head by many degrees
_EYES = ((33, 133, 159, 145, 468), (362, 263, 386, 374, 473))  # left corner, right corner, upper lid, lower lid, iris
# a plain head in mm, in the camera's axes (x right, y down, z away): the detector's five points in its order
_HEAD_3D = ((-31.5, 0, 0), (31.5, 0, 0), (0, 35, -30), (-25, 68, -6), (25, 68, -6))


def head_off(landmarks, size) -> float:
    """How many degrees to the left or right of the line to the camera the head faces (its yaw; 0 is straight into the
    lens), from the five landmarks of a face in a picture of `size` (w, h). 90 when there is no reading: the face is too
    small to read a direction from, or no head fits the points. The tilt up or down is left out: five points and one
    plain head do not fix it (the same face reads a very different tilt at another size), so a bowed head facing forward
    reads as facing the lens."""
    import cv2
    import numpy as np

    points = np.array(landmarks, dtype=np.float64)
    if np.ptp(points, axis=0).max() < MIN_SPREAD_PX:
        return 90.0
    f = float(max(size))
    camera = np.array([[f, 0, size[0] / 2], [0, f, size[1] / 2], [0, 0, 1]], dtype=np.float64)
    try:
        ok, rvec, tvec = cv2.solvePnP(np.array(_HEAD_3D, dtype=np.float64), points, camera, None,
                                      flags=cv2.SOLVEPNP_SQPNP)
        if not ok:
            return 90.0
        rotation, _ = cv2.Rodrigues(rvec)
    except cv2.error:  # SQPNP asserts on points too bunched for the picture's size, as a false detection's can be
        return 90.0
    facing, to_camera = rotation @ np.array([0.0, 0.0, -1.0]), -tvec.ravel()
    turn = math.atan2(facing[0], facing[2]) - math.atan2(to_camera[0], to_camera[2])
    return abs(math.degrees(math.remainder(turn, math.tau))) if math.isfinite(turn) else 90.0


def iris_off(points, rotation) -> "float | None":
    """The angle between the gaze and the line of sight, from the face mesh's 478 points (pixels of a crop centred on
    the face) and the head's 3x3 rotation. None when neither eye can be read."""
    import numpy as np

    points = np.asarray(points, dtype=float)
    yaws, pitches = [], []
    for left, right, top, bottom, iris in _EYES:
        axis = points[right] - points[left]
        width = float(np.linalg.norm(axis))
        if width < 3:
            continue
        along = float(np.dot(points[iris] - points[left], axis / width)) / width  # 0.5 is centred
        yaws.append(math.asin(max(-1.0, min(1.0, (along - 0.5) / EYEBALL))))
        lid = points[bottom] - points[top]
        height = float(np.linalg.norm(lid))
        if height > 1:
            down = float(np.dot(points[iris] - points[top], lid / height)) / height
            pitches.append(math.asin(max(-1.0, min(1.0, (0.5 - down) * height / (EYEBALL * width)))))
    if not yaws:
        return None
    yaw, pitch = sum(yaws) / len(yaws), sum(pitches) / len(pitches) if pitches else 0.0
    g = np.asarray(rotation, dtype=float) @ np.array(
        [math.sin(yaw) * math.cos(pitch), math.sin(pitch), math.cos(yaw) * math.cos(pitch)])
    return math.degrees(math.acos(max(-1.0, min(1.0, float(g[2] / max(np.linalg.norm(g), 1e-9))))))


class Reader:
    """`look(picture, face)` -> {"basis": "iris"|"head", "head_deg", "off_deg", "severity": "high"|"medium"|None}."""

    def __init__(self, landmarker=None, why: str = ""):
        self._landmarker = landmarker
        self.basis = "iris" if landmarker else "head"
        self.note = ("gaze: read from the iris (mediapipe)" if landmarker else
                     f"gaze: head direction only, and yaw only (not the tilt), the eyes are not read ({why})")

    def _iris(self, img, face) -> "tuple | None":
        """(head_deg, gaze_deg or None) from a 384 px crop centred on the face, so the crop's axis is the line of
        sight; None when the landmarker finds no face in it."""
        import cv2
        import mediapipe as mp
        import numpy as np

        left, top, right, bottom = face.box
        side = max(right - left, bottom - top) * 2.2
        matrix = np.float32([[384 / side, 0, 192 - (left + right) / 2 * 384 / side],
                             [0, 384 / side, 192 - (top + bottom) / 2 * 384 / side]])
        crop = cv2.warpAffine(img, matrix, (384, 384), flags=cv2.INTER_CUBIC if side < 384 else cv2.INTER_AREA,
                              borderMode=cv2.BORDER_REPLICATE)
        rgb = np.ascontiguousarray(crop[:, :, ::-1])
        got = self._landmarker.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
        if not got.face_landmarks or not got.facial_transformation_matrixes:
            return None
        rotation = np.array(got.facial_transformation_matrixes[0])[:3, :3]
        rotation = rotation / np.linalg.norm(rotation, axis=0)
        head = math.degrees(math.acos(max(-1.0, min(1.0, float(rotation[2, 2])))))
        points = [(p.x * 384, p.y * 384) for p in got.face_landmarks[0]]
        return head, None if head > EYES_BLIND_DEG or len(points) < 478 else iris_off(points, rotation)

    def look(self, img, face) -> dict:
        got = self._iris(img, face) if self._landmarker else None
        if got is None:
            off = head_off(face.landmarks, (img.shape[1], img.shape[0]))
            return {"basis": "head", "head_deg": round(off, 1), "off_deg": round(off, 1),
                    "severity": "medium" if off <= HEAD_LOOK_DEG else None}
        head, off = got
        severity = (None if off is None else "high" if off < EYE_CONTACT_DEG else
                    "medium" if off < NEAR_LENS_DEG else None)
        return {"basis": "iris", "head_deg": round(head, 1), "off_deg": None if off is None else round(off, 1),
                "severity": severity}


def _landmarker_file():
    from story_shorts import faces

    return faces.cache_dir() / LANDMARKER


def available() -> tuple:
    """(whether the iris can be read, one line saying which gaze check runs and how to get the finer one)."""
    import importlib.util

    from story_shorts import faces

    get = f"`story-shorts check-faces --setup` fetches {LANDMARKER}"
    if importlib.util.find_spec("mediapipe") is None:
        return False, ("gaze: head direction only, mediapipe is not installed; for the iris: install the mediapipe "
                       f"package (Apache-2.0) where story-shorts runs; {get}")
    digest = faces._sha256(_landmarker_file())
    if digest != faces.IRIS.sha256:
        what = "is not there" if digest is None else "is not the file that was pinned"
        return False, f"gaze: head direction only, {LANDMARKER} {what}; {get}"
    return True, "gaze: read from the iris (mediapipe)"


def load_reader() -> Reader:
    ok, note = available()
    if not ok:
        return Reader(why=note.split("only, ", 1)[1].split(";")[0])
    try:
        from mediapipe.tasks.python import BaseOptions, vision

        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=_landmarker_file().read_bytes()),
            running_mode=vision.RunningMode.IMAGE, num_faces=1, output_facial_transformation_matrixes=True,
            min_face_detection_confidence=0.3)
        return Reader(vision.FaceLandmarker.create_from_options(options))
    except Exception as e:  # a broken install or file: the head still says something
        return Reader(why=f"mediapipe did not start: {e}")


def ranges(looks: list, step: float) -> list:
    """[(first time, last time, the worst look)] of [{"t", "severity", "off_deg", ...}] in time order, looks no more
    than one and a half steps apart joined."""
    out = []
    worst = lambda look: (look["severity"] != "high", look["off_deg"])
    for look in sorted(looks, key=lambda x: x["t"]):
        if out and look["t"] - out[-1][1] <= step * 1.5:
            a, _, held = out[-1]
            out[-1] = (a, look["t"], min(held, look, key=worst))
        else:
            out.append((look["t"], look["t"], look))
    return out
