"""The model table: one record per model, the only place a model's backend, key, limits and prices are declared.

Pure data, so `project` can import it. A consumer asks `video_model(name)` or `image_model(name)` and reads the record;
it never reads the name. A new model joins by one record here and, when it runs on a new provider, one backend
registered in `backends.BACKENDS`. A name with no record keeps working through a legacy fallback (see below)."""
from dataclasses import dataclass, field, replace

GEMINI_KEY = "GEMINI_API_KEY"
OPENROUTER_KEY = "OPENROUTER_API_KEY"
UNVERIFIED = "unverified"  # a px_source: the list was not read from the vendor's docs or measured, so a miss is only noted
PRICE_SIZE = "2K"  # the image size that the flat [prices] image stands for
DEFAULT_IMAGE_MODEL = "gemini-nano-banana-3"  # the image model a new film names; its PRICE_SIZE price is the template's [prices] image
DEFAULT_DRIVER_MODEL = "alibaba/happywan"  # [models] driver when a film names none
DEFAULT_MUSIC_MODEL = "lyria-4"  # [models] music: `story-shorts music`, on the Gemini API


class UnknownModel(ValueError):
    """A video model name that has no record and cannot be read through the legacy fallback."""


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
    cut_search_s: float = 1.0        # PROVISIONAL: the split looks this far either side of a planned cut
    whole_seconds_in: bool = False   # the restyle role takes a clip input only in whole seconds (a clay is padded to them)
    sets_audio: bool = False         # the request can say whether the clip carries sound (generate_audio)
    # an edit takes its source video as a public https URL only, and the output follows the source: the request carries
    # no duration, aspect or size
    edit_needs_url: bool = False
    backend: str = "gemini-omni"     # the id of the backend that runs it (a key of backends.BACKENDS)
    key_env: str = GEMINI_KEY        # the .env key that backend needs
    # what it can do: "frames" (a start/end-frame take), "restyle" (a clay in), "driver" (edits a textured driver video)
    roles: frozenset = frozenset({"frames", "restyle"})
    label: str = ""                  # the model's name in docs and [prices] comments ("HappyWan Prime")
    prices: dict = field(default_factory=dict)       # resolution -> estimated US$ per second of a generation
    # resolution -> estimated US$ per SOURCE second of a restyle, edit or driver take; {} without "restyle" or "driver"
    edit_prices: dict = field(default_factory=dict)
    provisional: tuple = ()          # ("edit", "720p"): prices not yet measured, named so in the docs
    sizes_px: dict = field(default_factory=dict)     # resolution -> aspect -> tuple of (w, h) the backend returns; {} when not known
    px_source: str = UNVERIFIED      # where sizes_px came from: "google docs", "measured on N videos" or UNVERIFIED


@dataclass(frozen=True)
class ImageModel:
    backend: str            # the id of the backend that runs it
    key_env: str            # the .env key that backend needs
    family: str             # the word in messages (the prompt rules are keyed by `backend`, see prompt_checks.image_family)
    max_refs: int           # reference images one call takes; 0 when unknown (nothing is refused)
    aspects: tuple          # the aspects the model accepts; () when unknown (nothing is refused)
    sizes: dict = field(default_factory=dict)  # size label -> US$ per image; {} when unknown (the flat [prices] image is used)
    legacy: bool = False    # no record: read through the fallback
    sizes_px: dict = field(default_factory=dict)  # size label -> aspect -> tuple of (w, h) the backend returns; {} when not known
    px_source: str = UNVERIFIED  # where sizes_px came from: "google docs", "measured on N images" or UNVERIFIED


# Provisional, set from the live test in tests/live/test_group_takes.py (see camera/references/happywan-facts.md).
PROVISIONAL_GROUP_SHOTS = 4
PROVISIONAL_GROUP_MIN_SHOT_S = 3

OMNI = VideoModel("Omni", 3, 15, 10, 6, ("360p", "720p"), "360p", "720p", True, "which makes Omni drift or dissolve toward its view", False, None, "",
                  "story-shorts runs Omni at 360p or 720p; use one of them.",
             whole_seconds_in=True, label="Omni", prices={"360p": 0.023, "720p": 0.07}, edit_prices={"360p": 0.036, "720p": 0.11},
             provisional=(("edit", "720p"),))
HAPPYWAN = VideoModel("HappyWan", 2, 45, 45, 50, ("480p", "720p"), "480p", "720p", False, "which story-shorts has not tried with HappyWan", True,
                      25000, "happywan_", "HappyWan runs at 480p or 720p here; use one of them.",
                      cuts_in_take=True, sets_audio=True, edit_needs_url=True, group_max_shots=PROVISIONAL_GROUP_SHOTS,
                      group_min_shot_s=PROVISIONAL_GROUP_MIN_SHOT_S,
                      backend="openrouter-video", key_env=OPENROUTER_KEY, roles=frozenset({"frames", "driver"}))

VIDEO_MODELS = {
    "gemini-omni-1.2-flash": OMNI,
    # HappyWan on OpenRouter (the catalog's duration_seconds_* prices); a take's real cost is the poll's usage.cost.
    # An edit bills the input video too, so its price per source second is input plus output.
    "alibaba/happywan": replace(HAPPYWAN, price_slug="happywan_", label="HappyWan",
                                prices={"480p": 0.05, "720p": 0.10}, edit_prices={"480p": 0.10, "720p": 0.20}),
    "alibaba/happywan-prime": replace(HAPPYWAN, price_slug="happywan_prime_", label="HappyWan Prime",
                                      prices={"480p": 0.068, "720p": 0.14}, edit_prices={"480p": 0.1088, "720p": 0.224}),
}

_NB_ASPECTS = ("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")
IMAGE_MODELS = {
    # Sizes: Google's output price per image. 14 reference images, from Google's docs.
    DEFAULT_IMAGE_MODEL: ImageModel("gemini-images", GEMINI_KEY, "Nano Banana", 14, _NB_ASPECTS,
                                       {"1K": 0.0532, "2K": 0.07, "4K": 0.1326, "8K": 0.3598},
                                       # The one size the art-designer's notes document; Google's size table could not be read
                                       # when this was written, so a miss is noted, not judged. `doctor --live --route image`
                                       # measures the sizes and prints the line to paste here.
                                       sizes_px={"2K": {"9:16": ((1530, 2720),)}}, px_source=UNVERIFIED),
    # Measured on about 228 images the film's model made at 2K: one size per shape. Its prices, reference limit and
    # aspects are not known, so the flat [prices] image applies and nothing is refused; only the pixel size is judged.
    "gemini-nano-banana-2.1": ImageModel("gemini-images", GEMINI_KEY, "Nano Banana", 0, (),
                                         sizes_px={"2K": {"9:16": ((1536, 2752),), "16:9": ((2752, 1536),),
                                                          "1:1": ((2048, 2048),)}},
                                         px_source="measured on 228 images"),
}

# The prices no model record holds: (default, the comment the template toml carries).
OTHER_PRICES = {
    "review_call": (0.01, "Estimated US$ per review call."),
    "omni_in_per_token": (1.5e-6, "Estimated US$ per input token for video."),
    "omni_out_per_token": (12e-6, "Estimated US$ per output token for video."),
    "omni_think_per_token": (9e-6, "Estimated US$ per thinking token for video."),
    "tts_per_s": (0.00025, "Estimated US$ per second of speech (25 audio tokens a second at US$10 per 1M tokens)."),
    "music_call": (0.10, "Estimated US$ per `story-shorts music` track: a flat price, whatever its length."),
}


def video_price_key(rec: VideoModel, res: str, edit: bool = False) -> str:
    """The [prices] key of a generation (or an edit) at `res`; the one place the key is spelled."""
    return f"edit_{rec.price_slug}{res}_per_s" if edit else f"video_{rec.price_slug}{res}_per_s"


def price_entries(default_image: str) -> list:
    """Every default price as (key, value, comment), in the order the template toml lists them: each video model's
    generation prices, its edit prices, the image price at PRICE_SIZE, then the prices no record holds."""
    out = []
    for rec in VIDEO_MODELS.values():
        for res, usd in rec.prices.items():
            out.append((video_price_key(rec, res), usd, f"Estimated US$ per second of {rec.label} {res} video."))
    for rec in VIDEO_MODELS.values():
        for res, usd in rec.edit_prices.items():
            note = "; provisional: not yet measured" if ("edit", res) in rec.provisional else ""
            what = ("a blender take's clay restyle, or `story-shorts edit`" if "restyle" in rec.roles else
                    "a driver take; per second of the driver video, input and output both billed")
            out.append((video_price_key(rec, res, True), usd,
                        f"Estimated US$ per second of {rec.label} edit at {res} ({what}{note})."))
    image = IMAGE_MODELS[default_image].sizes[PRICE_SIZE]
    out.append(("image", image, f"Estimated US$ per generated still at {PRICE_SIZE}. The model's own price per size "
                "applies unless you change this line; then the other sizes keep their steps from it."))
    out += [(k, v, c) for k, (v, c) in OTHER_PRICES.items()]
    return out


def default_prices(default_image: str) -> dict:
    """The [prices] defaults, built from the records; a film's own [prices] overrides key by key."""
    return {key: usd for key, usd, _ in price_entries(default_image)}


def first_with_role(role: str) -> str:
    """The name of the first video record that has `role`: the model a film falls back to for work its own cannot do."""
    return next(name for name, rec in VIDEO_MODELS.items() if role in rec.roles)


def listed_px(rec, label: str, aspect: str) -> tuple:
    """The (w, h) sizes the record `rec` (video or image) lists for a resolution or size `label` at `aspect`; () when
    the record lists none for them (the size is then not known, and nothing judges it)."""
    return tuple(rec.sizes_px.get(label, {}).get(aspect, ()))


TTS_BACKEND = "gemini-tts"  # the one backend narration runs on; a TTS model has no record yet


def tts_backend(model: str) -> str:
    """The backend id of a TTS model. Every TTS model the plugin sends to runs on the Gemini API."""
    return TTS_BACKEND


def has_video_record(name: str) -> bool:
    return name in VIDEO_MODELS


def has_image_record(name: str) -> bool:
    return name in IMAGE_MODELS


def video_model(name: str) -> VideoModel:
    """The record for a video model name. A name with no record is read as Omni on the Gemini API (a legacy
    fallback, so a new Omni version works without a code change) unless it has a "/", which is a vendor's model
    story-shorts has no record for: that raises and lists the known ones."""
    if name in VIDEO_MODELS:
        return VIDEO_MODELS[name]
    if "/" in name:  # the legacy fallback's only use of the name
        raise UnknownModel(f"{name!r} is not a model story-shorts can run; use one of "
                           f"{', '.join(repr(m) for m in VIDEO_MODELS)}")
    return OMNI


def image_model(name: str) -> ImageModel:
    """The record for an image model name. A name with no record gets a legacy record: it runs on OpenRouter when it
    has a "/" and on the Gemini API otherwise, takes any reference count, aspect and size, and costs the flat
    [prices] image."""
    if name in IMAGE_MODELS:
        return IMAGE_MODELS[name]
    if "/" in name:  # the legacy fallback's only use of the name
        return ImageModel("openrouter-images", OPENROUTER_KEY, "", 0, (), legacy=True)
    return ImageModel("gemini-images", GEMINI_KEY, "", 0, (), legacy=True)


def image_price(name: str, size: str, flat: float) -> float:
    """US$ for one image of `size`. `flat` is [prices] image, the price at PRICE_SIZE. A film that changed nothing has
    the template's value (the default model's own price), so a record with a price for the size gives it. A film that
    set its own [prices] image (any other value) keeps it as the PRICE_SIZE price, and the other sizes differ from it
    as the record's do. No price for the size, or no record: `flat`."""
    sizes = image_model(name).sizes
    if size not in sizes or PRICE_SIZE not in sizes:
        return flat
    if abs(flat - IMAGE_MODELS[DEFAULT_IMAGE_MODEL].sizes[PRICE_SIZE]) < 1e-9:
        return sizes[size]
    return round(max(0.0, flat + sizes[size] - sizes[PRICE_SIZE]), 4)


def unrecorded_notes(models: dict) -> list:
    """One line for each of [models] image, video and driver whose name has no record, so a typo is visible: the legacy reading
    it gets. A video name with a "/" and no record raises UnknownModel (its text lists the known ones)."""
    video_model(models["video"])  # raises for a "/" name with no record
    reads = {"image": (has_image_record, "read as a model with no size or reference table"),
             "video": (has_video_record, "read as Omni"),
             "driver": (has_video_record, "a driver shot is refused until it names a known model")}
    return [f"[models] {kind} = {models[kind]!r}: no record: {read_as}"
            for kind, (has, read_as) in reads.items() if kind in models and not has(models[kind])]


def keys_for(models: dict) -> list:
    """The .env keys the film's image and video models need, each once, in order."""
    keys = []
    for key in (image_model(models["image"]).key_env, video_model(models["video"]).key_env):
        if key not in keys:
            keys.append(key)
    return keys
