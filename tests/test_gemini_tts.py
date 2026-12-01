"""GeminiTts: the request shape per model, the audio reply and the errors. All offline, with a fake client."""
import base64
import wave
from types import SimpleNamespace

import pytest

from story_shorts.backends.gemini_tts import GeminiTts, build_prompt, uses_interactions
from story_shorts.project import ProjectError

LINE = "The compass spun twice and stopped."
STYLE = "warm, calm, unhurried; a hush on the last word"
NEW = "gemini-3.8-flash-tts"
OLD = "gemini-2.5-flash-preview-tts"


def pcm(seconds, rate):
    return b"\x00\x10" * int(seconds * rate)


class FakeInteractions:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return self.reply


class FakeModels:
    def __init__(self, data):
        self.data, self.calls = data, []

    def generate_content(self, **kw):
        self.calls.append(kw)
        part = SimpleNamespace(inline_data=SimpleNamespace(data=self.data))
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])


def audio(data, mime="audio/l16;rate=24000", rate=None):
    return SimpleNamespace(type="audio", data=data, mime_type=mime, sample_rate=rate, channels=None)


def install(monkeypatch, *, interactions=None, models=None, old_sdk=False):
    class FakeClient:
        def __init__(self, **kw):
            if not old_sdk:
                self.interactions = interactions
            self.models = models

    monkeypatch.setattr("google.genai.Client", FakeClient)
    monkeypatch.setattr("story_shorts.media.require_ffmpeg", lambda: None)


def reply(item):
    return SimpleNamespace(output_audio=item, steps=[], status="completed")


def duration(path):
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def speak(tmp_path, model=NEW):
    return GeminiTts("k", model, 0.01).speak(LINE, "Kore", STYLE, tmp_path / "a.wav")


def test_routing_rule():
    assert uses_interactions(NEW)
    assert uses_interactions("some-future-tts")
    assert not uses_interactions(OLD)


@pytest.mark.ffmpeg
def test_3x_model_uses_interactions_with_style_in_annotation(monkeypatch, tmp_path):
    fake = FakeInteractions(reply(audio(base64.b64encode(pcm(1, 24000)).decode())))
    install(monkeypatch, interactions=fake)
    usd = speak(tmp_path)
    (call,) = fake.calls
    content = call["input"][0]["content"][0]
    assert content["text"] == LINE
    assert content["annotations"] == [{"type": "speech_metadata", "style": STYLE}]
    assert call["model"] == NEW
    assert call["api_version"] == "v1beta" and call["store"] is False
    assert call["response_format"] == {"type": "audio"}
    assert call["generation_config"] == {"speech_config": [{"voice": "Kore"}]}
    for word in ("Style", "Transcript", "hush", "warm"):
        assert word not in content["text"]
    assert usd == pytest.approx(0.01, abs=0.001)


@pytest.mark.ffmpeg
def test_25_model_keeps_generate_content(monkeypatch, tmp_path):
    models = FakeModels(pcm(1, 24000))
    fake = FakeInteractions()
    install(monkeypatch, interactions=fake, models=models)
    speak(tmp_path, OLD)
    assert not fake.calls
    (call,) = models.calls
    assert call["contents"] == build_prompt(LINE, STYLE)
    assert call["model"] == OLD
    assert duration(tmp_path / "a.wav") == pytest.approx(1.0, abs=0.05)


@pytest.mark.ffmpeg
def test_rate_from_mime_type(monkeypatch, tmp_path):
    item = audio(pcm(1, 16000), mime="audio/L16;codec=pcm;rate=16000")
    install(monkeypatch, interactions=FakeInteractions(reply(item)))
    speak(tmp_path)
    assert duration(tmp_path / "a.wav") == pytest.approx(1.0, abs=0.05)


@pytest.mark.ffmpeg
def test_rate_from_item_beats_mime_type(monkeypatch, tmp_path):
    item = audio(pcm(1, 16000), mime="audio/l16;rate=24000", rate=16000)
    install(monkeypatch, interactions=FakeInteractions(reply(item)))
    speak(tmp_path)
    assert duration(tmp_path / "a.wav") == pytest.approx(1.0, abs=0.05)


@pytest.mark.ffmpeg
def test_audio_in_steps_and_default_rate(monkeypatch, tmp_path):
    step = SimpleNamespace(content=[SimpleNamespace(type="text", data=None), audio(pcm(1, 24000), mime=None)])
    resp = SimpleNamespace(output_audio=None, steps=[step], status="completed")
    install(monkeypatch, interactions=FakeInteractions(resp))
    speak(tmp_path)
    assert duration(tmp_path / "a.wav") == pytest.approx(1.0, abs=0.05)


@pytest.mark.ffmpeg
def test_container_audio_goes_to_ffmpeg_as_it_is(monkeypatch, tmp_path):
    src = tmp_path / "src.wav"
    with wave.open(str(src), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm(1, 16000))
    install(monkeypatch, interactions=FakeInteractions(reply(audio(src.read_bytes(), mime="audio/wav"))))
    speak(tmp_path)
    assert duration(tmp_path / "a.wav") == pytest.approx(1.0, abs=0.05)


@pytest.mark.ffmpeg
def test_bytes_data_works(monkeypatch, tmp_path):
    install(monkeypatch, interactions=FakeInteractions(reply(audio(pcm(1, 24000)))))
    speak(tmp_path)
    assert duration(tmp_path / "a.wav") == pytest.approx(1.0, abs=0.05)


def test_no_audio_raises_with_reason(monkeypatch, tmp_path):
    resp = SimpleNamespace(output_audio=None, steps=[], status="failed")
    install(monkeypatch, interactions=FakeInteractions(resp))
    with pytest.raises(RuntimeError, match=r"no audio.*failed"):
        speak(tmp_path)


def test_old_sdk_gives_project_error(monkeypatch, tmp_path):
    install(monkeypatch, old_sdk=True)
    with pytest.raises(ProjectError, match=r"google-genai is too old.*gemini-3\.8-flash-tts.*update"):
        speak(tmp_path)


def test_refused_request_names_model_and_path(monkeypatch, tmp_path):
    err = RuntimeError("404 NOT_FOUND. Model 'x' not found, only available in v1beta")
    install(monkeypatch, interactions=FakeInteractions(error=err))
    with pytest.raises(ProjectError) as e:
        speak(tmp_path)
    msg = str(e.value)
    assert NEW in msg and "Interactions API, v1beta" in msg
    assert "[models] tts" in msg and "story-shorts.toml" in msg and "only available in v1beta" in msg


def test_refused_request_on_25_path_names_generate_content(monkeypatch, tmp_path):
    class Boom:
        def generate_content(self, **kw):
            raise RuntimeError("400 INVALID_ARGUMENT")

    install(monkeypatch, models=Boom())
    with pytest.raises(ProjectError, match=r"gemini-2\.5-flash-preview-tts.*generate_content.*400 INVALID_ARGUMENT"):
        speak(tmp_path, OLD)
