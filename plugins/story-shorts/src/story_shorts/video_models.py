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


ROLES = ("frames", "restyle")  # what a record's `roles` may hold; each route of a shot needs a model with the role it uses
ROUTE_ROLE = {"blender": "restyle", "frames": "frames"}  # a shot's route -> the role of the model that serves it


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
    """The record for a shot's route: a Blender shot is a restyle (see `restyle_record`), a Frames shot uses the
    film's video model."""
    model = restyle_record(cfg) if route == "blender" else video_model(cfg.models["video"])
    if cfg.backend == "gflow" and model.backend != OMNI.backend:
        raise ProjectError(f'backend = "gflow" runs Omni only, but [models] video is "{cfg.models["video"]}"; '
                           'set backend = "api", or use an Omni model')
    return model
