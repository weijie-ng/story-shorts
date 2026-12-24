import wave

import pytest

from story_shorts import voice_onsets
from story_shorts.project import ProjectError

RATE = 48000


def _wav(path, *parts, channels=1, width=2):
    """A WAV of (seconds, loud) parts in order: a tone where loud, faint hiss elsewhere."""
    import numpy as np

    pieces = []
    for seconds, loud in parts:
        t = np.arange(round(seconds * RATE)) / RATE
        pieces.append(0.4 * np.sin(2 * np.pi * 220 * t) if loud else 0.0003 * np.sin(2 * np.pi * 3000 * t))
    samples = (np.concatenate(pieces) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(RATE)
        w.writeframes(np.repeat(samples, channels).tobytes())
    return path


def _close(got, want):
    assert len(got) == len(want)
    for a, b in zip(got, want):
        assert a == pytest.approx(b, abs=0.03), (got, want)


def test_boundaries_snap_to_the_pauses_and_the_leading_silence_is_skipped(tmp_path):
    wav = _wav(tmp_path / "a.wav", (0.5, False), (1.4, True), (0.3, False), (0.8, True), (0.4, False))
    # by characters alone the boundary would be at 1.75 s; the pause is at 1.9 to 2.2 s
    _close(voice_onsets.phrase_times(wav, ["the first one", "the last one"]), [(0.5, 1.9), (2.2, 3.0)])


def test_each_boundary_takes_its_own_pause_in_order(tmp_path):
    wav = _wav(tmp_path / "a.wav", (0.9, True), (0.2, False), (1.1, True), (0.25, False), (1.0, True), channels=2)
    _close(voice_onsets.phrase_times(wav, ["abcdefghij", "abcdefghij", "abcdefghij"]),
           [(0.0, 0.9), (1.1, 2.2), (2.45, 3.45)])


def test_a_short_gap_is_no_pause_and_a_far_one_is_not_reached(tmp_path):
    short = _wav(tmp_path / "s.wav", (0.8, True), (0.05, False), (1.15, True))
    _close(voice_onsets.phrase_times(short, ["ab", "cd"]), [(0.0, 1.0), (1.0, 2.0)])
    far = _wav(tmp_path / "f.wav", (0.3, True), (0.3, False), (2.4, True))  # the middle is 1.5 s
    _close(voice_onsets.phrase_times(far, ["ab", "cd"]), [(0.0, 1.5), (1.5, 3.0)])


def test_the_phrases_between_two_pauses_share_that_stretch_by_character_count(tmp_path):
    wav = _wav(tmp_path / "a.wav", (2.0, True), (0.3, False), (1.0, True))
    _close(voice_onsets.phrase_times(wav, ["abcd", "abcd", "abcd"]), [(0.0, 1.0), (1.0, 2.0), (2.3, 3.3)])


def test_a_silent_recording_is_shared_by_character_count(tmp_path):
    wav = _wav(tmp_path / "a.wav", (3.0, False))
    _close(voice_onsets.phrase_times(wav, ["ab", "abcd"]), [(0.0, 1.0), (1.0, 3.0)])
    assert voice_onsets.phrase_times(wav, []) == []


def test_word_onset_places_the_clause_at_its_pause_and_the_word_within_it(tmp_path):
    wav = _wav(tmp_path / "a.wav", (0.2, False), (1.0, True), (0.4, False), (1.0, True))
    text = "Down it came, and the lid shut."
    assert voice_onsets.word_onset(wav, text, "down") == pytest.approx(0.2, abs=0.03)
    assert voice_onsets.word_onset(wav, text, "And") == pytest.approx(1.6, abs=0.03)
    # "and the lid shut." has 14 characters before punctuation is shared; "lid" follows 6 of 14
    assert voice_onsets.word_onset(wav, text, "lid,") == pytest.approx(1.6 + 1.0 * 6 / 14, abs=0.03)
    with pytest.raises(ProjectError, match="is not a word of the line"):
        voice_onsets.word_onset(wav, text, "door")


def test_a_recording_that_cannot_be_read_is_project_error(tmp_path):
    with pytest.raises(ProjectError, match="could not read"):
        voice_onsets.phrase_times(tmp_path / "no.wav", ["a"])
    (tmp_path / "bad.wav").write_bytes(b"not a wav")
    with pytest.raises(ProjectError, match="could not read"):
        voice_onsets.phrase_times(tmp_path / "bad.wav", ["a"])
    with pytest.raises(ProjectError, match="16-bit"):
        voice_onsets.phrase_times(_wav(tmp_path / "w.wav", (0.1, True), width=1), ["a"])
