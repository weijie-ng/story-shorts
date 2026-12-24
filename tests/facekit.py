"""Stand-ins for the face engine. A "face" is a filled square: its colour is who it is (the embedding is the colour's
direction), its size is the face's, and a white dot off its centre turns the head (the offset over the width, times
180, is the yaw in degrees). A square tilted far over reads as GARBLED, as a face aligned by badly placed points does.
No real face and no model is used."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from story_shorts import faces, gaze

A1, A2 = (200, 80, 0), (200, 0, 80)  # RGB: two photos of "ann", cosine 0.86
B1, B2 = (0, 200, 80), (0, 200, 120)  # two photos of "ben"
PASS = (200, 30, 30)  # close to ann
CHECK = (100, 80, 200)  # between her line and the strangers'
FAIL = (0, 0, 200)  # unlike her
GARBLED = (0, 0, 200)  # RGB: what a tilted square is read as


def square(draw, centre, size, colour, yaw=30):
    """One face on an open ImageDraw."""
    x, y = centre
    half = size / 2
    draw.rectangle([x - half, y - half, x + half - 1, y + half - 1], fill=colour)
    dot = x + yaw / 180 * size
    draw.rectangle([dot - 3, y - 3, dot + 3, y + 3], fill=(255, 255, 255))


def picture(path, *squares, size=(640, 360)) -> Path:
    """An image of black with one square per (centre, size, colour[, yaw])."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, (0, 0, 0))
    draw = ImageDraw.Draw(img)
    for s in squares:
        square(draw, *s)
    img.save(path)
    return path


def person(root, name, *colours, real=True, px=120):
    """A character folder of `name` with one source photo for each colour."""
    folder = Path(root) / "02_references" / "characters" / name
    folder.mkdir(parents=True, exist_ok=True)
    kind = "real person" if real else "animated character"
    (folder / "character.md").write_text(f"# Character: {name}\n- **Type:** {kind}\n", encoding="utf-8")
    for i, colour in enumerate(colours, 1):
        picture(folder / "source" / f"photo{i}.png", ((320, 180), px, colour))
    return folder


class FakeEngine:
    id = "fake"

    def __init__(self):
        self.embedded = 0

    def detect(self, img, score=0.6):
        import cv2

        lit = (img.max(axis=2) > 40).astype(np.uint8)
        n, labels, stats, _ = cv2.connectedComponentsWithStats(lit)
        out = []
        for i in range(1, n):
            x, y, w, h = (int(v) for v in stats[i, :4])
            if w < 20 or h < 20:
                continue
            part = img[y:y + h, x:x + w]
            white = (part.min(axis=2) > 200)
            colour = part[~white & (part.max(axis=2) > 40)].mean(axis=0)
            yaw = (np.nonzero(white)[1].mean() + 0.5 - w / 2) / w * 180 if white.any() else 0.0
            if stats[i, 4] < 0.75 * w * h:  # a tilted square does not fill its box
                colour = np.array(GARBLED[::-1], dtype=float)
            out.append(faces.Face((x, y, x + w, y + h), 0.9, _landmarks(yaw, (x + w / 2, y + h / 2), w, img.shape),
                                  colour))
        return out

    def embed(self, img, face):
        self.embedded += 1
        return face.row / np.linalg.norm(face.row)


def _landmarks(yaw, centre, width, shape):
    """The five points of gaze's plain head, turned `yaw` degrees from the line of sight, seen at `centre`."""
    h, w = shape[:2]
    f = float(max(w, h))
    z = f * 63 / (width * 0.45)
    at = np.array([(centre[0] - w / 2) * z / f, (centre[1] - h / 2) * z / f, z])
    sight = np.arctan2(at[0], at[2])
    a = sight - np.radians(yaw)
    turn = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    points = np.array(gaze._HEAD_3D, dtype=float) @ turn.T + at
    return points[:, :2] / points[:, 2:] * f + np.array([w / 2, h / 2])


def use(monkeypatch) -> FakeEngine:
    """Make every face check run on the fake engine, gaze by the head only."""
    engine = FakeEngine()
    monkeypatch.setattr(faces, "load_engine", lambda: engine)
    monkeypatch.setattr(gaze, "load_reader", lambda: gaze.Reader(why="a test"))
    return engine
