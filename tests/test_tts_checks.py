"""The wording checks for narration (story_shorts.tts_checks), their runner and `narrate`'s advice lines."""
import json

import pytest

from fakes import FakeTts
from story_shorts import prompt_checks
from story_shorts.narrate import run_narrate

TTS_CHECKS = sorted(c.id for c in prompt_checks.DECLARED.values() if c.kind == "tts")


def _run(trip):
    trip = dict(trip)
    style = trip.pop("style", "warm and calm")
    return prompt_checks.tts_warnings(None, [trip], style, "gemini-3-flash-tts")


def _narr(film, lines, style="> warm, calm, unhurried"):
    (film / "01_story" / "narration.json").write_text(json.dumps({"voice": "", "lines": lines}), encoding="utf-8")
    voice = film / "02_references" / "voice"
    voice.mkdir(parents=True, exist_ok=True)
    (voice / "narrator.md").write_text(f"# N\n\n## Locked voice\n\n{style}\n", encoding="utf-8")


def test_there_are_tts_checks():
    assert {"T1", "T2", "T3"} <= set(TTS_CHECKS)


@pytest.mark.parametrize("check_id", TTS_CHECKS)
def test_every_tts_check_fires_on_its_sample(check_id):
    found = []
    orig = prompt_checks._declared
    prompt_checks._declared = lambda ms: (found.extend(m.check for m in ms), orig(ms))[1]
    try:
        assert _run(prompt_checks.DECLARED[check_id].trip)
    finally:
        prompt_checks._declared = orig
    assert check_id in found


def test_the_family_helper_names_the_tts_backend():
    from story_shorts import model_table

    assert prompt_checks.tts_family("gemini-3-flash-tts") == model_table.TTS_BACKEND
    assert model_table.TTS_BACKEND in prompt_checks.TTS_RULE_SETS


def test_a_short_delivery_with_an_audio_tag_is_quiet():
    assert _run({"id": "N01", "text": "[whispers] Hush now.", "delivery": "quick and urgent, cheering her on"}) == []


def test_a_delivery_over_the_limit_is_named_with_its_line_id():
    out = _run({"id": "N07", "text": "Hush.", "delivery": " ".join(["soft"] * 36)})
    assert len(out) == 1 and out[0].startswith("warn  N07: the delivery is 36 words")
    assert _run({"id": "N07", "text": "Hush.", "delivery": " ".join(["soft"] * 35)}) == []


def test_spoken_words_in_the_locked_voice_are_named_once():
    out = prompt_checks.tts_warnings(None, [{"id": "N01", "text": "a"}, {"id": "N02", "text": "b"}],
                                     'a narrator who says: begin. Then "hello there" softly.', "m")
    assert len(out) == 1 and out[0].startswith("warn  voice:")
    assert prompt_checks.tts_warnings(None, [], 'a narrator, a "slow" pace', "m") == []  # one quoted word is not speech


@pytest.mark.parametrize("text", ["", "   ", None])
def test_a_line_with_no_text_is_named(text):
    out = prompt_checks.tts_warnings(None, [{"id": "N03", "text": text}], "calm", "m")
    assert len(out) == 1 and out[0].startswith("warn  N03: the line has no text")


def test_a_dry_run_prints_the_lines_without_a_voice_file(film, capsys):
    (film / "01_story" / "narration.json").write_text(
        json.dumps({"lines": [{"id": "N01", "text": "", "delivery": "x"}]}), encoding="utf-8")
    run_narrate(film, dry_run=True)
    assert "warn  N01: the line has no text" in capsys.readouterr().out


def test_a_real_run_prints_the_lines_before_the_call_and_records_the_same(film, capsys):
    _narr(film, [{"id": "N01", "text": "Hush now.", "delivery": " ".join(["soft"] * 40)}])
    seen = []

    class Spy(FakeTts):
        def speak(self, *a, **k):
            seen.append(capsys.readouterr().out)
            return super().speak(*a, **k)

    assert run_narrate(film, tts=Spy()) == ["N01"]
    assert "warn  N01: the delivery is 40 words" in seen[0]
    capsys.readouterr()
    run_narrate(film, tts=Spy())  # up to date: not read, not recorded again
    assert "warn" not in capsys.readouterr().out


def test_a_voice_with_spoken_words_is_named_in_an_audition(film, capsys):
    _narr(film, [{"id": "N01", "text": "Hush now."}], style='> a narrator who says: "once upon a time"')
    run_narrate(film, audition=["N01"], voices=["Sulafat"], tts=FakeTts())
    assert "warn  voice:" in capsys.readouterr().out
