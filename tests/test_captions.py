import json

import pytest

from story_shorts import captions
from story_shorts.project import ProjectError


def test_phrases_max_five_words():
    text = "Once upon a time, a small grey rabbit found a red scarf in the snow and wore it home."
    ps = captions.phrases(text)
    assert ps and all(len(p.split()) <= 5 for p in ps)
    assert " ".join(ps).split() == text.split()
    assert captions.phrases("   ") == []
    assert all(len(p.split()) <= 3 for p in captions.phrases(text, max_words=3))


def test_timed_covers_line():
    ps = captions.phrases("One two three four five six seven eight nine ten, and eleven.")
    t = captions.timed(ps, 2.0, 6.0)
    assert [p for _, _, p in t] == ps
    assert t[0][0] == 2.0 and abs(t[-1][1] - 8.0) < 1e-9
    assert all(abs(a[1] - b[0]) < 1e-9 for a, b in zip(t, t[1:]))
    # longer phrases get more time
    longest = max(t, key=lambda x: len(x[2]))
    shortest = min(t, key=lambda x: len(x[2]))
    assert longest[1] - longest[0] >= shortest[1] - shortest[0]


def test_safe_band_letterbox_inside_band():
    top, bottom = captions.safe_band("16:9", "2.39")
    bar = (1 - (1280 / 2.39) / 720) / 2  # 0.128 of the height
    assert bar <= top < bottom <= 1 - bar


def test_safe_band_vertical_clears_bottom_ui():
    top, bottom = captions.safe_band("9:16", None)
    assert 0 < top < bottom <= 0.83  # the bottom ~17 % is the platform UI zone
    top, bottom = captions.safe_band("16:9", None)
    assert 0 <= top < bottom <= 0.95


def test_render_stays_in_band_and_font_works():
    for aspect, lb, size in (("9:16", None, (720, 1280)), ("16:9", "2.39", (1280, 720))):
        w, h = size
        img = captions.render_caption("a small grey rabbit found a scarf", w, h, aspect, lb)
        assert img.size == (w, h) and img.mode == "RGBA"
        box = img.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
        assert box is not None
        top, bottom = captions.safe_band(aspect, lb)
        assert box[1] >= top * h - 1 and box[3] <= bottom * h + 1


# ---- 01_story/captions.json

def _write(root, data):
    (root / "01_story").mkdir(exist_ok=True)
    (root / "01_story" / "captions.json").write_text(data if isinstance(data, str) else json.dumps(data),
                                                     encoding="utf-8")


def test_each_phrase_shows_from_the_moment_it_is_spoken_until_the_next():
    got = captions.cues(["one", "two", "three"], 10.0, 4.0, [(0.5, 1.0), (1.8, 2.2), (3.0, 3.4)])
    assert got == [(10.5, 11.8, "one", 0, 0), (11.8, 13.0, "two", 0, 0), (13.0, 14.0, "three", 0, 0)]
    # without the recording's onsets they share the line by length
    assert captions.cues(["one", "two"], 10.0, 2.0) == [(10.0, 11.0, "one", 0, 0), (11.0, 12.0, "two", 0, 0)]


def test_a_phrase_can_be_moved_retimed_or_hidden(capsys):
    spoken = [(0.5, 1.0), (1.8, 2.2), (3.0, 3.4)]
    over = {"phrases": [{"i": 0, "dx": 0.1, "dy": -0.25}, {"i": 1, "hide": True},
                        {"i": 2, "start_s": 2.5, "end_s": 3.0}, {"i": 7}]}
    got = captions.cues(["one", "two", "three"], 10.0, 4.0, spoken, over, "N01")
    assert got == [(10.5, 11.8, "one", 0.1, -0.25), (12.5, 13.0, "three", 0, 0)]
    assert "N01 has no phrase 7; its phrases are 0 'one', 1 'two', 2 'three'" in capsys.readouterr().out
    assert captions.cues(["one"], 0.0, 1.0, None, {"hide": True}) == []
    assert captions.cues(["one"], 0.0, 1.0, None, {"phrases": [{"i": 0, "start_s": 2.0}]}, "N02") == []
    assert "ends before it starts" in capsys.readouterr().out


@pytest.mark.parametrize("data", [
    "{", [], {"N01": {"hidden": True}}, {"N01": {"phrases": {}}}, {"N01": {"phrases": [{"dx": 0.1}]}},
    {"N01": {"phrases": [{"i": 0, "dx": 40}]}}, {"N01": {"phrases": [{"i": 0}, {"i": 0}]}},
    {"N01": {"phrases": [{"i": 0, "start_s": -1}]}},
])
def test_a_bad_captions_file_is_refused(tmp_path, data):
    _write(tmp_path, data)
    with pytest.raises(ProjectError, match="01_story/captions.json"):
        captions.overrides(tmp_path)


def test_no_captions_file_changes_nothing(tmp_path):
    assert captions.overrides(tmp_path) == {}
