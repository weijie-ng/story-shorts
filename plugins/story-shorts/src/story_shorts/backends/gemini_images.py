"""Image generation on the Gemini API (Nano Banana)."""
import io
from pathlib import Path

from story_shorts import media, model_table

TIMEOUT_MS = 300_000  # 4K and 8K stills at high thinking can take several minutes


def _first_image(parts):
    """The first image part that is not a thought: Nano Banana 3 thinks by default and may send interim images."""
    return next((p.inline_data.data for p in parts
                 if p.inline_data and p.inline_data.data and not getattr(p, "thought", False)), None)


def _jpeg(im) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=95)
    return buf.getvalue()


class GeminiImages:
    def __init__(self, key: str, price: float = 0.07):
        self.key = key
        self.price = price  # US$ per image at the 2K size, from [prices] image; the model's record prices the other sizes
        self._client = None

    def _make_client(self):
        from google import genai
        from google.genai import types

        return genai.Client(api_key=self.key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))

    def generate(self, model: str, refs: list[Path], prompt: str, aspect: str, size: str) -> tuple[bytes, float]:
        from google.genai import types

        if self._client is None:
            self._client = self._make_client()
        cfg = types.GenerateContentConfig(
            response_modalities=["TEXT", "IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=aspect, image_size=size),
        )
        images = [media.open_upright(p) for p in refs]
        try:
            # the SDK sends a picture with no format (a turned one) as PNG, many MB for a photo: it goes as a JPEG
            parts = [im if im.format else types.Part.from_bytes(data=_jpeg(im), mime_type="image/jpeg")
                     for im in images]
            resp = self._client.models.generate_content(model=model, contents=[*parts, prompt], config=cfg)
        finally:
            for im in images:
                im.close()
        parts = [p for c in (resp.candidates or []) if c.content for p in (c.content.parts or [])]
        data = _first_image(parts)
        if not data:
            reason = resp.candidates[0].finish_reason if resp.candidates else "no candidates"
            text = " ".join(p.text for p in parts if p.text and not getattr(p, "thought", False))[:200]
            raise RuntimeError(f"no image ({reason}) {text}")
        return data, model_table.image_price(model, size, self.price)
