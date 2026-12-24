"""Retiming a piece of a clip to more frames by interpolating the in-between ones with a local model.

The engine (a local ComfyUI with the FILM model) is not built yet, so `available` says no and `retime` refuses.
Whatever needs new frames (a slow-down) asks `available` first and passes its reason on."""
from pathlib import Path

from story_shorts.project import ProjectError

NEEDS = "needs a local ComfyUI with the FILM model"


def available(root) -> "tuple[bool, str]":
    """(True, "") when frames can be interpolated for the film at `root`, else (False, why)."""
    return False, NEEDS


def retime(clip, first: int, count: int, out_n: int, out, root) -> Path:
    """Write to `out` the `count` frames of `clip` from frame `first` (0-based) as `out_n` frames, the in-between
    ones interpolated: picture only, in the clip's own colour tags; returns `out`. ProjectError when not
    `available`."""
    raise ProjectError(f"cannot retime {Path(clip).name}: it {NEEDS}")
