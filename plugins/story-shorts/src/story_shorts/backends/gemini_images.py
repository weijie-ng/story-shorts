"""Image generation on the Gemini API (Nano Banana)."""
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_MS = 300_000  # 4K and 8K stills at high thinking can take several minutes


@dataclass(frozen=True)
class ImageModel:
    """What a Gemini image model takes and charges. A model with no record has no reference check and no size pricing,
    and logs [prices] image as it is."""
    max_refs: int          # reference images one call takes, from Google's docs
    size_extra: dict       # Google's output price per size minus the 2K price, US$ per image


IMAGE_MODELS = {"gemini-nano-banana-3": ImageModel(14, {"1K": -0.0168, "2K": 0.0, "4K": 0.0626, "8K": 0.2898})}


def _first_image(parts):
    """The first image part that is not a thought: Nano Banana 3 thinks by default and may send interim images."""
    return next((p.inline_data.data for p in parts
                 if p.inline_data and p.inline_data.data and not getattr(p, "thought", False)), None)


class GeminiImages:
    def __init__(self, key: str, price: float = 0.07):
        self.key = key
        self.price = price  # US$ per image, from [prices] image
        self._client = None

    def _make_client(self):
        from google import genai
        from google.genai import types

        return genai.Client(api_key=self.key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))

    def generate(self, model: str, refs: list[Path], prompt: str, aspect: str, size: str) -> tuple[bytes, float]:
        from google.genai import types
        from PIL import Image

        if self._client is None:
            self._client = self._make_client()
        cfg = types.GenerateContentConfig(
            response_modalities=["TEXT", "IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=aspect, image_size=size),
        )
        images = [Image.open(p) for p in refs]
        try:
            resp = self._client.models.generate_content(model=model, contents=[*images, prompt], config=cfg)
        finally:
            for im in images:
                im.close()
        parts = [p for c in (resp.candidates or []) if c.content for p in (c.content.parts or [])]
        data = _first_image(parts)
        if not data:
            reason = resp.candidates[0].finish_reason if resp.candidates else "no candidates"
            text = " ".join(p.text for p in parts if p.text and not getattr(p, "thought", False))[:200]
            raise RuntimeError(f"no image ({reason}) {text}")
        return data, round(max(0.0, self.price + (IMAGE_MODELS.get(model) or ImageModel(0, {})).size_extra.get(size, 0.0)), 4)
