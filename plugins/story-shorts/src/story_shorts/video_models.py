"""What each video model can do: the records are in `model_table`; this module reads them for `shot`, `spend`, `edit`,
`timing` and `doctor`.

Omni (the default) has the values story-shorts always used. HappyWan, on OpenRouter, is the other one story-shorts
knows. A record's backend id says where a model runs, never its name."""
import dataclasses

from story_shorts import model_table
from story_shorts.model_table import (HAPPYWAN, OMNI, PROVISIONAL_GROUP_MIN_SHOT_S, PROVISIONAL_GROUP_SHOTS,  # noqa: F401
                                      VideoModel)
from story_shorts.project import DEFAULT_MODELS, ProjectError


def video_model(name: str) -> VideoModel:
    """The record for a [models] video value. A name with no record is read as Omni; an unknown "/" name raises."""
    try:
        return model_table.video_model(name)
    except model_table.UnknownModel as e:
        raise ProjectError(f"[models] video = {e}") from None


def video_model_for(cfg, route: str) -> VideoModel:
    """The record for a shot's route: a Blender shot is an Omni restyle, a Frames shot uses the film's video model."""
    if route == "blender":
        return OMNI
    model = video_model(cfg.models["video"])
    if cfg.backend == "gflow" and model.backend != OMNI.backend:
        raise ProjectError(f'backend = "gflow" runs Omni only, but [models] video is "{cfg.models["video"]}"; '
                           'set backend = "api", or use an Omni model')
    return model


def restyles(name: str) -> bool:
    """Can this video model restyle and edit a clip? A model whose record lacks the role cannot."""
    return "restyle" in video_model(name).roles


def edit_model(cfg) -> str:
    """The model that restyles and edits: the film's video model, or the default when that cannot restyle."""
    name = cfg.models["video"]
    return name if restyles(name) else DEFAULT_MODELS["video"]


def omni_cfg(cfg):
    """`cfg` itself when the film's video model restyles; else a copy whose video model is the one that does."""
    if restyles(cfg.models["video"]):
        return cfg
    return dataclasses.replace(cfg, models={**cfg.models, "video": edit_model(cfg)})
