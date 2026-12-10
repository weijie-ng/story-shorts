"""What each video model can do: one record per model, read by `shot`, `spend`, `edit`, `timing` and `doctor`.

Omni (the default) has the values story-shorts always used. A "/" in [models] video means a model on OpenRouter;
HappyWan is the one story-shorts knows."""
import dataclasses
from dataclasses import dataclass

from story_shorts.project import DEFAULT_MODELS, ProjectError


@dataclass(frozen=True)
class VideoModel:
    family: str               # "Omni" or "HappyWan": the word in messages
    min_s: int                # shortest clip
    max_s: int                # longest clip
    max_two_frames_s: int     # longest clip with a start AND an end frame
    max_images: int           # images in one call (frames count toward it)
    resolutions: tuple        # what --res accepts
    test_res: str             # the cheap resolution, and the --res default
    keeper_res: str
    frames_with_refs: bool    # may one call send frames AND references
    set_ref_refusal: str      # why a location (set) reference is refused; "" when it may be sent
    long_wait: bool           # a take can run for many minutes: say so, and run it in the background
    max_prompt_chars: "int | None"  # advice only; nothing refuses on it
    price_slug: str           # "" for Omni; the [prices] key is video_<slug><res>_per_s
    res_message: str          # the text after "Unsupported resolution 'x'. "
    cuts_in_take: bool = False       # the model can cut between shots inside one take (a "grouped" take)
    group_max_shots: int = 0         # PROVISIONAL: most shots in one grouped take; 0 when cuts_in_take is False
    group_min_shot_s: int = 3        # PROVISIONAL: a shot in a group is at least this long
    group_max_s: int = 0             # PROVISIONAL: longest grouped take that held identity in its last piece; 0 until the
                                     # live test sets it (the model's longest clip then bounds a group)
    cut_tol_s: float = 0.5           # PROVISIONAL: a cut this far off its plan is reported; set from the live test
    sets_audio: bool = False         # the request can say whether the clip carries sound (generate_audio)
    cut_search_s: float = 1.0        # PROVISIONAL: the split looks this far either side of a planned cut


# Provisional, set from the live test in tests/live/test_group_takes.py (see camera/references/happywan-facts.md).
PROVISIONAL_GROUP_SHOTS = 4
PROVISIONAL_GROUP_MIN_SHOT_S = 3

OMNI = VideoModel("Omni", 3, 15, 10, 6, ("360p", "720p"), "360p", "720p", True, "which makes Omni drift or dissolve toward its view", False, None, "",
                  "Omni's top resolution is 720p; use 360p or 720p.")
HAPPYWAN = VideoModel("HappyWan", 2, 45, 45, 50, ("480p", "720p"), "480p", "720p", False, "which story-shorts has not tried with HappyWan", True,
                      25000, "happywan_", "HappyWan runs at 480p or 720p here; use one of them.",
                      cuts_in_take=True, sets_audio=True, group_max_shots=PROVISIONAL_GROUP_SHOTS,
                      group_min_shot_s=PROVISIONAL_GROUP_MIN_SHOT_S)
# Every model on OpenRouter that story-shorts knows: one record each. A model on the Gemini API is Omni.
OPENROUTER_MODELS = {"alibaba/happywan": dataclasses.replace(HAPPYWAN, price_slug="happywan_"),
                     "alibaba/happywan-prime": dataclasses.replace(HAPPYWAN, price_slug="happywan_prime_")}


def on_openrouter(name: str) -> bool:
    """Is this model served through OpenRouter? A "/" in the name says so."""
    return "/" in name


def video_model(name: str) -> VideoModel:
    """The record for a [models] video value: no "/" is Omni, else the OpenRouter model's own record."""
    if not on_openrouter(name):
        return OMNI
    if name not in OPENROUTER_MODELS:
        raise ProjectError(f"[models] video = {name!r} is not a model story-shorts can run on OpenRouter; "
                           f"use one of {', '.join(repr(m) for m in OPENROUTER_MODELS)}")
    return OPENROUTER_MODELS[name]


def video_model_for(cfg, route: str) -> VideoModel:
    """The record for a shot's route: a Blender shot is an Omni restyle, a Frames shot uses the film's video model."""
    if route == "blender":
        return OMNI
    model = video_model(cfg.models["video"])
    if cfg.backend == "gflow" and model is not OMNI:
        raise ProjectError(f'backend = "gflow" runs Omni only, but [models] video is "{cfg.models["video"]}"; '
                           'set backend = "api", or use an Omni model')
    return model


def edit_model(cfg) -> str:
    """The Omni model that restyles and edits: the film's video model, or the default when that is on OpenRouter."""
    name = cfg.models["video"]
    return DEFAULT_MODELS["video"] if on_openrouter(name) else name


def omni_cfg(cfg):
    """`cfg` itself on an Omni film; else a copy whose video model is the Omni one that restyles and edits."""
    if not on_openrouter(cfg.models["video"]):
        return cfg
    return dataclasses.replace(cfg, models={**cfg.models, "video": edit_model(cfg)})
