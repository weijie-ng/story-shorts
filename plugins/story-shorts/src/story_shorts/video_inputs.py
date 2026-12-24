"""Which images may go to a video model, in one place.

Some images exist for a reviewer or a human, never for a video call: a colour-script key image, a location's colour
keys, a QC render or contact sheet, a Blender still, the style guide. A set (location) reference is a different
case: a video model may take it, but it makes the take drift toward its view, so some models refuse it and every
frames call leaves it out. Both rules live here, so every route (clay restyle, frames, references, group, a lone
retake in a group, edit) and every backend asks the same table.

An image made for review only joins by adding one row to REVIEW_ONLY, with a sample path: the tests send each row's
sample through every route and fail if it is sent. Only images are judged: a clay clip sent for a restyle is a video
input and stays. `guard` is the last check, just before a call. `V1` is the advice `prompts` prints when a shot or
group lists one in its attach."""
import fnmatch
import posixpath
from pathlib import Path
from typing import NamedTuple

from story_shorts import folders, look_light
from story_shorts.project import ProjectError
from story_shorts.prompt_check_types import Check

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


class Row(NamedTuple):
    pattern: str  # a glob on the project-relative path without the image suffix; `*` also crosses folders
    reason: str  # why a video model never gets it
    sample: str  # a path that matches, as a shot's "attach" lists it (under 02_references/, no .png)


REVIEW_ONLY = (
    Row(f"{look_light.COLOUR_KEY_DIR}/*", "a colour-script key image, made for the reviewer",
        "style/colour-script/cold-night"),
    Row(f"{folders.LOCATIONS}/*/{Path(look_light.COLOUR_KEYS_IMAGE).stem}", "a location's colour keys, made for the reviewer",
        f"{folders.LOCATIONS_DIR}/attic/color-keys"),
    Row(f"{folders.STYLE}/style-guide", "the style guide, a palette and material sheet made for people",
        "style/style-guide"),
    Row(f"{folders.QC}/*", "a QC render, overlay or contact sheet, made for the reviewer", f"../{folders.QC}/clips/S01_T01"),
    Row(f"{folders.BLENDER}/*", "a Blender still or render, an input to image jobs and never to a video call",
        f"../{folders.BLENDER}/shots/S01_clay"),
)
SET_REFS = (folders.LOCATIONS,)  # folders under 02_references/ whose images fix a set and make a take drift
SET_REASON = "a set reference makes the model drift or dissolve toward its view"

_ROOTS = (folders.REFERENCES, folders.QC, folders.BLENDER)


def _relative(name: str) -> str:
    """`name` as a project-relative path without the image suffix and without `./`, `..` or backslashes. A name that
    starts at no known top folder is read as under 02_references/ (the form shots.json uses)."""
    path = posixpath.normpath(str(name).replace("\\", "/"))
    stem, ext = posixpath.splitext(path)
    if ext.lower() in IMAGE_SUFFIXES:
        path = stem
    while path.startswith("../"):  # `02_references/../qc/x` is `qc/x`, and a name under 02_references/ may climb out of it
        path = path[3:]
    path = path.lstrip("/")
    return path if path.split("/", 1)[0] in _ROOTS else f"{folders.REFERENCES}/{path}"


def classify(name: str) -> "tuple | None":
    """None when a video model may be sent `name`; else ("review", reason) or ("set", reason). `name` is any form a
    prompt file (`02_references/x.png`), shots.json (`x`) or a path uses. A review-only row wins over a set."""
    rel = _relative(name).lower()
    for row in REVIEW_ONLY:
        if fnmatch.fnmatchcase(rel, row.pattern.lower()):
            return "review", row.reason
    if any(rel.startswith(f"{s.lower()}/") for s in SET_REFS):
        return "set", SET_REASON
    return None


def is_set(name: str) -> bool:
    found = classify(name)
    return found is not None and found[0] == "set"


def split(names, keep_sets: bool = False) -> tuple:
    """(sendable, sets, review) for `names`, each in order. `review` holds (name, reason). With `keep_sets` a set
    reference stays in `sendable` (the caller refuses or sends it by the model's capabilities); otherwise it is
    left out and listed in `sets`."""
    sendable, sets, review = [], [], []
    for n in names:
        found = classify(n)
        if found is None or (found[0] == "set" and keep_sets):
            sendable.append(n)
        elif found[0] == "set":
            sets.append(n)
        else:
            review.append((n, found[1]))
    return sendable, sets, review


def characters_first(names) -> list:
    """`names` with the character images first, each part in its own order: the order in which references are sent
    after frames or a clay, so the model's image cap drops props before characters."""
    return sorted(names, key=lambda n: "/characters/" not in "/" + str(n).replace("\\", "/"))


def review_note(sid: str, review: list) -> str:
    """The note `shot` prints for images it leaves out because they are made for review, or "" for none."""
    if not review:
        return ""
    return (f"note: {sid} never sends an image made for review, so these are left out: "
            + ", ".join(f"{n} ({why})" for n, why in review))


def classify_path(root, path) -> "tuple | None":
    """`classify` for a file path, absolute or relative to the project. A file outside the project is not judged."""
    p = Path(path)
    if p.is_absolute():
        try:
            p = p.resolve().relative_to(Path(root).resolve())
        except ValueError:
            return None
    return classify(p.as_posix())


def guard(root, paths) -> None:
    """Raise ProjectError when an image about to go to a video call is one made for review only. The last check, after
    each route has left such images out: it fails loud if a route forgot to."""
    for p in paths:
        if Path(p).suffix.lower() not in IMAGE_SUFFIXES:
            continue
        found = classify_path(root, p)
        if found and found[0] == "review":
            raise ProjectError(f"{Path(p).name} is not sent to a video model: it is {found[1]}")


CHECKS = [
    Check("V1", "video", "any",
          "camera skill, attach: an image made for review only is never sent to a video model; `story-shorts shot` leaves it out",
          "advice", {"attach": [REVIEW_ONLY[0].sample]}),
]


class Rules:
    """V1: a shot's, a group's or a member's attach lists an image made for review only. Reads every shot, so a
    member's list is read with its shot; a group's own list is read in `group`."""

    def __init__(self, root, spec: dict):
        self.root, self.spec = root, spec

    @staticmethod
    def _message(names) -> list:
        from story_shorts.prompt_check_types import Finding

        return [Finding(f"attach lists {n}, {why}; `story-shorts shot` leaves it out, so take it out of attach "
                        "(the look and light reach the take through STYLE and LIGHTING)", "V1")
                for n in names if isinstance(n, str) and (f := classify(n)) and f[0] == "review" for why in [f[1]]]

    def shot(self, raw: dict, shot: dict, texts: dict, route: str) -> list:
        attach = shot.get("attach")
        return self._message(attach) if isinstance(attach, list) else []

    def group(self, gid: str, prompt: str) -> list:
        groups = self.spec.get("groups")
        one = groups.get(gid) if isinstance(groups, dict) else None
        attach = one.get("attach") if isinstance(one, dict) else None
        return self._message(attach) if isinstance(attach, list) else []
