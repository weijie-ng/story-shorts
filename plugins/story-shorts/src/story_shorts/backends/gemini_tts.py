"""Speech on the Gemini API: one line to a mono 48 kHz WAV."""
import base64
import subprocess
import wave
from pathlib import Path

from story_shorts import media
from story_shorts.project import ProjectError

SR = 48000
SRC_SR = 24000  # Gemini TTS returns 24 kHz 16-bit mono PCM unless the reply says otherwise
API_VERSION = "v1beta"  # gemini 3.x TTS is not served on the SDK's default version
INTERACTIONS_PATH = f"Interactions API, {API_VERSION}"
GENERATE_PATH = "generate_content"


def uses_interactions(model: str) -> bool:
    """True when the model is spoken through the Interactions API.

    The 2.5 preview models only know generate_content; every other model (3.x and later) takes the
    Interactions call, so a future model needs no change here. This is the one place that rule lives.
    """
    return "2.5" not in model


def build_prompt(text: str, style: str) -> str:
    """Direction and transcript on separate labelled lines, so only the transcript is spoken (2.5 models only)."""
    return (f"Style (never spoken): {style.strip().rstrip('. ')}.\n"
            f"Speak only the transcript, word for word.\n"
            f"Transcript: {text}")


def extract_pcm(resp) -> bytes:
    """24 kHz s16le mono bytes from a generate_content response; raises with the reason when there is no audio."""
    cands = getattr(resp, "candidates", None)
    if not cands:
        raise RuntimeError(f"no candidates in the response (prompt feedback: {getattr(resp, 'prompt_feedback', None)})")
    cand = cands[0]
    parts = getattr(getattr(cand, "content", None), "parts", None) or []
    for part in parts:
        inline = getattr(part, "inline_data", None)
        if inline is not None and inline.data:
            return inline.data
    raise RuntimeError(f"no audio in the reply (finish reason: {getattr(cand, 'finish_reason', None)}); "
                       "a safety block or a text-only reply")


def extract_audio(resp) -> tuple[bytes, list[str]]:
    """(audio bytes, ffmpeg input args) from an Interactions reply; raises with the reason when there is no audio.

    Looks at `output_audio` first, then at audio items in the steps. The data is bytes or base64 text. Raw PCM
    (audio/l16, audio/pcm) is read as s16le at the item's sample rate, else the `rate=` in the mime type, else
    24 kHz; a container (wav, mp3) is left for ffmpeg to read as it is.
    """
    item = getattr(resp, "output_audio", None)
    if item is None or not getattr(item, "data", None):
        item = None
        for step in getattr(resp, "steps", None) or []:
            for c in getattr(step, "content", None) or []:
                if getattr(c, "type", None) == "audio" and getattr(c, "data", None):
                    item = c
    if item is None:
        raise RuntimeError(f"no audio in the interaction (status {getattr(resp, 'status', None)})")
    data = item.data if isinstance(item.data, (bytes, bytearray)) else base64.b64decode(item.data)
    mime = (getattr(item, "mime_type", None) or "audio/l16").lower()
    if not (mime.startswith("audio/l16") or mime.startswith("audio/pcm")):
        return bytes(data), []
    rate = getattr(item, "sample_rate", None)
    if not rate and "rate=" in mime:
        rate = int(mime.split("rate=")[1].split(";")[0])
    channels = getattr(item, "channels", None) or 1
    return bytes(data), ["-f", "s16le", "-ar", str(rate or SRC_SR), "-ac", str(channels)]


class GeminiTts:
    def __init__(self, key: str, model: str, price_per_s: float):
        self.key = key
        self.model = model
        self.price_per_s = price_per_s  # US$ per second of audio, from [prices] tts_per_s
        self._client = None

    def speak(self, text: str, voice: str, style: str, out: Path) -> float:
        from google import genai

        media.require_ffmpeg()
        if self._client is None:
            self._client = genai.Client(api_key=self.key)
        if uses_interactions(self.model):
            if getattr(self._client, "interactions", None) is None:
                raise ProjectError(
                    f"google-genai is too old for {self.model} (it has no Interactions API): update the plugin's "
                    "environment with `uv sync --upgrade-package google-genai --project <plugin folder>`, "
                    "or set [models] tts to a 2.5 model in story-shorts.toml")
            path, request, read = INTERACTIONS_PATH, self._interactions_request, extract_audio
        else:
            path, request, read = GENERATE_PATH, self._generate_request, _read_generated
        try:
            resp = request(text, voice, style)
        except Exception as e:  # the SDK's own message stays in ours
            raise ProjectError(f"{self.model} could not complete the request ({path}): {e}. Check the model name, or set "
                               f"[models] tts in story-shorts.toml to one your key can use") from e
        data, in_args = read(resp)
        return self._write_wav(data, in_args, Path(out))

    def _interactions_request(self, text, voice, style):
        return self._client.interactions.create(
            model=self.model,
            # only the line is the text: this model reads all of its text aloud
            input=[{"type": "user_input", "content": [{
                "type": "text", "text": text,
                "annotations": [{"type": "speech_metadata", "style": style}]}]}],
            response_format={"type": "audio"},
            # a list of one object: the form that worked against the live API (the SDK types a single object)
            generation_config={"speech_config": [{"voice": voice}]},
            api_version=API_VERSION,
            store=False,
        )

    def _generate_request(self, text, voice, style):
        from google.genai import types

        return self._client.models.generate_content(
            model=self.model,
            contents=build_prompt(text, style),
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)))))

    def _write_wav(self, data: bytes, in_args: list[str], out: Path) -> float:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp.wav")  # a file, not a pipe: a piped WAV header has no length
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", *in_args, "-i", "-", "-ar", str(SR), "-ac", "1",
                            "-c:a", "pcm_s16le", str(tmp)], input=data, capture_output=True)
        if r.returncode:
            raise ProjectError(f"ffmpeg failed: {r.stderr.decode(errors='replace')[-400:]}")
        tmp.replace(out)
        with wave.open(str(out)) as w:
            dur = w.getnframes() / w.getframerate()
        return round(dur * self.price_per_s, 4)


def _read_generated(resp) -> tuple[bytes, list[str]]:
    """The 2.5 reply: 24 kHz s16le mono PCM."""
    return extract_pcm(resp), ["-f", "s16le", "-ar", str(SRC_SR), "-ac", "1"]
