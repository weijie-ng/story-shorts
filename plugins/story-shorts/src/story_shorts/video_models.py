"""What each video model can do: the records are in `model_table`; this module reads them for `shot`, `spend`, `edit`,
`timing` and `doctor`.

Omni (the default) has the values story-shorts always used. HappyWan, on OpenRouter, is the other one story-shorts
knows. A record's backend id says where a model runs, never its name."""
import dataclasses

from story_shorts import model_table
from story_shorts.model_table import (HAPPYWAN, OMNI, PROVISIONAL_GROUP_MIN_SHOT_S, PROVISIONAL_GROUP_SHOTS,  # noqa: F401
                                      VideoModel)
from story_shorts.project import ProjectError


def video_model(name: str) -> VideoModel:
    """The record for a [models] video value. A name with no record is read as Omni; an unknown "/" name raises."""
    try:
        return model_table.video_model(name)
    except model_table.UnknownModel as e:
        raise ProjectError(f"[models] video = {e}") from None


ROLES = ("frames", "restyle", "driver")  # what a record's `roles` may hold; each route needs a model with its role
ROUTE_ROLE = {"blender": "restyle", "frames": "frames", "driver": "driver"}  # a shot's route -> that role


def restyles(name: str) -> bool:
    """Can this video model restyle and edit a clip? A model whose record lacks the role cannot."""
    return "restyle" in video_model(name).roles


def restyle_model(cfg) -> str:
    """The model that restyles and edits: the film's video model when its record has the restyle role, else the first
    record in the table that has it (today Omni, the default)."""
    name = cfg.models["video"]
    if restyles(name):
        return name
    return model_table.first_with_role("restyle")


def restyle_record(cfg) -> VideoModel:
    """The record of the model that restyles and edits: its resolutions, length range, image cap and edit prices."""
    return video_model(restyle_model(cfg))


def driver_model(cfg) -> str:
    """The model that edits a driver shot's render: [models] driver (HappyWan when unset). A model that cannot, or a
    name with no record (a typo must not send a paid take to another model), is a ProjectError that names the known
    ones that can."""
    name = cfg.models.get("driver") or model_table.DEFAULT_DRIVER_MODEL
    record = model_table.VIDEO_MODELS.get(name)
    if record is None or "driver" not in record.roles:
        able = ", ".join(repr(n) for n, r in model_table.VIDEO_MODELS.items() if "driver" in r.roles)
        raise ProjectError(f"[models] driver = {name!r} cannot edit a driver video; use one of {able}")
    return name


def driver_record(cfg) -> VideoModel:
    """The record of `driver_model`: its resolutions, length range, image cap and edit prices."""
    return video_model(driver_model(cfg))


def input_seconds(rec: VideoModel, clip) -> int:
    """The whole seconds of a clip sent for a restyle or an edit. A model that takes whole seconds only refuses a clip
    that is not (ProjectError, in the model's family name); any other is measured to the nearest second."""
    from story_shorts import media

    if rec.whole_seconds_in:
        return media.whole_seconds(clip, family=rec.family)
    return round(media.clip_duration(clip))


def restyle_cfg(cfg):
    """`cfg` itself when the film's video model restyles; else a copy whose video model is the one that does."""
    name = restyle_model(cfg)
    return cfg if name == cfg.models["video"] else dataclasses.replace(cfg, models={**cfg.models, "video": name})


def video_model_for(cfg, route: str) -> VideoModel:
    """The record for a shot's route: a Blender shot is a restyle (see `restyle_record`), a driver shot an edit by the
    driver model (`driver_record`), and a Frames shot uses the film's video model."""
    key = "driver" if route == "driver" else "video"
    model = (restyle_record(cfg) if route == "blender" else driver_record(cfg) if route == "driver"
             else video_model(cfg.models["video"]))
    if cfg.backend == "gflow" and model.backend != OMNI.backend:
        name = driver_model(cfg) if route == "driver" else cfg.models["video"]
        other = "" if route == "driver" else ", or use an Omni model"  # a driver take is never sent to Omni
        raise ProjectError(f'backend = "gflow" runs Omni only, but [models] {key} is "{name}"; '
                           f'set backend = "api"{other}')
    return model
