"""`story-shorts check-faces <image|clip> --expect <ids>`: is it them, and do they look into the lens? Free and local.

Likeness is the SFace cosine between a face in the picture and the person's own photos in
02_references/characters/<id>/source/ (a photo that matches none of the others is left out and named: it may show
someone else). The line a score must reach is calibrated per person by leaving one photo out:
the weakest of those best matches is what their own photos reach ("pass"), and half way between it and the closest
stranger is "check". A face is named only from that person's check line up. Looks into the lens are read by gaze.py on
every face found, named or not; one that matches no one may be a drawing or a stranger, so its look is a low flag.

The engine is OpenCV's YuNet (finds faces, MIT) and SFace (compares them, Apache-2.0). `check-faces --setup` is the only
thing that downloads them, into a cache of the user's, checked against a pinned sha256. insightface's packs are not
used: they are licensed for non-commercial research only.

It is a lead for the reviewer, never a verdict (LIMITS)."""
import hashlib
import http.client
import json
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from story_shorts import characters, film_facts, folders, gaze, media, records
from story_shorts.characters import meant_to_look
from story_shorts.approvals import _sha256
from story_shorts.project import ProjectError, find_root

CACHE_ENV = "STORY_SHORTS_CACHE"  # a folder to keep the models in instead of the user's cache folder
_ZOO = "https://github.com/opencv/opencv_zoo/raw/48b10fa505aeb51fbd127fc60a5c660040e823b7/models"


class Model(NamedTuple):
    file: str
    url: str
    sha256: str
    licence: str


DETECTOR = Model("face_detection_yunet_2023mar.onnx",
                 f"{_ZOO}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                 "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4", "YuNet, MIT")
RECOGNISER = Model("face_recognition_sface_2021dec.onnx",
                   f"{_ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
                   "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79", "SFace, Apache-2.0")
MODELS = (DETECTOR, RECOGNISER)
# optional: the iris reading of gaze.py, which also needs mediapipe. Without it the head's turn is read
IRIS = Model(gaze.LANDMARKER, gaze.LANDMARKER_URL, "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
             "face landmarker, Apache-2.0")

SOURCE_DIR = "source"  # a person's photos: 02_references/characters/<id>/source/
# the embeddings of those photos, by person and the sha256 of each, in a folder that ignores itself in git
CACHE = f"{folders.STATE}/faces/cache.json"
MIN_PX = 60  # a face narrower than this cannot be scored: "untrusted", never a pass
SAME_PERSON = 0.363  # OpenCV's same-person cosine for SFace: no calibrated line goes under it
FIXED_PASS = 0.55  # the pass line while a person has too few photos to calibrate (from one film, not calibrated)
UNKNOWN = 0.25  # the closest stranger assumed while there is no one else's photo to measure against
DUPLICATE = 0.95  # two photos this alike are one picture (two crops): neither vouches for the other
SLACK = 0.005  # reading one face again moves its score this much: a score that close to a line reaches it
TURNED_DEG = 45  # a head turned further than this from the camera cannot be compared
# ... but up to this a score that reaches the pass line still counts: side on, a right face often scores low and a wrong
# one does not reach it (from one film, provisional)
SIDE_DEG = 60
TILTS = (-45, 45)  # the turns, in degrees, a crop is read at again before a tilted head is called unlike
DETECT_MIN = 0.6  # YuNet's confidence for a face; a source photo with none is tried again at RETRY_MIN
RETRY_MIN = 0.3
STEP_S = 0.25  # a clip is sampled this often
BELOW_RUN_S = 1.0  # under the check line for this long is worth a flag even when the median passes
LIMITS = ("Limits: it cannot judge hair, closed eyes, the shape of a face drifting, or animals and other non-human "
          "faces; profile and back views are blind; it is weak for young children; a face under "
          f"{MIN_PX} px is not trusted. A score is a lead for the reviewer, never a verdict: look at the face beside "
          "the photo.")
BELOW = ("check", "fail")  # the verdicts that are under the pass line


# ---------------------------------------------------------------- the models

def cache_dir() -> Path:
    """Where the face models are kept: $STORY_SHORTS_CACHE, else the user's cache folder."""
    given = os.environ.get(CACHE_ENV)
    if given:
        return Path(given)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "story-shorts" / "models"


def model_problems() -> list:
    """One line for each face model that is not there or is not the pinned file; [] when both are."""
    out = []
    for m in MODELS:
        digest = _sha256(cache_dir() / m.file)
        if digest is None:
            out.append(f"{m.file} is not in {cache_dir()}")
        elif digest != m.sha256:
            out.append(f"{m.file} in {cache_dir()} is not the file that was pinned")
    return out


def setup() -> None:
    """Download the models that are missing into the cache, each checked against its pinned sha256."""
    import urllib.request

    folder = cache_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for m in (*MODELS, IRIS):
        out = folder / m.file
        if _sha256(out) == m.sha256:
            print(f"have   {out} ({m.licence})")
            continue
        print(f"fetch  {m.url}", flush=True)
        try:
            with urllib.request.urlopen(m.url, timeout=300) as r:
                data = r.read()
        except (OSError, http.client.HTTPException) as e:
            raise ProjectError(f"could not download {m.file}: {e}") from None
        got = hashlib.sha256(data).hexdigest()
        if got != m.sha256:
            raise ProjectError(f"{m.file}: the download has sha256 {got}, not the pinned {m.sha256}; nothing was saved")
        part = out.with_name(out.name + ".part")
        part.write_bytes(data)
        os.replace(part, out)
        print(f"saved  {out} ({m.licence})")


class Face(NamedTuple):
    box: tuple  # left, top, right, bottom in pixels of the picture
    det: float
    landmarks: object  # (5, 2): the eye on the picture's left, the other, the nose tip, the mouth corners
    row: object  # the detector's own row, for alignment

    @property
    def px(self) -> int:
        return int(round(self.box[2] - self.box[0]))


def _same_face(a, b) -> bool:
    """Two boxes of one face: they overlap, or most of the smaller lies in the larger (read at two sizes)."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return False
    both = w * h
    one, two = (a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])
    return both / (one + two - both) > 0.3 or both / min(one, two) > 0.7


class ModelsMissing(ProjectError):
    """The face models are not downloaded: nothing about the pictures can be said until they are."""


class Engine:
    """YuNet and SFace on the CPU. `id` names the pair, so cached embeddings are dropped when a model changes."""

    id = f"{DETECTOR.sha256[:12]}+{RECOGNISER.sha256[:12]}"

    def __init__(self):
        import cv2
        import numpy as np

        if model_problems():  # its lines name this machine's cache folder, and a film's reports keep this message
            raise ModelsMissing("the face models are missing: run `story-shorts check-faces --setup`")
        data = [np.fromfile(str(cache_dir() / m.file), np.uint8) for m in MODELS]  # any path, as bytes
        empty = np.empty(0, np.uint8)
        level = cv2.utils.logging.getLogLevel()
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)  # OpenCV 5 warns about targets
        try:
            self._detector = cv2.FaceDetectorYN.create("onnx", data[0], empty, (320, 320), RETRY_MIN, 0.3, 5000)
            self._recogniser = cv2.FaceRecognizerSF.create("onnx", data[1], empty)
        finally:
            cv2.utils.logging.setLogLevel(level)

    def detect(self, img, score: float = DETECT_MIN) -> list:
        """The faces of a BGR picture, surest first. YuNet misses both very large and very small faces at one size,
        so the picture is read as it is (at most 1920 px long), at 1280 and at 640, and twice the size when small."""
        import cv2
        import numpy as np

        h, w = img.shape[:2]
        long = max(h, w)
        sizes = {min(long, 1920), min(long, 1280), min(long, 640)}
        if long < 960:
            sizes.add(long * 2)
        found = []
        self._detector.setScoreThreshold(score)
        for size in sorted(sizes, reverse=True):
            k = size / long
            small = img if k == 1 else cv2.resize(img, (max(1, round(w * k)), max(1, round(h * k))),
                                                  interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
            self._detector.setInputSize((small.shape[1], small.shape[0]))
            _, rows = self._detector.detect(small)
            for row in [] if rows is None else rows:
                row = np.array(row, dtype=np.float32)
                row[:14] /= k
                x, y, bw, bh = (float(v) for v in row[:4])
                found.append(Face((x, y, x + bw, y + bh), float(row[14]), row[4:14].reshape(5, 2), row))
        out = []
        for f in sorted(found, key=lambda f: -f.det):
            if not any(_same_face(f.box, o.box) for o in out):
                out.append(f)
        return out

    def embed(self, img, face):
        """The unit vector of one face."""
        import numpy as np

        v = self._recogniser.feature(self._recogniser.alignCrop(img, face.row)).ravel().astype(np.float64)
        return v / max(float(np.linalg.norm(v)), 1e-9)


def load_engine():
    """The face engine; ProjectError naming what to run when the models are missing."""
    return Engine()


def cosine(a, b) -> float:
    import numpy as np

    return float(np.dot(a, b))


# ---------------------------------------------------------------- a person's photos and their line

def photos(root, name: str) -> list:
    """The photos of character `name` in its source/ folder."""
    folder = Path(root) / characters.CHARACTERS / name / SOURCE_DIR
    return characters.images_in(folder) if folder.is_dir() else []


class Photo(NamedTuple):
    path: str  # inside the film
    sha256: str
    px: int  # 0 when no face was found
    emb: object  # None when no face was found or it cannot be read
    passed_over: bool = False  # a smaller face was taken: the largest matches none of the person's other photos


@dataclass
class Line:
    """What a person's score is held to."""
    pass_: float
    check: float
    basis: str  # "leave-one-out over N photos" or "fixed, not calibrated"
    notes: list
    photos: tuple = ()  # the person's photos a score is taken against
    strays: tuple = ()  # those of their photos that do not match the others: until that is settled the line is in doubt


def _their_face(found: list, others: list) -> dict:
    """The face of one photo that is the person's, of the {"px", "emb"} found in it, largest and surest first: the first,
    unless it matches none of the `others` (the first face of each of their other photos) and another one does. So a
    large false detection, or someone else in front, does not stand in for them."""
    def best(face) -> float:
        return max((cosine(face["emb"], o["emb"]) for o in others), default=0.0)

    if not found:
        return {"px": 0, "emb": None}
    if best(found[0]) >= SAME_PERSON:
        return found[0]
    theirs = max((f for f in found if f["px"] >= MIN_PX), key=best, default=found[0])
    return theirs if best(theirs) >= SAME_PERSON else found[0]


def gallery(root: Path, name: str, engine) -> list:
    """The person's face in each photo of `name`, the faces of each photo taken from the cache when the photo and the
    models are unchanged. The cache keeps only the photos that are there now."""
    import numpy as np

    from story_shorts.review import imread

    root = Path(root)
    cache_file = root / CACHE
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
        known = dict(cache["found"].get(name, {})) if cache["engine"] == engine.id else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        known = {}
    paths, now = [], {}
    for path in photos(root, name):
        digest = _sha256(path)
        paths.append((path, digest))
        entry = known.get(digest)
        if entry is None:
            img = imread(path)
            found = [] if img is None else engine.detect(img) or engine.detect(img, RETRY_MIN)
            entry = [{"px": f.px, "emb": [round(float(v), 6) for v in engine.embed(img, f)]}
                     for f in sorted(found, key=lambda f: -f.px * f.px * f.det)]
        now[digest] = entry
    if now != known:
        def keep(data):
            if data.get("engine") != engine.id:
                data.clear()
            data.setdefault("engine", engine.id)
            data.pop("people", None)  # where one face a photo was kept, which an older version still asks for
            data.setdefault("found", {})[name] = now

        cache_file.parent.mkdir(parents=True, exist_ok=True)
        (cache_file.parent / ".gitignore").write_text("*\n", encoding="utf-8")
        records.update_json(cache_file, keep, default={}, kind=dict)

    found = [[{"px": f["px"], "emb": np.array(f["emb"], dtype=np.float64)} for f in now[d]] for _, d in paths]
    out = []
    for i, (path, digest) in enumerate(paths):
        others = [f[0] for j, f in enumerate(found) if j != i and f and f[0]["px"] >= MIN_PX]
        face = _their_face(found[i], others)
        out.append(Photo(path.relative_to(root).as_posix(), digest, face["px"], face["emb"],
                         bool(found[i]) and face is not found[i][0]))
    return out


def _alone(mine: list) -> dict:
    """{path: its best match} of one person's photos that match none of their other photos (a group photo where
    someone else's face is the largest)."""
    if len(mine) < 2:
        return {}
    best = {p.path: max(cosine(p.emb, q.emb) for q in mine if q is not p) for p in mine}
    return {path: score for path, score in best.items() if score < SAME_PERSON}


def calibrate(galleries: dict) -> dict:
    """{name: Line} for every person with at least one usable photo (a face of MIN_PX or more). A photo that matches
    none of the others is left out, of the line and of the scores, unless that would leave no photo."""
    usable = {n: [p for p in g if p.emb is not None and p.px >= MIN_PX] for n, g in galleries.items()}
    left_out = {}
    for name, mine in usable.items():
        alone = _alone(mine)
        if len(alone) < len(mine):
            left_out[name] = alone
            usable[name] = [p for p in mine if p.path not in alone]
    out = {}
    for name, mine in usable.items():
        if not mine:
            continue
        strays = list(left_out.get(name, ()))
        notes = [f"{name}: {path} does not match the other photos ({score:.2f}): is it them, alone? Crop it to their "
                 "face. It is left out of the line and of the scores"
                 for path, score in left_out.get(name, {}).items()]
        notes += [f"{name}: in {p.path} a smaller face is taken, since the largest does not match the other photos: "
                  "crop it to their face, or check the photo" for p in mine if p.passed_over]
        best = {}
        for p in mine:  # the best match of each photo among the person's other pictures
            others = [s for s in (cosine(p.emb, q.emb) for q in mine if q is not p) if s < DUPLICATE]
            if others:
                best[p.path] = max(others)
        if len(best) < 2:
            notes.append(f"{name}: add at least 2 different photos to source/ to calibrate the line")
            out[name] = Line(FIXED_PASS, SAME_PERSON, "fixed, not calibrated", notes, tuple(mine), tuple(strays))
            continue
        worst, floor = min(best.items(), key=lambda kv: kv[1])
        strangers = [cosine(p.emb, q.emb) for p in mine for n, g in usable.items() if n != name for q in g]
        ceil = max(strangers, default=UNKNOWN)
        pass_ = max(floor, SAME_PERSON)
        if floor < SAME_PERSON:
            strays.append(worst)
            notes.append(f"{name}: {worst} does not match the other photos ({floor:.2f}): is it them, alone? Crop it "
                         f"to their face. The line is held at {SAME_PERSON:.2f}")
        if ceil >= pass_:
            notes.append(f"{name}: the photos do not tell {name} from the others (a stranger reaches {ceil:.2f}), so "
                         "the score says little")
        out[name] = Line(pass_, min(pass_, (pass_ + ceil) / 2), f"leave-one-out over {len(best)} photos", notes,
                         tuple(mine), tuple(strays))
    return out


def verdict(score: float, px: int, line: Line) -> str:
    """"pass", "check" or "fail" against the line; "untrusted" for a face too small to score."""
    if px < MIN_PX:
        return "untrusted"
    return "pass" if score >= line.pass_ - SLACK else "check" if score >= line.check - SLACK else "fail"


# ---------------------------------------------------------------- one picture

class Judge:
    """The engine, the gaze reader and every person's photos and line, loaded once for a run."""

    def __init__(self, root, names=()):
        self.root = Path(root)
        self.engine = load_engine()
        self.reader = gaze.load_reader()
        every = dict.fromkeys([*sorted(film_facts.real_people(root)), *names])  # strangers for the others' lines
        self.galleries = {n: g for n in every if (g := gallery(self.root, n, self.engine))}
        self.lines = calibrate(self.galleries)

    def missing(self, name: str) -> "str | None":
        """Why `name` cannot be scored, or None."""
        if name in self.lines:
            return None
        where = f"{characters.CHARACTERS}/{name}/{SOURCE_DIR}/"
        if name not in self.galleries:
            return f"{name}: no photos in {where}, so likeness is not measured"
        return f"{name}: no photo in {where} shows a face of {MIN_PX} px or more, so likeness is not measured"

    def notes(self, names) -> list:
        out = []
        for n in names:
            why = self.missing(n)
            if why:
                out.append(why)
                continue
            line = self.lines[n]
            out.append(f"{n}: pass at {line.pass_:.2f}, check at {line.check:.2f} ({line.basis})")
            out += line.notes
        return out

    def _score(self, emb, name: str, exclude=()) -> "float | None":
        line = self.lines.get(name)
        mine = () if line is None else line.photos
        mine = [p for p in mine if p.sha256 not in exclude] or mine
        return max((cosine(emb, p.emb) for p in mine), default=None)

    def theirs(self, score: float, name: str) -> bool:
        """Whether a face that scores `score` may be called `name`'s: it reaches their check line. Under it, it is as
        likely a drawing, a toy or a stranger, and calling it theirs flags someone who may not even be in the picture."""
        return score >= self.lines[name].check - SLACK

    def _turned(self, img, face) -> list:
        """The embeddings of one face with its crop turned each way in TILTS. The detector places the five points badly
        on a head tilted far over, and a face aligned by them is not like itself."""
        import cv2

        left, top, right, bottom = face.box
        side = int(round(max(right - left, bottom - top) * 2))
        out = []
        for angle in TILTS:
            matrix = cv2.getRotationMatrix2D(((left + right) / 2, (top + bottom) / 2), angle, 1.0)
            matrix[:, 2] += (side / 2 - (left + right) / 2, side / 2 - (top + bottom) / 2)
            crop = cv2.warpAffine(img, matrix, (side, side), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            off = lambda f: (abs((f.box[0] + f.box[2] - side) / 2), abs((f.box[1] + f.box[3] - side) / 2))
            here = [f for f in self.engine.detect(crop)
                    if off(f)[0] < (right - left) * 0.35 and off(f)[1] < (bottom - top) * 0.35]
            if here:
                out.append(self.engine.embed(crop, min(here, key=lambda f: sum(off(f)))))
        return out

    def _scores(self, img, face, exclude=()) -> dict:
        """{name: score} of one face. A face that would fail against someone is read again with its crop turned, and a
        turn counts only when it lifts the face to that person's check line. Not tried on a face that reaches another
        person's pass line: whose it is is not in doubt."""
        emb = self.engine.embed(img, face)
        scores = {n: s for n in self.lines if (s := self._score(emb, n, exclude)) is not None}
        low = [n for n, s in scores.items() if not self.theirs(s, n)]
        if not low or face.px < MIN_PX or any(s >= self.lines[n].pass_ - SLACK for n, s in scores.items()):
            return scores
        for again in self._turned(img, face):
            for n in low:
                if self.theirs(score := self._score(again, n, exclude), n):
                    scores[n] = max(scores[n], score)
        return scores

    def faces(self, img, exclude=()) -> list:
        """Every face found, as (dict of what is reported, its score against each person)."""
        out = []
        for f in self.engine.detect(img):
            scores = self._scores(img, f, exclude)
            name = max((n for n, s in scores.items() if self.theirs(s, n)), key=scores.get, default=None)
            score = scores[name] if name else max(scores.values(), default=None)
            look = self.reader.look(img, f)
            if not name and scores and look["severity"]:  # there was someone to match, and it is none of them
                look = {**look, "severity": "low", "unmatched": True}
            out.append(({"box": [round(v, 1) for v in f.box], "px": f.px, "det": round(f.det, 3), "name": name,
                         "score": None if score is None else round(score, 3), "look": look}, scores))
        return out

    def _anothers(self, scores: dict, name: str) -> bool:
        """The face is clearly someone else's: under `name`'s check line and at another person's pass line. So a person
        who has left the picture is not scored on whoever is still in it."""
        if self.theirs(scores[name], name):
            return False
        return any(scores[n] >= line.pass_ - SLACK for n, line in self.lines.items() if n != name)

    def picture(self, img, expect=()) -> dict:
        """{"faces": [...], "people": {expected id: {"verdict", "score", "px"}}}. Each expected person takes the face
        most like their photos, no face twice and none that is clearly another person's. Verdicts: those of
        `verdict`, plus "turned away" (the head is too far round to compare), "not found" (no face left for them) and
        "no photos"."""
        found = self.faces(img)
        people = {n: {"verdict": "not found" if n in self.lines else "no photos", "score": None, "px": None}
                  for n in expect}
        pairs = sorted(((scores[n], n, i) for n in people if n in self.lines
                        for i, (_, scores) in enumerate(found) if not self._anothers(scores, n)), key=lambda x: -x[0])
        taken, done = set(), set()
        for score, name, i in pairs:
            if i in taken or name in done:
                continue
            taken.add(i)
            done.add(name)
            face = found[i][0]
            face["name"] = name if self.theirs(score, name) else face["name"]
            what = verdict(score, face["px"], self.lines[name])
            off = face["look"]["head_deg"]
            if what != "untrusted" and off > TURNED_DEG and (what != "pass" or off > SIDE_DEG):
                what = "turned away"
            people[name] = {"verdict": what, "score": round(score, 3), "px": face["px"]}
        return {"faces": [f for f, _ in found], "people": people}

    def reference(self, img, name: str, exclude=()) -> dict:
        """The score of a reference image of `name`, whose every face is theirs (a sheet shows several views): the
        median over the faces that can be compared. Those past TURNED_DEG that pass count only when there is no other:
        beside faces to the front they could only raise the median. `exclude` are the sha256 of the photos it was made from, so a crop
        of a photo is not compared with itself (unless it is the only one)."""
        import statistics

        judged, side, small, turned = [], [], [], 0
        for face, scores in self.faces(img, exclude):
            score, off = scores.get(name), face["look"]["head_deg"]
            if face["px"] < MIN_PX:
                small.append(face["px"])
            elif off <= TURNED_DEG:
                judged.append((score, face["px"]))
            elif off <= SIDE_DEG and verdict(score, face["px"], self.lines[name]) == "pass":
                side.append((score, face["px"]))
            else:
                turned += 1
        if judged := judged or side:
            score = statistics.median(s for s, _ in judged)
            px = max(p for _, p in judged)
            return {"verdict": verdict(score, px, self.lines[name]), "score": round(score, 3), "px": px,
                    "faces": len(judged)}
        what = "untrusted" if small else "turned away" if turned else "not found"
        return {"verdict": what, "score": None, "px": max(small, default=None), "faces": 0}


# ---------------------------------------------------------------- a clip

def clip_samples(clip, step: float = STEP_S):
    """(seconds, BGR frame) every `step` seconds of the clip."""
    import numpy as np

    media.require_ffmpeg()
    w, h = media.clip_size(clip)
    argv = media.decode_args(clip, filters=f"fps={1 / step:g}")
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        i = 0
        while len(data := p.stdout.read(w * h * 3)) == w * h * 3:
            yield round(i * step, 2), np.frombuffer(data, np.uint8).reshape(h, w, 3)
            i += 1
    if not i:
        raise ProjectError(f"no frame could be read from {Path(clip).name}")


def _spans(samples, step: float = STEP_S) -> list:
    """[(value, first, last)] of the runs of equal values in [(time, value)]."""
    out = []
    for t, value in samples:
        if out and out[-1][0] == value and t - out[-1][2] <= step * 1.5:
            out[-1] = (value, out[-1][1], t)
        else:
            out.append((value, t, t))
    return out


def _when(a: float, b: float) -> str:
    return f"{a:.2f}s" if a == b else f"{a:.2f}-{b:.2f}s"


def summarise(samples: list, line: "Line | None") -> dict:
    """One person over a clip from their [{"t", "verdict", "score", "px"}]: the median of the samples that could be
    compared and its verdict, the worst of them, and the longest run under the check line."""
    import statistics

    judged = [s for s in samples if s["verdict"] in ("pass", *BELOW)]
    out = {"samples": samples, "judged": len(judged),
           **{k: sum(s["verdict"] == v for s in samples) for k, v in
              (("untrusted", "untrusted"), ("turned_away", "turned away"), ("not_found", "not found"))}}
    if not judged:
        out.update(median=None, verdict="untrusted" if out["untrusted"] else samples[0]["verdict"] if samples else
                   "not found", worst=None, below_s=0.0, below_at=None)
        return out
    median = statistics.median(s["score"] for s in judged)
    worst = min(judged, key=lambda s: s["score"])
    runs = [(b - a + STEP_S, a) for v, a, b in _spans([(s["t"], s["verdict"] == "fail") for s in samples]) if v]
    longest = max(runs, default=(0.0, None), key=lambda r: r[0])
    out.update(median=round(median, 3), verdict=verdict(median, MIN_PX, line),
               worst={"t": worst["t"], "score": worst["score"]}, below_s=longest[0], below_at=longest[1])
    return out


def judge_clip(judge: Judge, clip, expect=()) -> dict:
    """{"step", "people": {id: summarise}, "looks": [{"t", "name", "severity", "basis", "off_deg"}],
    "faces": n}."""
    people = {n: [] for n in expect}
    looks, faces = [], 0
    for t, img in clip_samples(clip):
        got = judge.picture(img, expect)
        faces += len(got["faces"])
        for n in expect:
            people[n].append({"t": t, **got["people"][n]})
        looks += [{"t": t, "name": f["name"], **f["look"]} for f in got["faces"] if f["look"]["severity"]]
    return {"step": STEP_S, "faces": faces, "looks": looks,
            "people": {n: summarise(s, judge.lines.get(n)) for n, s in people.items()}}


def person_line(name: str, got: dict) -> str:
    """One person over a clip in words, with the times of each verdict."""
    runs = _spans([(s["t"], s["verdict"]) for s in got["samples"]])
    when = ", ".join(f"{v} {_when(a, b)}" for v, a, b in runs)
    if got["median"] is None:
        return f"{name}: not scored ({when})"
    return (f"{name}: median {got['median']:.2f} ({got['verdict']}) over {got['judged']} samples, lowest "
            f"{got['worst']['score']:.2f} at {got['worst']['t']:.2f}s; {when}")


# ---------------------------------------------------------------- flags

def _likeness_flag(name: str, what: str, score, at=None):
    """The flag of one verdict, or None for one that is not a finding. A score under the line is a lead to look at,
    so it is never more than medium."""
    from story_shorts.review import Flag

    if what == "fail":
        return Flag("likeness", "medium", f"{name} scores {score:.2f} against their photos, under the check line: "
                                          "compare the face with the photo", at)
    if what == "check":
        return Flag("likeness", "low", f"{name} scores {score:.2f} against their photos, under the pass line", at)
    if what == "untrusted":
        return Flag("likeness", "low", f"{name}'s face is under {MIN_PX} px, too small to score (not a pass): frame "
                                       "tighter", at)
    return None


def lens_flags(looks: list, to_camera=False, step: float = STEP_S, timed: bool = True) -> list:
    """A flag for each stretch in which a face looks into the lens, from `at` to `until` when `timed`. `to_camera`
    (True or character ids) is the shot's deliberate look: those faces are not judged, and nor is a face that cannot be
    named (an invented character, an animal, a poor likeness), which may be any of them. A look of a face that matched
    none of the people with photos is low: it may be a drawing or a stranger."""
    from story_shorts.review import Flag

    by_name = {}
    for look in looks:
        if not (meant_to_look(to_camera, look["name"]) if look["name"] else to_camera):
            by_name.setdefault(look["name"], []).append(look)
    out = []
    for name, mine in by_name.items():
        for a, b, worst in gaze.ranges(mine, step):
            who = name or "a face"
            how = (f"gaze {worst['off_deg']:.0f} deg off the lens" if worst["basis"] == "iris" else
                   f"head direction only, yaw only, the eyes are not read: {worst['off_deg']:.0f} deg off the lens")
            what = f"{who} looks into the lens" if worst["basis"] == "iris" else f"{who}'s head faces the lens"
            unmatched = ": it matches no one, so it may be a drawing or a stranger" if worst.get("unmatched") else ""
            hint = f" (deliberate? add {who} to the shot's \"to_camera\")" if name and to_camera else ""
            out.append(Flag("lens_look", worst["severity"],
                            f"{what}{' ' + _when(a, b) if timed else ''} ({how}){unmatched}{hint}",
                            a if timed else None, until=b if timed else None, who=name))
    return sorted(out, key=lambda f: f.at or 0)


def picture_flags(got: dict, to_camera=False, gaze_on: bool = True) -> list:
    out = [f for n, p in got["people"].items() if (f := _likeness_flag(n, p["verdict"], p["score"]))]
    if gaze_on:
        looks = [{"t": 0.0, "name": f["name"], **f["look"]} for f in got["faces"] if f["look"]["severity"]]
        out += lens_flags(looks, to_camera, timed=False)
    return out


def clip_flags(got: dict, to_camera=False) -> list:
    out = []
    for name, p in got["people"].items():
        if p["median"] is None:
            flag = _likeness_flag(name, p["verdict"], None)
        else:
            at = next((s["t"] for s in p["samples"] if s["verdict"] == p["verdict"]), None)
            flag = _likeness_flag(name, p["verdict"], p["median"], at)
            if (p["verdict"] != "fail" and p["below_s"] >= BELOW_RUN_S):
                out.append(_likeness_flag(name, "fail", p["worst"]["score"], p["below_at"]))
        if flag:
            out.append(flag)
    return out + lens_flags(got["looks"], to_camera, got["step"])


# ---------------------------------------------------------------- CLI

VIDEO = (".mp4", ".mov", ".webm", ".mkv")


def _resolve(root: Path, what: str) -> Path:
    for candidate in (Path(what), root / what):
        if candidate.is_file():
            return candidate.resolve()
    from story_shorts.check_frame import resolve_frame

    return resolve_frame(root, what)[1]


def check_faces(root, what: str, expect=()) -> Path:
    """Judge an image or a clip and write qc/faces/<name>.json and .md; returns the .md."""
    from story_shorts.review import imread, write_report

    root = Path(root)
    path = _resolve(root, what)
    for name in expect:
        if not (root / characters.CHARACTERS / name).is_dir():
            known = ", ".join(d.name for d in characters.character_dirs(root)) or "none"
            raise ProjectError(f"--expect {name}: there is no {characters.CHARACTERS}/{name}/; "
                               f"the characters are {known}")
    judge = Judge(root, expect)
    rel = path.relative_to(root.resolve()) if path.is_relative_to(root.resolve()) else Path(path.name)
    item = re.sub(r"[^\w.-]+", "_", rel.with_suffix("").as_posix())
    extra = {"source": rel.as_posix(), "gaze": judge.reader.basis}
    notes = [judge.reader.note, *judge.notes(expect)]
    if path.suffix.lower() in VIDEO:
        got = judge_clip(judge, path, expect)
        flags = clip_flags(got)
        notes += [person_line(n, p) for n, p in got["people"].items()]
        if not got["faces"]:
            notes.append("no face was found in the sampled frames")
    else:
        img = imread(path)
        if img is None:
            raise ProjectError(f"{rel.as_posix()} is not an image")
        got = judge.picture(img, expect)
        flags = picture_flags(got)
        for n, p in got["people"].items():
            score = "" if p["score"] is None else f" {p['score']:.2f}, {p['px']} px"
            notes.append(f"{n}: {p['verdict']}{score}")
        for f in got["faces"]:
            notes.append(f"face at {', '.join(f'{v:.0f}' for v in f['box'])} ({f['px']} px): "
                         f"{f['name'] or 'not named'}, head {f['look']['head_deg']:.0f} deg off the lens")
        if not got["faces"]:
            notes.append("no face was found")
    notes.append(LIMITS)
    extra.update(result=got, notes=notes)
    return write_report(root, "faces", item, flags, extra)


def register(sub) -> None:
    p = sub.add_parser("check-faces", help="Likeness of real people against their source/ photos, and looks into the "
                                           "lens, on an image or a clip (free, local).")
    p.add_argument("what", nargs="?", help="an image or clip (a path), or a frame job id")
    p.add_argument("--expect", metavar="IDS", help="the character folder names that should be in it, comma separated")
    p.add_argument("--setup", action="store_true",
                   help="download the face models (YuNet, MIT; SFace, Apache-2.0) and the optional iris model "
                        "(Apache-2.0) into the user's cache")


def run(args) -> int:
    if args.setup:
        setup()
        ok, note = gaze.available()
        print(note)
        if not args.what:
            return 0
    if not args.what:
        raise ProjectError("give an image or a clip (check-faces <image|clip> --expect <ids>), or --setup")
    root = find_root()
    expect = [n.strip() for n in (args.expect or "").split(",") if n.strip()]
    md = check_faces(root, args.what, expect)
    data = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    for note in data["notes"]:
        print(note)
    for f in data["flags"]:
        print(f"  {f['severity'].upper()} [{f['category']}] {f['text']}")
    print(f"Report: {md.relative_to(root).as_posix()}")
    return 0
