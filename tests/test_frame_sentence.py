from story_shorts import frame_sentence
from story_shorts.frame_sentence import PORTRAIT, add_to_camera, for_aspect


def test_for_aspect_9x16_is_the_portrait_sentence_and_16x9_is_empty():
    assert for_aspect("9:16") == PORTRAIT
    assert for_aspect("16:9") == ""
    assert len(PORTRAIT.split()) == 16


def test_the_sentence_says_what_is_wanted_and_holds_no_negative():
    words = set(PORTRAIT.lower().replace(".", "").replace(",", "").split())
    assert not words & {"not", "no", "never", "don't", "without", "avoid"}


def test_add_to_camera_appends_once():
    out = add_to_camera("Slow push in.", "9:16")
    assert out == f"Slow push in. {PORTRAIT}"
    assert add_to_camera(out, "9:16") == out
    assert add_to_camera("Slow push in.", "16:9") == "Slow push in."
    assert frame_sentence.add_to_camera("", "9:16") == PORTRAIT
