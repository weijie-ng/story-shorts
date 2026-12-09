"""One check for every paid media result: does it match what the call asked for?

Every paid video or image passes through `check_video` or `check_image`. The result says what was asked, what came
back, and which properties are off ("shape", "length", "unreadable"). `Result.fields` is the one record every
spend line carries, so `status` rates the calls the same way for any model and task.

One rule for what happens next:
- A video of the wrong shape (or one that cannot be read) is refused: it is kept in _raw/, no take is logged, the
  command stops. The shape is the one property that cannot be fixed later for free.
- A property that is only off (a length, an image's shape) is recorded and left to check-clip or check-frame, which
  rate it. The result is still usable, so it is never refused.
- Retry: a request that can set the property (a frames take or an image job carries the aspect ratio) did set it,
  so a miss means the request changed: do not retry, run `story-shorts doctor --live`. A request that cannot set it
  (an edit task refuses `aspect_ratio` and `duration`) misses by chance: one rerun is worth paying for, and the
  estimate budgets it. See the camera skill.
"""
from dataclasses import dataclass, field
from pathlib import Path

from story_shorts import check_frame, media
from story_shorts.project import ProjectError

SECONDS_TOL = 0.5  # a video this much longer or shorter than asked is off in length
TASKS = ("restyle", "edit", "frames", "image")  # what a spend line's `task` can say


_RETRY = {
    "restyle": "The request cannot set the shape, so a miss is by chance: budget one retry for each call of this kind.",
    "edit": "The request cannot set the shape, so a miss is by chance: budget one retry for each call of this kind.",
    "frames": "The request sets the shape, so a miss means it changed: do not retry; run story-shorts doctor --live.",
    "image": "The job sets the shape, so a miss means it changed: do not retry; check the job's aspect and model.",
}


def retry_note(task: str) -> str:
    """The retry rule for a task whose result came back in the wrong shape (see the module docstring)."""
    return _RETRY[task]


@dataclass
class Result:
    asked: dict
    got: dict = field(default_factory=dict)
    off: list = field(default_factory=list)  # "shape", "length", "unreadable"
    refuse: bool = True  # a wrong shape is refused (a video); False when it is only recorded (an image)

    @property
    def refused(self) -> "str | None":
        """None when the result may be kept; else what came back ("640x360", or "unreadable") for a wrong shape."""
        if "unreadable" in self.off:
            return "unreadable"
        return self.got["size"] if "shape" in self.off and self.refuse else None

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


def check_video(clip, aspect: str, seconds: "float | None" = None, lenient: bool = False) -> Result:
    """Check a paid video against the film's `aspect` and, when given, the `seconds` asked for. A video that cannot
    be read is "unreadable" (nothing shows its shape is right), unless `lenient`: that is for recovering a take with
    no ffmpeg on the machine, where it prints a warning and lets the video through."""
    asked = {"aspect": aspect, **({"seconds": seconds} if seconds is not None else {})}
    try:
        w, h = media.clip_size(clip)
        got: dict = {"size": f"{w}x{h}"}
        off = [] if media.aspect_ok(w, h, aspect) else ["shape"]
        if seconds is not None:
            got["seconds"] = round(media.clip_duration(clip), 2)
            if abs(got["seconds"] - seconds) > SECONDS_TOL:
                off.append("length")
        return Result(asked, got, off)
    except ProjectError as e:
        if lenient:
            print(f"warning: could not check the shape of {Path(clip).name} ({e}); run check-clip on it")
            return Result(asked)
        return Result(asked, {}, ["unreadable"])


def check_image(width: int, height: int, aspect: str) -> Result:
    """Check a paid image against the `aspect` asked for. A wrong shape is recorded, not refused: the image is
    saved, and check-frame flags it. Image models return their own native sizes (572 x 1024 for 9:16), so the shape
    rule is check-frame's, a few percent of slack, not a video's 1 px."""
    off = [] if check_frame.has_shape((width, height), aspect) else ["shape"]
    return Result({"aspect": aspect}, {"size": f"{width}x{height}"}, off, refuse=False)
