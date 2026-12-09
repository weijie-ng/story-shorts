from types import SimpleNamespace as NS

import pytest

from story_shorts.backends.gemini_images import GeminiImages


def part(data=None, text=None, thought=False):
    return NS(inline_data=NS(data=data) if data is not None else None, text=text, thought=thought)


class FakeModels:
    def __init__(self, parts, candidates=True):
        self.parts, self.candidates, self.config = parts, candidates, None

    def generate_content(self, model, contents, config):
        self.config = config
        cands = [NS(content=NS(parts=self.parts), finish_reason="STOP")] if self.candidates else []
        return NS(candidates=cands)


class FakeClient:
    def __init__(self, parts, candidates=True):
        self.models = FakeModels(parts, candidates)


def gen(parts, size="2K", price=0.07, candidates=True, model="gemini-nano-banana-3"):
    b = GeminiImages("k", price=price)
    b._client = FakeClient(parts, candidates)
    return b, b.generate(model, [], "p", "9:16", size)


def test_first_non_thought_image_is_taken():
    _, (data, _) = gen([part(b"A", thought=True), part(text="hi"), part(b"B")])
    assert data == b"B"


def test_thought_only_reply_is_no_image():
    with pytest.raises(RuntimeError, match=r"^no image") as e:
        gen([part(b"A", thought=True), part(text="secret thinking", thought=True)])
    assert "secret thinking" not in str(e.value)


def test_empty_inline_data_is_skipped():
    _, (data, _) = gen([part(b""), part(b"B")])
    assert data == b"B"


def test_no_candidates_message():
    with pytest.raises(RuntimeError, match=r"no image \(no candidates\)"):
        gen([], candidates=False)


def test_client_waits_300_seconds(monkeypatch):
    seen = {}

    class Rec:
        def __init__(self, **kw):
            seen.update(kw)

    monkeypatch.setattr("google.genai.Client", Rec)
    GeminiImages("k")._make_client()
    assert seen["http_options"].timeout == 300_000
    assert seen["api_key"] == "k"


def test_logged_price_follows_the_size():
    prices = {s: gen([part(b"B")], size=s)[1][1] for s in ("1K", "2K", "4K", "8K", "512")}
    assert prices["1K"] == pytest.approx(0.0532)
    assert prices["2K"] == pytest.approx(0.07)
    assert prices["4K"] == pytest.approx(0.1326)
    assert prices["8K"] == pytest.approx(0.3598)
    assert prices["512"] == pytest.approx(0.07)
    assert gen([part(b"B")], size="1K", price=0.01)[1][1] == 0.0


def test_a_model_without_a_size_table_logs_the_flat_price():
    for size in ("1K", "4K", "8K"):
        assert gen([part(b"B")], size=size, price=0.13, model="gemini-nano-banana-2.1")[1][1] == 0.13


def test_request_sends_aspect_and_capital_size():
    b, _ = gen([part(b"B")])
    cfg = b._client.models.config
    assert cfg.image_config.aspect_ratio == "9:16"
    assert cfg.image_config.image_size == "2K"
    assert cfg.thinking_config is None
    assert cfg.max_output_tokens is None


def test_sdk_has_the_fields_we_send():
    from google.genai import types
    assert {"aspect_ratio", "image_size"} <= set(types.ImageConfig.model_fields)
    assert "timeout" in types.HttpOptions.model_fields


def test_client_is_built_lazily_and_once(monkeypatch):
    built = []

    class Rec:
        def __init__(self, **kw):
            built.append(kw)
            self.models = FakeModels([part(b"B")])

    monkeypatch.setattr("google.genai.Client", Rec)
    b = GeminiImages("k")
    assert built == []
    b.generate("m", [], "p", "9:16", "2K")
    b.generate("m", [], "p", "9:16", "2K")
    assert len(built) == 1
    assert built[0]["http_options"].timeout == 300_000
