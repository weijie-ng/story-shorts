"""One check for every paid media result: does it match what the call asked for?

Every paid video or image passes through `check_video` or `check_image`. The result says what was asked, what came
back, and which properties are off (the keys of PROPS: shape, length, fps, audio, size; or "unreadable"). `Result.fields`
is the one record every spend line carries, so `status` rates the calls the same way for any model and task.

PROPS is the one table of what a paid video is judged on, and SETTABLE says, per task, whether the request can set
each property. A new property is one row in each; tests/test_conformance.py fails when a task or property is missing.

One rule for what happens next:
- A video of the wrong shape (or one that cannot be read) is refused: it is kept in _raw/, no take is logged, the
  command stops. The shape is the one property that cannot be fixed later for free.
- A property that is only off (a length, a frame rate, missing sound, an image's shape) is recorded and left to
  check-clip or check-frame, which rate it. The result is still usable, so it is never refused or retried.
- A pixel size is judged against the model record's own list (`sizes_px`: label, aspect, sizes the backend returns),
  for any model that has one: a miss is recorded as off "size" and never refused. A list marked "unverified" only notes
  a miss, and a model with no list for the label is "size not known", not judged.
- Retry: a request that can set the property (a frames take or an image job carries the aspect ratio) did set it,
  so a miss means the request changed: do not retry, run the doctor probe of the route the call took
  (`probe_command`). A request that cannot set it
  (an edit task refuses `aspect_ratio` and `duration`) misses by chance: one rerun is worth paying for, and the
  estimate budgets it. `can_retry` says which, from SETTABLE; `--retry-shape N` on `shot` and `edit` makes the rerun
  inside the budget the dry run quotes. See the camera skill.
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from story_shorts import check_frame, media, model_table
from story_shorts.project import ProjectError

SECONDS_TOL = 0.5  # a video this much longer or shorter than asked is off in length
PX_TOL = 2  # a size this many pixels off a listed one, in each side, is the listed one (media rounds to even sizes)
FPS_TOL = 0.5  # a frame rate this far from the film's is off (a variable-rate take of 23.8 fps average is not)
TASKS = ("restyle", "edit", "frames", "image")  # what a spend line's `task` can say
# The paid route each task runs on, which is the name of its `doctor --live --route` probe (doctor.PROBES). A new task
# joins here, and tests/test_conformance.py fails until it does and until its route has a probe.
TASK_ROUTE = {"restyle": "restyle", "edit": "restyle", "frames": "frames", "image": "image"}


def probe_command(task: str) -> str:
    """The command that probes the route `task` ran on, for the advice after a miss the request should not make."""
    return f"story-shorts doctor --live --route {TASK_ROUTE[task]}"


@dataclass(frozen=True)
class Prop:
    """One property a paid result is judged on. `asked` and `got` are the keys it uses in a spend line's asked and
    got; `probe(clip)` reads it from the video; `miss(asked, got, can_set)` says whether it is off (`can_set`: the
    request could set it). `refuse`: a miss keeps the result out of the film. `optional`: a probe that fails is
    skipped, not "unreadable". `newer`: spend lines written before the property joined the table do not hold it, so
    `status` counts only the calls that did."""
    label: str
    asked: str
    got: str
    refuse: bool
    probe: "Callable | None"
    miss: Callable
    optional: bool = False
    newer: bool = False
    advice: str = ""  # the retry note of a property that is not refused, when it is not the plain "recorded only" (`{command}` is the probe)


def _shape_miss(aspect, size, can_set) -> bool:
    w, h = (int(n) for n in size.split("x"))
    return not media.aspect_ok(w, h, aspect)


def _audio_miss(asked, got, can_set) -> bool:
    return not got if asked else (got and can_set)  # an unwanted track the request could not stop is harmless: the cut mutes it


PROPS = {
    "shape": Prop("shape", "aspect", "size", True, lambda c: "{}x{}".format(*media.clip_size(c)), _shape_miss),
    "length": Prop("length", "seconds", "seconds", False, lambda c: round(media.clip_duration(c), 2),
                   lambda asked, got, can_set: abs(got - asked) > SECONDS_TOL),
    "fps": Prop("frame rate", "fps", "fps", False, lambda c: round(media.clip_fps(c), 2),
                lambda asked, got, can_set: abs(got - asked) > FPS_TOL, optional=True, newer=True),
    "audio": Prop("sound", "audio", "audio", False, media.has_audio, _audio_miss, optional=True, newer=True),
    # No probe: the pixel size is the shape's `size`, judged against the model record's list by `_judge_px`.
    "size": Prop("pixel size", "size", "size", False, None, lambda asked, got, can_set: False,
                 advice="The backend returns its own sizes for a size label, so a miss means it changed them or the "
                        "label is wrong: do not retry; run {command}, which measures what it returns now."),
}

# Whether a request of each task can SET each property: True, False, MODEL when the video model's record says
# (VideoModel.sets_audio), or None when the property does not apply to the task (an image has no length, frame rate or
# sound). The pixel size is the backend's to decide, so no request sets it. A restyle or an edit takes everything from the clip it is sent; no backend has a frame-rate parameter. A new task or property joins here: the test fails until it does.
MODEL = "model"
SETTABLE = {
    "restyle": {"shape": False, "length": False, "fps": False, "audio": False, "size": False},
    "edit": {"shape": False, "length": False, "fps": False, "audio": False, "size": False},
    "frames": {"shape": True, "length": True, "fps": False, "audio": MODEL, "size": False},
    "image": {"shape": True, "length": None, "fps": None, "audio": None, "size": False},
}


def settable(task: str, prop: str, model=None) -> bool:
    """Whether a request of `task` sets `prop`. `model` is the VideoModel the call went to (for properties the model's
    record decides); without it a MODEL entry reads as not settable."""
    can = SETTABLE[task][prop]  # None (not applicable) reads as False
    return bool(getattr(model, "sets_audio", False)) if can == MODEL else bool(can)


_CHANCE = ("The request cannot set the shape, so a miss is by chance: budget one retry for each call of this kind "
           "and rerun with --retry-shape 1.")
_CHANGED = "The request sets the shape, so a miss means it changed: do not retry; run {command}, which {what}."
_SHAPE_RETRY = {
    "restyle": _CHANCE,
    "edit": _CHANCE,
    "frames": _CHANGED.format(command=probe_command("frames"),
                              what="sends the film's video model one short clip from a first frame"),
    "image": _CHANGED.format(command=probe_command("image"), what="makes one small image with the film's image model"),
}


def applies(task: str, prop: str) -> bool:
    """Whether `prop` is asked of a result of `task` at all."""
    return SETTABLE[task][prop] is not None


def can_retry(task: str, prop: str = "shape") -> bool:
    """Whether a miss on `prop` in a result of `task` is worth an automatic rerun: only a property that is refused
    and that the request cannot set (so the miss is by chance). Anything else is recorded, or means the request
    changed."""
    return PROPS[prop].refuse and not settable(task, prop)


def retry_refusal(task: str, prop: str = "shape") -> str:
    """Why a rerun of `task` is refused: the retry rule's text, for the error that names the flag."""
    return f"a rerun is only for a call whose request cannot set the {PROPS[prop].label}. " + retry_note(task, prop)


# A driver take has no rerun flag and its route no probe: the two pieces of advice an edit otherwise gets.
_DRIVER_NOTE = ("A driver take is never sent again on its own, and the driver route has no probe: look at the kept "
                "video, and pay for another take only on the user's yes.")


def retry_note(task: str, prop: str = "shape", driver: bool = False) -> str:
    """The retry rule for a task whose result missed `prop` (see the module docstring). A property that is not refused
    is recorded and left to check-clip, whatever the task. `driver`: the call was a driver take."""
    if driver and (PROPS[prop].refuse or PROPS[prop].advice):
        return _DRIVER_NOTE
    if PROPS[prop].refuse:
        return _SHAPE_RETRY[task]
    if PROPS[prop].advice:
        return PROPS[prop].advice.format(command=probe_command(task))
    return f"A {PROPS[prop].label} miss is recorded only: check-clip rates it, and it is never refused or retried."


@dataclass
class Result:
    asked: dict
    got: dict = field(default_factory=dict)
    off: list = field(default_factory=list)  # keys of PROPS, or "unreadable"
    refuse: bool = True  # a wrong shape is refused (a video); False when it is only recorded (an image)

    @property
    def refused(self) -> "str | None":
        """None when the result may be kept; else what came back ("640x360", or "unreadable") for a wrong shape."""
        if "unreadable" in self.off:
            return "unreadable"
        return self.got["size"] if self.refuse and any(PROPS[k].refuse for k in self.off) else None

    def detail(self, base: str) -> str:
        """The spend line's detail: `base`, plus a note when the result is refused. `status.spec_lines` reads this
        wording for log rows written before `task` existed; change both together."""
        size = self.refused
        return base if size is None else f"{base}; video was {size}, not {self.asked['aspect']}: wrong shape, no take logged"

    def fields(self, task: str, model: str, res: str = "") -> dict:
        """The keys every paid result's spend line records: what was asked, what came back, what is off."""
        out = {"task": task, "model": model, "asked": self.asked,
               "got": self.got, "off": self.off}
        if res:
            out["res"] = res
        return out


def check_video(clip, aspect: str, seconds: "float | None" = None, lenient: bool = False, *,
                audio: "bool | None" = None, task: "str | None" = None, model=None, res: str = "") -> Result:
    """Check a paid video against what the call asked for: the film's `aspect`, the `seconds` when given, the film's
    frame rate, and `audio` (True: sound wanted, False: muted) when given. A video that cannot be read is "unreadable"
    (nothing shows its shape is right), unless `lenient`: that is for recovering a take with no ffmpeg on the machine,
    where it prints a warning and lets the video through. `task` and `model` (the VideoModel) say whether the request
    could set the sound; without `task` nothing is assumed settable. `res` is the resolution label: when the model's
    record lists the sizes it returns for it, the size is judged against the list. Only the shape refuses (see the module docstring)."""
    asked = {"aspect": aspect, **({"seconds": seconds} if seconds is not None else {})}
    if not lenient:
        asked["fps"] = media.FPS
        if audio is not None:
            asked["audio"] = audio
    try:
        got: dict = {}
        off = []
        for name, prop in PROPS.items():
            if prop.probe is None or prop.asked not in asked:
                continue
            try:
                got[prop.got] = prop.probe(clip)
            except ProjectError:
                if not prop.optional:
                    raise
                continue
            if prop.miss(asked[prop.asked], got[prop.got], bool(task) and settable(task, name, model)):
                off.append(name)
        _judge_px(model, res, aspect, got.get("size"), asked, got, off)
        return Result(asked, got, off)
    except ProjectError as e:
        if lenient:
            print(f"warning: could not check the shape of {Path(clip).name} ({e}); run check-clip on it")
            return Result(asked)
        return Result(asked, {}, ["unreadable"])


def _judge_px(rec, label: str, aspect: str, size: "str | None", asked: dict, got: dict, off: list) -> None:
    """Judge a result's pixel `size` ("WxH") against the sizes the model record `rec` lists for the size or resolution
    `label` at `aspect` (see the module docstring). Nothing happens without a record, a label or a size, so a model
    with no list at all keeps the shape-only check (so does a legacy record). Fills `asked`, `got` and `off` in place."""
    if rec is None or not label or not size or not rec.sizes_px or getattr(rec, "legacy", False):
        return
    asked["size"] = label
    listed = model_table.listed_px(rec, label, aspect)
    if not listed:
        got["size_known"] = False
        return
    asked["expected_px"] = [f"{w}x{h}" for w, h in listed]
    w, h = (int(n) for n in size.split("x"))
    if any(abs(w - lw) <= PX_TOL and abs(h - lh) <= PX_TOL for lw, lh in listed):
        return
    if rec.px_source == model_table.UNVERIFIED:
        got["size_unverified"] = True  # a list nobody has measured only notes a miss
    else:
        off.append("size")


def check_image(width: int, height: int, aspect: str, model=None, size: str = "") -> Result:
    """Check a paid image against the `aspect` asked for. A wrong shape is recorded, not refused: the image is
    saved, and check-frame flags it. Image models return their own native sizes (572 x 1024 for 9:16), so the shape
    rule is check-frame's, a few percent of slack, not a video's 1 px. `model` (the ImageModel record) and the `size`
    label ("2K") also judge the pixel size against the sizes the record lists (see `_judge_px`)."""
    off = [] if check_frame.has_shape((width, height), aspect) else ["shape"]
    asked, got = {"aspect": aspect}, {"size": f"{width}x{height}"}
    _judge_px(model, size, aspect, got["size"], asked, got, off)
    return Result(asked, got, off, refuse=False)
