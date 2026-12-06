"""The advisory checks `story-shorts prompts` prints for Google's Omni guidance (story_shorts.omni_checks)."""
import re
from pathlib import Path

import pytest

from conftest import PLUGIN
from helpers import _clay_shot, _refs, _shot, _shots
from story_shorts import omni_checks, prompts
from story_shorts.cli import main
from story_shorts.omni_checks import MOVE, camera_move_gap
from story_shorts.prompts import build_prompts

SKILLS = PLUGIN / "skills"
STYLE_NAME = "an aerial documentary look"  # a style short name that holds a move word
# words every line of one check holds, so a quiet shot can be shown to print none of that check
MARK = {
    1: "has a tag that Omni's guide deprecates",
    2: "VOICE puts quotation marks around speech",
    3: "SOUND is empty",
    4: "camera field names",
    5: 'camera field does not say "One continuous shot, no jump cuts."',
    6: "Google's guide allows two, up to three images each",
}


def _out(capsys):
    return capsys.readouterr().out


def _lines_with(out, text):
    return [line for line in out.splitlines() if text in line]


def _chars(*entries):
    return [f"characters/{e}" for e in entries]


CASES = [
    pytest.param(1, _shot("S01", location="A <IMAGE_REF_0> room."), _shot("S01", location="A mossy room."),
                 "location has a tag that Omni's guide deprecates or only third-party sites use (<IMAGE_REF_); "
                 'say it in plain words ("the red figure is Mira")', id="1-image-ref"),
    pytest.param(1, _shot("S01", location="A room like @Image1."), _shot("S01", location="A mossy room."),
                 "(@Image)", id="1-at-image"),
    pytest.param(1, _shot("S01", location="A room. [# Sources: 1]"), _shot("S01", location="A mossy room."),
                 "([# Sources)", id="1-sources"),
    pytest.param(2, _shot("S01", voice='Mira says: "Hello."'),
                 _shot("S01", voice="Mira says: Hello. Mira's voice is low."),
                 "VOICE puts quotation marks around speech; write Mira says: <line> "
                 "(Google: quoted words may appear on screen)", id="2-straight-quotes"),
    pytest.param(2, _shot("S01", voice="Mira says: “Hello.”"), _shot("S01", voice="No dialogue, no voice-over."),
                 "VOICE puts quotation marks around speech", id="2-curly-quotes"),
    pytest.param(3, _shot("S01", sound=""), _shot("S01", sound="Wind."),
                 'SOUND is empty; Omni invents sound when it is (ambience, one timed effect, music or "No music.")',
                 id="3-empty"),
    pytest.param(3, _shot("S01", sound="  "), _shot("S01", sound="Wind."), "SOUND is empty", id="3-blank"),
    pytest.param(4, _clay_shot("S01", camera="Medium shot. Slow and steady."),
                 _clay_shot("S01", camera="Locked off, it holds still."), "camera field names no camera move",
                 id="4-no-move"),
    pytest.param(4, _clay_shot("S01", camera="The camera swings round Mira."),
                 _clay_shot("S01", camera="Static, then holds still."), "camera field names a move but no time",
                 id="4-move-no-time"),
    pytest.param(4, _clay_shot("S01", camera="Push in, then it holds still."),
                 _clay_shot("S01", camera="Slow push in from 0.4 s to 2.6 s."), "camera field names a move but no time",
                 id="4-move-then-hold-no-time"),
    pytest.param(5, _shot("S01", camera="Slow push in."),
                 _shot("S01", camera="Slow push in. One continuous shot, no jump cuts."), MARK[5], id="5-frames"),
    pytest.param(5, _shot("S01", camera="Slow push in."), _clay_shot("S01", camera="Slow push in."), MARK[5],
                 id="5-not-on-a-blender-shot"),
    pytest.param(6, _shot("S01", attach=_chars("a/x", "b/x", "c/x")), _shot("S01", attach=_chars("a/x", "b/x")),
                 "references from 3 characters (a: 1 image, b: 1 image, c: 1 image); Google's guide allows two, "
                 "up to three images each (the plugin still sends up to 6)", id="6-three-characters"),
    pytest.param(6, _shot("S01", attach=_chars("a/1", "a/2", "a/3", "a/4")),
                 _shot("S01", attach=_chars("a/1", "a/2", "a/3")), "references from 1 character (a: 4 images)",
                 id="6-four-images"),
]


@pytest.mark.parametrize("check, firing, quiet, expected", CASES)
def test_each_check_fires_stays_quiet_and_never_changes_the_exit_code(project, monkeypatch, capsys,
                                                                      check, firing, quiet, expected):
    _refs(project)
    _shots(project, [firing])
    assert len(build_prompts(project)) == 1  # a warning, never an error
    out = _out(capsys)
    (line,) = _lines_with(out, expected)
    assert line.startswith("warn  S01: ")

    _shots(project, [quiet])
    assert len(build_prompts(project)) == 1
    assert _lines_with(_out(capsys), MARK[check]) == []

    _shots(project, [firing])
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 0
    assert expected in _out(capsys)


def _restyle_sentences():
    """The restyle sentences in art-designer SKILL.md's blockquotes, found by their opening words: (grey, colour)."""
    lines = (SKILLS / "art-designer" / "SKILL.md").read_text(encoding="utf-8").splitlines()
    quoted = [re.sub(r"^\s*>\s*", "", line) for line in lines if re.match(r"^\s*>\s*", line)]
    grey = [q for q in quoted if q.startswith("This grey clay video is")]
    colour = [q for q in quoted if q.startswith("This colour-coded clay video is")]
    assert grey and colour, "art-designer SKILL.md has no grey or no colour restyle sentence"
    return grey, colour


def _with_style(sentence):
    assert "<the locked style>" in sentence
    return sentence.replace("<the locked style>", STYLE_NAME)


def test_the_restyle_sentence_is_stripped_before_the_move_check():
    grey, colour = _restyle_sentences()
    spellings = [s.replace("colour-coded", "color-coded") for s in colour]
    assert all("color-coded clay video" in s for s in spellings)
    for sentence in grey + colour + spellings:
        camera = f"{_with_style(sentence)} Medium shot."
        assert MOVE.search(camera)  # unstripped, "aerial" would count as the move
        assert camera_move_gap(camera) == "names no camera move", sentence


def test_the_camera_skills_built_s04_example_passes_check_4(project, capsys):
    text = (SKILLS / "camera" / "SKILL.md").read_text(encoding="utf-8")
    block = re.search(r"^```\n(SHOT & CAMERA: <\{RESTYLE\}>.*?)\n```", text, re.S | re.M)
    assert block, "camera SKILL.md has no built example starting SHOT & CAMERA: <{RESTYLE}>"
    first = block.group(1).splitlines()[0]
    camera = first.removeprefix("SHOT & CAMERA:").replace("<{RESTYLE}>", "").strip()
    assert "swings round" in camera
    assert camera_move_gap(camera) is None

    grey, _colour = _restyle_sentences()
    _refs(project)
    _shots(project, [_clay_shot("S04", camera="{RESTYLE} " + camera)], variables={"RESTYLE": _with_style(grey[0])})
    assert len(build_prompts(project)) == 1
    assert _lines_with(_out(capsys), MARK[4]) == []
    assert "SHOT & CAMERA: This grey clay video is" in (project / "05_prompts" / "S04.md").read_text(encoding="utf-8")


def test_every_word_of_the_reference_word_map_is_a_move_word():
    text = (SKILLS / "camera" / "references" / "omni-prompting.md").read_text(encoding="utf-8")
    section = text.split("\n## The camera word map\n", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("|")][2:]  # past the header and separator
    first_two = [cell for row in rows for cell in row.strip().strip("|").split("|")[:2]]  # Ours, Google's
    words = [w for cell in first_two for w in re.findall(r"`([^`]+)`", cell)]
    assert {"static", "push in", "dolly in", "track", "truck", "orbit", "arc", "swing round"} <= set(words)
    assert [w for w in words if not MOVE.search(w)] == []


def test_non_path_attach_entries_and_non_text_fields_do_not_crash(project, monkeypatch, capsys):
    _refs(project)
    _shots(project, [_shot("S01", attach=[1, "plain", "characters/mira"])])
    assert len(build_prompts(project)) == 1
    assert _lines_with(_out(capsys), MARK[6]) == []
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 0

    _shots(project, [_clay_shot("S01", camera=None, sound=5), _shot("S02", camera=["x"], voice=None, location=7)])
    spec = prompts._load(project, Path(prompts.SHOTS_FILE))
    assert omni_checks.warnings(project, spec) == []  # a field that is not text is skipped, never an error
