"""Image generation backends."""
from pathlib import Path
from typing import Protocol, Sequence

from story_shorts import video_models


# How the prompt tells a video backend what each attached image is (shared by shot.py and the backends)
ROLES_R2V = ("The attached images are references for the characters, props and set. "
             "Keep every character, prop and the set exactly as they look in them.")
ROLES_TWO = ("The first attached image is the opening frame of this shot and the second attached image is its "
             "closing frame: begin exactly on the first image and end exactly on the second.")
ROLES_ONE = "The attached image is the opening frame of this shot: begin exactly on it."
# After the frames of a Frames shot, on the Gemini API: its character and prop references (Flow's Frames mode can't take them)
# Its "Do not copy" is a deliberate negative: the camera skill's positive-wording rule names it as an exception.
ROLES_REFS = ("The other attached images are references only, for how the characters and props look: keep their "
              "shapes, head-to-body proportions, colours and materials exactly as in them. Do not copy their "
              "backgrounds, framing or poses, and never show them as pictures in the video.")
MAX_IMAGES = video_models.OMNI.max_images  # Omni takes up to 6 images; the frames count toward it here, to be safe


def frame_roles(frames: int, refs: int) -> str:
    """The role text for a Frames shot: `frames` (1 or 2) opening/closing frames, then `refs` reference images."""
    if not refs:
        return ROLES_TWO if frames == 2 else ROLES_ONE
    base = ROLES_TWO if frames == 2 else ROLES_ONE.replace("The attached image", "The first attached image")
    return base + " " + ROLES_REFS


class ImageBackend(Protocol):
    def generate(self, model: str, refs: list[Path], prompt: str, aspect: str, size: str) -> tuple[bytes, float]:
        """One image: (image bytes, cost in US$). Raises on any failure; the caller retries."""
        ...


class VideoBackend(Protocol):
    def generate(self, prompt: str, images: list[Path], roles: str, res: str, duration: int, out: Path,
                 audio: bool = True) -> "float | None":
        """One clip written to `out`: its cost in US$, or None on failure (the reason is printed). `audio` says
        whether sound is wanted; a backend whose request cannot set it (`VideoModel.sets_audio` False) ignores it.

        A backend whose failed call was still billed sets `billed` (US$) and `last_id` (the interaction id) for the
        caller to record; otherwise `billed` is None or absent."""
        ...

    def edit(self, clip: Path, instruction: str, res: str, out: Path, refs: Sequence[Path] = (),
             audio: bool = True) -> "float | None":
        """The clip restyled per `instruction`, with up to MAX_IMAGES reference images, written to `out`. `audio`
        as for `generate`."""
        ...


class TtsBackend(Protocol):
    def speak(self, text: str, voice: str, style: str, out: Path) -> float:
        """One line spoken to a mono 48 kHz WAV at `out`: its cost in US$. Raises on any failure."""
        ...


def video_backend_for(cfg, root: Path) -> VideoBackend:
    """A "/" in [models] video is HappyWan on OpenRouter. Otherwise cfg.backend picks it: "api" is Omni on the
    Gemini API, "gflow" is Google Flow through gflow."""
    from story_shorts.project import load_key

    video_models.video_model_for(cfg, "frames")  # refuses gflow with a HappyWan model, and an unknown "/" model
    if video_models.on_openrouter(cfg.models["video"]):
        from story_shorts.backends.openrouter import OpenRouterVideo

        return OpenRouterVideo(load_key(root, "OPENROUTER_API_KEY"), cfg.models["video"], cfg.prices, cfg.aspect)
    if cfg.backend == "gflow":
        from story_shorts.backends.gflow import GflowBackend

        return GflowBackend(cfg, root)
    from story_shorts.backends.omni_api import OmniAPI

    return OmniAPI(load_key(root), cfg.models["video"], cfg.prices, cfg.aspect)


def image_backend_for(model: str, root: Path) -> ImageBackend:
    """A "/" in the model name means OpenRouter; anything else runs on the Gemini API."""
    from story_shorts.project import load_config, load_key

    if video_models.on_openrouter(model):
        from story_shorts.backends.openrouter import OpenRouterImages

        return OpenRouterImages(load_key(root, "OPENROUTER_API_KEY"))
    from story_shorts.backends.gemini_images import GeminiImages

    return GeminiImages(load_key(root), price=load_config(root).prices["image"])


def tts_backend_for(cfg, root: Path) -> TtsBackend:
    """Gemini TTS, with the model from [models] tts and the price from [prices] tts_per_s."""
    from story_shorts.backends.gemini_tts import GeminiTts
    from story_shorts.project import load_key

    return GeminiTts(load_key(root), cfg.models["tts"], cfg.prices["tts_per_s"])
