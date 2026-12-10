"""The advisory checks `story-shorts prompts` prints for Google's Omni guidance (story_shorts.omni_checks)."""
import json
import re
from pathlib import Path

import pytest

from cast import edit_rule, write_character
from conftest import PLUGIN
from helpers import _clay_shot, _prop, _refs, _shot, _shots
from story_shorts import omni_checks, prompt_checks, prompts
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
    7: "the restyle sentence says",
    8: "clay-values.json",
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
    pytest.param(4, _clay_shot("S01", camera="Medium shot. Slow and steady."),
                 _clay_shot("S01", camera="The camera cranes up over her between 0.5 s and 3.0 s."),
                 "camera field names no camera move", id="4-cranes-up-is-a-move"),
    pytest.param(4, _clay_shot("S01", camera="Medium shot. Slow and steady."),
                 _clay_shot("S01", camera="The camera stays fixed on her."), "camera field names no camera move",
                 id="4-fixed-is-static"),
    pytest.param(4, _clay_shot("S01", camera="Medium shot. Her eyes stay fixed on the door."),
                 _clay_shot("S01", camera="Medium shot, fixed camera. Her eyes stay fixed on the door."),
                 "camera field names no camera move", id="4-fixed-in-a-beat"),
    pytest.param(4, _clay_shot("S01", camera="The camera is pushing in on her."),
                 _clay_shot("S01", camera="The camera is dollying in on her between 0.4 s and 2.6 s."),
                 "camera field names a move but no time", id="4-gerund-move-no-time"),
    pytest.param(4, _clay_shot("S01", camera="Handheld, a 1990s home-video feel."),
                 _clay_shot("S01", camera="Handheld, a 1990s home-video feel, from 0.4 s to 2.6 s."),
                 "camera field names a move but no time", id="4-decade-is-not-a-time"),
    pytest.param(5, _shot("S01", camera="Slow push in."),
                 _shot("S01", camera="Slow push in. One continuous shot, no jump cuts."), MARK[5], id="5-frames"),
    pytest.param(5, _shot("S01", camera="Slow push in."), _clay_shot("S01", camera="Slow push in."), MARK[5],
                 id="5-not-on-a-blender-shot"),
    pytest.param(6, _shot("S01", attach=_chars("a/x", "b/x", "c/x")), _shot("S01", attach=_chars("a/x", "b/x")),
                 "references from 3 characters (a: 1 image, b: 1 image, c: 1 image); Google's guide allows two, "
                 "up to three images each (the plugin still sends up to 6); the camera skill says to keep each character's "
                 "sheet and pose and take one 360p test first", id="6-three-characters"),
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


INFLECTED_MOVES = ["cranes up", "craning up", "pushing in", "pulling out", "orbiting", "swinging round", "arcing",
                   "trucking", "dollying in", "pedestals up", "punch in", "punches in"]


@pytest.mark.parametrize("move", INFLECTED_MOVES)
def test_inflected_word_map_moves_are_moves_that_need_times(move):
    assert camera_move_gap(f"The camera {move} between 0.5 s and 3.0 s.") is None
    assert camera_move_gap(f"The camera {move}.") == "names a move but no time"


@pytest.mark.parametrize("camera", ["The camera stays fixed on her.", "The camera is holding still.",
                                    "The camera is staying still.", "A fixed camera on her.", "The frame is fixed.",
                                    "Fixed shot.", "Fixed wide shot.", "A fixed medium shot, then she turns.",
                                    "Fixed close-up on her face.", "A fixed-camera look.", "Medium shot, fixed.",
                                    "Camera: fixed.", "The frame remains fixed."])
def test_holding_still_words_need_no_time(camera):
    assert camera_move_gap(camera) is None


@pytest.mark.parametrize("camera", ["Her eyes stay fixed on the door.", "A fixed smile.",
                                    "Medium shot. Her gaze is fixed on the lamp; at 1.2 s she looks up.",
                                    "Her eyes stay fixed on the camera.",
                                    "Her eyes are fixed on the camera from 1.0 s.",
                                    "Her gaze stays fixed on the shot",
                                    "She stays in frame, fixed to the wall."])
def test_fixed_beside_something_else_is_not_a_static_camera(camera):
    assert camera_move_gap(camera) == "names no camera move"


@pytest.mark.parametrize("camera", ["Handheld, a 1990s home-video feel.", "Handheld, a 2020s phone look.",
                                    "Handheld, a '70s look.", "Handheld, a \u201970s look.",
                                    "Handheld, a 70s look.", "Handheld, a 00s look.", "Handheld, a mid-90s look.",
                                    "Handheld, an early-80s look.", "Handheld, a late-80s look."])
def test_a_decade_word_is_not_a_time(camera):
    assert camera_move_gap(camera) == "names a move but no time"


@pytest.mark.parametrize("camera", ["The camera pans between 0.4 s and 2.6 s.", "The camera pans from 0.4s to 2.6s.",
                                    "The camera pans for 3 seconds.", "The camera pans, 3 sec.",
                                    "[0-5s] The camera pans.", "[0-10s] The camera pans.",
                                    "[10-20s] The camera pans.", "The camera pans between 10s and 20s.",
                                    "The camera pans at 15s.", "The camera pans for 70s.",
                                    "Handheld, a 1990s feel, from 0.4 s.", "Handheld, a mid-90s feel, for 3 seconds."])
def test_every_time_form_the_docs_use_is_a_time(camera):
    assert camera_move_gap(camera) is None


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
    assert prompt_checks.warnings(project, spec) == []  # a field that is not text is skipped, never an error


# ---------------------------------------------------------------- checks 7 and 8: the clay's colour against the prompt

GREY_SENTENCE = ("This grey clay video is a finished animation that has no materials yet. Turn it into a painted look "
                 "by giving every shape its real materials, colours and light, and keep every shape, its position and "
                 "size, every movement and its timing, the framing and the camera move exactly as in this video.")
COLOUR_SENTENCE = ("This colour-coded clay video is a finished animation that has no materials yet; each colour only "
                   "labels a character or object, and the grey shapes are the set. Turn it into a painted look by "
                   "giving every shape its real materials, colours and light, and keep every shape, its position and "
                   "size, every movement and its timing, the framing and the camera move exactly as in this video.")
NEITHER_SENTENCE = GREY_SENTENCE.replace("This grey clay video", "This clay video")
GREY_RULES = [{"match": "mira_*", "role": "mira", "grey": 0.41, "character": "mira"},
              {"match": "set_*", "role": "set", "grey": 0.25}]
COLOUR_RULES = [{"match": "mira_*", "role": "mira", "colour": "red", "character": "mira"},
                {"match": "compass*", "role": "compass", "colour": "yellow", "prop": "compass"},
                {"match": "set_*", "role": "set", "grey": 0.25}]
COLOUR_SAYS_GREY = ("warn  S04: the clay is colour-coded but the restyle sentence says grey clay; "
                    "ask the art designer to rewrite the sentence (stage 2)")
GREY_SAYS_COLOUR = ("warn  S04: the clay is grey but the restyle sentence says colour-coded clay; "
                    "ask the art designer to rewrite the sentence (stage 2)")
# In a colour film the colour sentence is right: grey clay there predates the switch (spec 5.7), so render it again.
GREY_CLAY_IN_COLOUR_FILM = ("warn  S04: the clay is grey but the restyle sentence says colour-coded clay; the film is "
                            "colour now, so have layout render the clay again with `story-shorts clay S04` (stage 9) "
                            "and the user approve it again")
NO_TIE_MIRA = 'warn  S04: action has no "The red ... is Mira" tie-line for Mira (red in clay-values.json)'
NO_TIE_COMPASS = ('warn  S04: action has no "The yellow ... is Compass" tie-line for Compass '
                  "(yellow in clay-values.json)")


def _values(root, rules):
    path = root / "03_blender" / "clay-values.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"background": 0.7, "rules": rules}), encoding="utf-8")


def _clay_json(root, sid, **kw):
    path = root / "03_blender" / "shots" / sid / "clay" / "clay.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"shot": sid, "real_s": 4.5, **kw}), encoding="utf-8")


def _film(root, rules=None):
    """refs.json, the character mira (her heading says Mira), the prop compass, and the values file when `rules`."""
    _refs(root)
    write_character(root, "mira")
    edit_rule(root, "mira", "# Character: mira", "# Character: Mira")
    _prop(root, "compass", "Compass", "A brass compass with a cracked glass lid.")
    if rules is not None:
        _values(root, rules)


RESTYLED_CAMERA = "{RESTYLE} Medium shot, static."


def _restyled(sid, **kw):
    """A Blender shot whose camera starts with the restyle sentence (the RESTYLE variable), as the camera skill
    writes it."""
    return _clay_shot(sid, camera=RESTYLED_CAMERA, **kw)


def _row7(values, clay_json, sentence, expected, route="blender", name=None):
    return pytest.param(values, clay_json, sentence, expected, route, id=name)


CHECK_7 = [
    _row7(GREY_RULES, {"clay_kind": "colour"}, GREY_SENTENCE, COLOUR_SAYS_GREY, name="colour-clay-grey-sentence"),
    _row7(COLOUR_RULES, {"clay_kind": "grey"}, COLOUR_SENTENCE, GREY_CLAY_IN_COLOUR_FILM,
          name="grey-clay-colour-sentence"),
    _row7(GREY_RULES, {"clay_kind": "grey"}, COLOUR_SENTENCE, GREY_SAYS_COLOUR,
          name="grey-clay-colour-sentence-grey-film"),
    _row7(None, {"clay_kind": "grey"}, COLOUR_SENTENCE, GREY_SAYS_COLOUR,
          name="grey-clay-colour-sentence-no-values-file"),
    _row7(None, {"clay_kind": "colour"}, COLOUR_SENTENCE, None, name="colour-clay-colour-sentence"),
    _row7(None, {"clay_kind": "grey"}, GREY_SENTENCE, None, name="grey-clay-grey-sentence"),
    _row7(COLOUR_RULES, {}, COLOUR_SENTENCE, GREY_CLAY_IN_COLOUR_FILM, name="clay-json-without-the-key-is-grey"),
    _row7(COLOUR_RULES, None, GREY_SENTENCE, COLOUR_SAYS_GREY, name="no-clay-json-colour-values-file"),
    _row7(COLOUR_RULES, "{not json", GREY_SENTENCE, COLOUR_SAYS_GREY, name="unreadable-clay-json-colour-values-file"),
    _row7(GREY_RULES, None, COLOUR_SENTENCE, GREY_SAYS_COLOUR, name="no-clay-json-grey-values-file"),
    _row7(COLOUR_RULES, None, COLOUR_SENTENCE, None, name="no-clay-json-colour-values-file-agrees"),
    _row7(None, None, GREY_SENTENCE, None, name="no-values-file-no-clay-json-grey-sentence"),
    _row7(None, None, COLOUR_SENTENCE, None, name="no-values-file-no-clay-json-colour-sentence"),
    _row7(COLOUR_RULES, {"clay_kind": "colour"}, NEITHER_SENTENCE, None, name="neither-phrase-colour-clay"),
    _row7(COLOUR_RULES, {"clay_kind": "grey"}, NEITHER_SENTENCE, None, name="neither-phrase-grey-clay"),
    _row7(None, {"clay_kind": "colour"}, GREY_SENTENCE, None, route="frames", name="frames-shot"),
]


@pytest.mark.parametrize("values, clay_json, sentence, expected, route", CHECK_7)
def test_check_7_compares_the_clay_colour_with_the_restyle_sentence(project, monkeypatch, capsys,
                                                                      values, clay_json, sentence, expected, route):
    _film(project, values)
    if isinstance(clay_json, dict):
        _clay_json(project, "S04", **clay_json)
    elif clay_json is not None:  # text that is not JSON: unreadable, so the values file decides
        _clay_json(project, "S04")
        (project / "03_blender/shots/S04/clay/clay.json").write_text(clay_json, encoding="utf-8")
    shot = _restyled("S04") if route == "blender" else _shot("S04", camera=RESTYLED_CAMERA)
    _shots(project, [shot], variables={"RESTYLE": sentence})
    assert len(build_prompts(project)) == 1
    assert _lines_with(_out(capsys), MARK[7]) == ([expected] if expected else [])
    if expected:
        monkeypatch.chdir(project)
        assert main(["prompts"]) == 0
        assert expected in _out(capsys).splitlines()


def test_a_half_switched_film_warns_shot_by_shot(project, monkeypatch, capsys):
    _film(project, COLOUR_RULES)
    _clay_json(project, "S01", clay_kind="colour")
    _clay_json(project, "S02", clay_kind="grey")  # rendered before the film switched to colour
    _shots(project, [_restyled("S01"), _restyled("S02")], variables={"RESTYLE": COLOUR_SENTENCE})
    expected = GREY_CLAY_IN_COLOUR_FILM.replace("S04", "S02")
    assert len(build_prompts(project)) == 2
    assert _lines_with(_out(capsys), MARK[7]) == [expected]
    monkeypatch.chdir(project)
    assert main(["prompts"]) == 0
    assert expected in _out(capsys).splitlines()


def test_a_grey_shot_in_a_colour_film_gets_no_tie_line_advice(project, capsys):
    _film(project, COLOUR_RULES)
    _clay_json(project, "S01", clay_kind="colour")
    _clay_json(project, "S02", clay_kind="grey")  # approved on grey before the film switched
    _clay_json(project, "S03", clay_kind="grey")
    grey_camera = GREY_SENTENCE + " Medium shot, static."  # this shot's sentence is still the grey one
    _shots(project, [_restyled("S01", action="Mira stands."), _restyled("S02", action="Mira stands."),
                     _clay_shot("S03", camera=grey_camera, action="Mira stands.")],
           variables={"RESTYLE": COLOUR_SENTENCE})
    assert len(build_prompts(project)) == 3
    out = _out(capsys)
    assert _lines_with(out, MARK[8]) == [NO_TIE_MIRA.replace("S04", "S01")]
    assert _lines_with(out, MARK[7]) == [GREY_CLAY_IN_COLOUR_FILM.replace("S04", "S02")]


def _row8(action, expected, values=COLOUR_RULES, clay_json=None, attach=None, name=None):
    return pytest.param(values, clay_json, action, attach, expected, id=name)


GHOST = {"match": "ghost_*", "role": "ghost", "colour": "blue", "character": "ghost"}
GHOST_LINE = ('warn  S04: clay-values.json rule "ghost_*" names character ghost, which has no folder '
              "02_references/characters/ghost")
CHECK_8 = [
    _row8("The red figure is Mira, and she looks exactly like the reference images of Mira: a small figure.", None,
          name="tie-line"),
    _row8("Mira stands.", NO_TIE_MIRA, name="no-tie-line"),
    _row8("The blue figure is Mira.", "warn  S04: action calls Mira's shape blue, but clay-values.json makes it red",
          name="wrong-colour"),
    _row8("The old door is next to Mira. The red figure is Mira.", None, name="non-palette-match-then-tie-line"),
    _row8("The old door is next to Mira.", NO_TIE_MIRA, name="non-palette-match-alone"),
    _row8("The door is open and the red figure is Mira.", None, name="tie-line-inside-a-non-palette-match"),
    _row8("The yellow ball is the compass from its reference image; it hangs from a cord.", None,
          name="prop-tie-line"),
    _row8("The small yellow ball is the compass from its reference image.", None, name="colour-word-second"),
    _row8("The small red ball is the compass.",
          "warn  S04: action calls Compass's shape red, but clay-values.json makes it yellow",
          name="colour-word-second-wrong-colour"),
    _row8("The compass hangs from her hand.", NO_TIE_COMPASS, name="prop-no-tie-line"),
    _row8("Hero walks.", NO_TIE_COMPASS, attach=["props/compass/hero"], name="prop-attached-only"),
    _row8("The red figure is Mira.", GHOST_LINE, values=COLOUR_RULES + [GHOST], name="ghost-rule-without-a-folder"),
    _row8("Mira stands.", [NO_TIE_MIRA, GHOST_LINE], values=COLOUR_RULES + [GHOST],
          name="ghost-rule-after-the-shots-own-check-8"),
    _row8("Mira stands.", None, values=GREY_RULES, name="grey-film"),
    _row8("Mira stands.", None, clay_json={"clay_kind": "grey"}, name="grey-clay-in-a-colour-film"),
    _row8("Mira stands.", None, clay_json={}, name="clay-json-without-the-key-in-a-colour-film"),
    _row8("Mira stands.", GHOST_LINE, values=COLOUR_RULES + [GHOST], clay_json={"clay_kind": "grey"},
          name="grey-clay-keeps-the-film-wide-warning"),
    _row8("Mira stands.", None, values=None, clay_json={"clay_kind": "colour"}, name="no-values-file"),
]


@pytest.mark.parametrize("values, clay_json, action, attach, expected", CHECK_8)
def test_check_8_tie_lines_give_each_shape_its_rule_colour(project, monkeypatch, capsys,
                                                           values, clay_json, action, attach, expected):
    _film(project, values)
    if clay_json is not None:
        _clay_json(project, "S04", **clay_json)
    sentence = GREY_SENTENCE if values == GREY_RULES else COLOUR_SENTENCE
    s03 = _shot("S03")  # a frames shot first: the film's warnings go with the first Blender shot
    s04 = _restyled("S04", action=action, **({"attach": attach} if attach else {}))
    s05 = _restyled("S05", action="The old tree sways in the wind.")  # names no character or prop
    _shots(project, [s03, s04, s05], variables={"RESTYLE": sentence})
    expected = [expected] if isinstance(expected, str) else expected or []
    assert len(build_prompts(project)) == 3
    assert _lines_with(_out(capsys), MARK[8]) == expected  # in this order; a film warning comes once
    if expected:
        monkeypatch.chdir(project)
        assert main(["prompts"]) == 0
        printed = _out(capsys).splitlines()
        assert all(line in printed for line in expected)


def test_only_the_shots_own_characters_are_checked(project, capsys):
    _film(project, COLOUR_RULES + [{"match": "pip_*", "role": "pip", "colour": "blue", "character": "pip"}])
    write_character(project, "pip")
    _shots(project, [_restyled("S04", action="The red figure is Mira."), _restyled("S05", action="Pip waves.")],
           variables={"RESTYLE": COLOUR_SENTENCE})
    assert len(build_prompts(project)) == 2
    assert _lines_with(_out(capsys), MARK[8]) == [
        'warn  S05: action has no "The blue ... is pip" tie-line for pip (blue in clay-values.json)']


PIP_BLUE = {"match": "pip_*", "role": "pip", "colour": "blue", "character": "pip"}


def test_a_swapped_colour_on_the_second_character_is_found(project, capsys):
    _film(project, COLOUR_RULES + [PIP_BLUE])
    write_character(project, "pip")

    def tie_warnings(action):
        _shots(project, [_restyled("S04", action=action)], variables={"RESTYLE": COLOUR_SENTENCE})
        assert len(build_prompts(project)) == 1
        return _lines_with(_out(capsys), MARK[8])

    assert tie_warnings("The blue figure is Mira and the red figure is Pip.") == [
        "warn  S04: action calls Mira's shape blue, but clay-values.json makes it red",
        "warn  S04: action calls pip's shape red, but clay-values.json makes it blue"]
    assert tie_warnings("The red figure is Mira and the blue figure is Pip.") == []
    assert tie_warnings("The blue figure is Pip and the red figure is Mira.") == []
    assert tie_warnings("The red figure is Mira, and she looks exactly like the reference images of Mira: "
                        "a small figure. The blue figure is Pip, and she looks exactly like the reference "
                        "images of Pip: a tall one.") == []


def test_a_hyphenated_folder_matches_its_spoken_name(project, capsys):
    _refs(project)
    _values(project, [{"match": "compass*", "role": "compass", "colour": "yellow", "prop": "brass-compass"}])
    _prop(project, "brass-compass", "<Name>", "A brass compass with a cracked glass lid.")  # no name in the heading

    def tie_warnings(action, **kw):
        _shots(project, [_restyled("S04", action=action, **kw)], variables={"RESTYLE": COLOUR_SENTENCE})
        assert len(build_prompts(project)) == 1
        return _lines_with(_out(capsys), MARK[8])

    assert tie_warnings("The yellow ball is the brass compass from its reference image; it hangs from a cord.") == []
    assert tie_warnings("The yellow ball is the ball.", attach=["props/brass-compass/hero"]) == [
        'warn  S04: action has no "The yellow ... is brass compass" tie-line for brass compass '
        "(yellow in clay-values.json)"]
    _prop(project, "brass-compass", "Pocket watch", "A brass compass with a cracked glass lid.")
    assert tie_warnings("The yellow ball is the pocket watch.") == []  # the prop.md heading is a spoken name too
    assert tie_warnings("The red ball is the pocket watch.") == [
        "warn  S04: action calls Pocket watch's shape red, but clay-values.json makes it yellow"]


def test_a_malformed_values_file_is_quiet(project, monkeypatch, capsys):
    _film(project)
    monkeypatch.chdir(project)
    # read as they stand, the first would make a grey film (check 7 on the colour sentence), the second a colour film
    # (check 7 on the grey sentence, check 8 on Mira)
    for rules, sentence in (("mira_*", COLOUR_SENTENCE), ([5, COLOUR_RULES[0]], GREY_SENTENCE)):
        _values(project, rules)
        _shots(project, [_restyled("S04", action="Mira stands.")], variables={"RESTYLE": sentence})
        assert main(["prompts"]) == 0
        out = _out(capsys)
        assert _lines_with(out, MARK[7]) == [] and _lines_with(out, MARK[8]) == [], rules


# ---------------------------------------------------------------- check 9: a negative outside VOICE and SOUND

MARK[9] = "has a negative"
NEG_TAIL = "(Omni draws what a negative names)"
OWN_FANGS = ("warn  S01: action has a negative in the shot's own text: \"no fangs\"; say the state you want "
             f"(\"the lid is shut\") and reword it in shots.json {NEG_TAIL}")


def _write_ref(project, rel, heading, text):
    path = project / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# Title\n\n## {heading}\n> {text}\n", encoding="utf-8")


def _warnings_for(project, shots, variables=None, refs_vars=None, **extra):
    """The warn lines of a shots.json built from `shots`; `refs_vars` go in refs.json, `variables` in shots.json."""
    (project / "02_references").mkdir(exist_ok=True)
    (project / "02_references" / "refs.json").write_text(
        json.dumps({"variables": {"PLACE": "mossy glade", **(refs_vars or {})}}), encoding="utf-8")
    _shots(project, shots, **({"variables": variables} if variables else {}), **extra)
    spec = prompts._load(project, Path(prompts.SHOTS_FILE))
    return prompt_checks.warnings(project, spec)


def _neg(lines):
    return [line for line in lines if MARK[9] in line]


def test_check_9_own_text_fires_with_the_exact_message(project, capsys):
    _refs(project)
    _shots(project, [_clay_shot("S01", camera="Static, holds still.", action="Hero walks, no fangs.")])
    assert len(build_prompts(project)) == 1  # advice, never an error
    assert OWN_FANGS in _out(capsys).splitlines()


@pytest.mark.parametrize("field", ["voice", "sound", "text"])
def test_check_9_skips_voice_sound_and_on_screen_text(project, field):
    shot = _clay_shot("S01", camera="Static, holds still.", **{field: "No music. Do not touch. NO ENTRY."})
    assert _neg(_warnings_for(project, [shot])) == []


@pytest.mark.parametrize("field", ["camera", "style", "lighting", "location", "action"])
def test_check_9_scans_every_other_field_on_both_routes(project, field):
    for make in (_clay_shot, _shot):
        shot = make("S01", **{"camera": "One continuous shot, no jump cuts. Static.", field: "She never smiles."})
        (line,) = _neg(_warnings_for(project, [shot]))
        assert line.startswith(f"warn  S01: {field} has a negative in the shot's own text: \"never smiles\"")


def test_negative_from_a_variable_names_the_variable_and_its_ref(project):
    ref = "02_references/locations/attic/location.md"
    _write_ref(project, ref, "Dusk", "The bulb is not lit and the room is dim.")
    lines = _warnings_for(project, [_clay_shot("S01", camera="Static.", lighting="{ATTIC_DUSK} Then it fades.")],
                          refs_vars={"ATTIC_DUSK": f"@{ref}#Dusk"})
    assert _neg(lines) == [
        f"warn  S01: lighting has a negative in {{ATTIC_DUSK}} ({ref}#Dusk): \"not lit and the room\"; say the state "
        'you want ("the lid is shut") and ask the art designer to reword it there '
        f"{NEG_TAIL}"]


def test_a_negative_in_an_inline_variable_names_refs_json(project):
    lines = _warnings_for(project, [_clay_shot("S01", camera="Static.", lighting="{DIM}")],
                          refs_vars={"DIM": "Never bright."})
    assert _neg(lines) == ['warn  S01: lighting has a negative in {DIM} (refs.json): "Never bright"; say the state '
                           'you want ("the lid is shut") and reword it in 02_references/refs.json '
                           f"{NEG_TAIL}"]


def test_a_negative_in_a_shots_json_variable_names_shots_json(project):
    lines = _warnings_for(project, [_clay_shot("S01", camera="Static.", lighting="{DIM}")],
                          variables={"DIM": "Never bright."})
    assert _neg(lines) == ['warn  S01: lighting has a negative in {DIM} (shots.json): "Never bright"; say the state '
                           f'you want ("the lid is shut") and reword it in shots.json {NEG_TAIL}']


def test_locked_style_restyle_sentence_and_locked_words_are_skipped(project):
    grey, _colour = _restyle_sentences()
    sentence = _with_style(grey[0])
    assert "no materials yet" in sentence
    base = "02_references"
    _write_ref(project, "style/style.md", "Locked style", "Clay, not photorealistic. No text, no watermark, no logos.")
    _write_ref(project, f"{base}/characters/mira/character.md", "Locked description", "A girl with no hands.")
    _write_ref(project, f"{base}/characters/mira/moving.md", "Moving", "No pose lengthens the legs.")
    _write_ref(project, f"{base}/characters/mira/cannot.md", "Cannot", "Mira has no hands: holds nothing in them.")
    refs = {"STYLE": "@style/style.md#Locked style", "RESTYLE": sentence,
            "MIRA": f"@{base}/characters/mira/character.md#Locked description",
            "MIRA_MOVING": f"@{base}/characters/mira/moving.md#Moving",
            "MIRA_CANNOT": f"@{base}/characters/mira/cannot.md#Cannot"}
    shot = _clay_shot("S01", camera="{RESTYLE} Static.", style="{STYLE}", action="{MIRA} {MIRA_MOVING} {MIRA_CANNOT}")
    assert _neg(_warnings_for(project, [shot], refs_vars=refs)) == []


def test_exempt_variable_names_work_without_any_ref(project):
    grey, _colour = _restyle_sentences()
    shot = _clay_shot("S01", camera="{RESTYLE} Static.", style="{STYLE}")
    variables = {"RESTYLE": _with_style(grey[0]), "STYLE": "Clay, not photorealistic. No text, no logos."}
    assert _neg(_warnings_for(project, [shot], variables=variables)) == []


def test_a_non_exempt_heading_is_still_checked(project):
    _write_ref(project, "02_references/characters/mira/character.md", "Clay materials", "No shine on her coat.")
    shot = _clay_shot("S01", camera="Static.", action="{MIRA_CLAY}")
    refs = {"MIRA_CLAY": "@02_references/characters/mira/character.md#Clay materials"}
    (line,) = _neg(_warnings_for(project, [shot], refs_vars=refs))
    assert "in {MIRA_CLAY} (02_references/characters/mira/character.md#Clay materials)" in line


def test_a_frames_camera_ending_one_continuous_shot_is_not_a_negative(project):
    grey, _colour = _restyle_sentences()
    camera = f"Slow push in. One continuous shot, no jump cuts. {_with_style(grey[0])}"
    assert _neg(_warnings_for(project, [_shot("S01", camera=camera)])) == []
    camera = "Slow push in. ONE CONTINUOUS SHOT, NO JUMP CUTS."
    assert _neg(_warnings_for(project, [_shot("S01", camera=camera)])) == []


@pytest.mark.parametrize("text", [
    'Mira reads the sign "no entry" aloud.', "A knot of rope. A note on the door.", "Nothingness fills the room.",
    "Nobody's coat. Nonetheless wet.", "The No. 7 bus passes.", "Not only wet but cold.",
    "A no-nonsense nurse.", "Mira's coat. A non-reflective wall.", "She knows the way.",
    "Mira says \u201cdon't go\u201d to him.", "Not just wet but cold."])
def test_false_positives_stay_quiet(project, text):
    shot = _clay_shot("S01", camera="Static.", action=text)
    assert _neg(_warnings_for(project, [shot])) == []


@pytest.mark.parametrize("text, phrase", [
    ("She isn't holding the compass.", "isn't holding the compass"), ("Don't look.", "Don't look"),
    ("It can't move.", "can't move"), ("She won't stop.", "won't stop"),
    ("She won\u2019t stop.", "won\u2019t stop"), ("She cannot hold a cup.", "cannot hold a cup"),
    ("A figure without a hat.", "without a hat"), ("Never a band.", "Never a band"),
    ("NOT lit.", "NOT lit"), ("No.", "No")])
def test_contractions_and_without_are_flagged(project, text, phrase):
    (line,) = _neg(_warnings_for(project, [_clay_shot("S01", camera="Static.", action=text)]))
    assert f'"{phrase}"' in line


def test_one_line_per_field_and_origin_lists_every_phrase(project):
    shot = _clay_shot("S01", camera="Static, never zooms.", action="No fangs, never striding. Not lit; no hat.")
    lines = _neg(_warnings_for(project, [shot]))
    assert len(lines) == 2
    assert 'camera has a negative' in lines[0] and '"never zooms"' in lines[0]
    assert '"No fangs", "never striding", "Not lit", "no hat"' in lines[1]


def test_the_phrase_list_caps_at_four_and_counts_the_rest(project):
    shot = _clay_shot("S01", camera="Static.", action="No a. No b. No c. No d. No e. No f.")
    (line,) = _neg(_warnings_for(project, [shot]))
    assert '"No a", "No b", "No c", "No d", and 2 more;' in line


def test_a_phrase_runs_to_five_words_and_stops_at_punctuation(project):
    shot = _clay_shot("S01", camera="Static.", action="There is no road leading on to the far hill, ok.")
    (line,) = _neg(_warnings_for(project, [shot]))
    assert '"no road leading on to"' in line


def test_a_negative_is_reported_under_its_variable_once_per_shot(project):
    refs = {"DIM": "Never bright."}
    shots = [_clay_shot("S01", camera="Static.", lighting="{DIM}"), _clay_shot("S02", camera="Static.", lighting="{DIM}")]
    lines = _neg(_warnings_for(project, shots, refs_vars=refs))
    assert [line.split(":")[0] for line in lines] == ["warn  S01", "warn  S02"]


def test_the_camera_skills_built_s04_example_passes_check_9(project):
    text = (SKILLS / "camera" / "SKILL.md").read_text(encoding="utf-8")
    block = re.search(r"^```\n(SHOT & CAMERA: <\{RESTYLE\}>.*?)\n```", text, re.S | re.M).group(1)
    for line in block.splitlines():
        if line.startswith(("VOICE:", "SOUND:", "ON-SCREEN TEXT:")):
            continue
        assert not omni_checks.NEGATIVE.search(line.replace("<{RESTYLE}>", "")), line


def test_the_camera_skill_item_8_has_no_negative():
    text = (SKILLS / "camera" / "SKILL.md").read_text(encoding="utf-8")
    item = re.search(r"^\d+\. \*\*In-shot transitions\*\*.*$", text, re.M).group(0)
    assert "edge to edge" in item
    assert "no gaps" not in item


def test_check_9_reads_none_nobody_nowhere_neither_and_nor(project):
    action = "None of the faces show. Nobody speaks, nowhere to hide, neither hand, nor foot."
    lines = _neg(_warnings_for(project, [_clay_shot("S01", camera="Static.", action=action)]))
    assert len(lines) == 1
    for word in ("None of the faces", "Nobody speaks", "nowhere to hide", "neither hand", "nor foot"):
        assert word.split()[0] in lines[0] or "more" in lines[0]


# ---------------------------------------------------------------- check 10: a beat said in two fields

MARK[10] = "restates a beat"
LID_CAMERA = "At 2.6 s the lid of the trunk flies open."
LID_ACTION = "The lid of the trunk flies open as she watches."


def _restated(lines):
    return [line for line in lines if MARK[10] in line]


def test_check_10_fires_on_the_later_field_only(project):
    shot = _clay_shot("S01", camera=LID_CAMERA, action=LID_ACTION)
    assert _restated(_warnings_for(project, [shot])) == [
        'warn  S01: action restates a beat given in camera: "The lid of the trunk flies open as she watches"; '
        "say each beat once, in the field it belongs to "
        "(Google: overly descriptive prompts can lead to unintended changes)"]


def test_check_10_keeps_a_decimal_time_in_one_sentence(project):
    shot = _clay_shot("S01", camera="Between 0.4 s and 2.6 s the camera swings round to face her, then holds.",
                      action="Then the camera swings round to face her and holds.")
    (line,) = _restated(_warnings_for(project, [shot]))
    assert 'action restates a beat given in camera: "Then the camera swings round to face her and holds"' in line


@pytest.mark.parametrize("shot", [
    _clay_shot("S01", camera=LID_CAMERA, sound="Rain on the roof; old hinges creak at 2.6 s."),
    _clay_shot("S01", camera=f"{LID_CAMERA} {LID_ACTION}"),
    _clay_shot("S01", camera=LID_CAMERA, action="{LID}"),
    _clay_shot("S01", camera="The camera holds still.", action="The camera holds still. Hero walks."),
    _clay_shot("S01", camera="Slow push in.", action="Slow push in."),
], ids=["timed-sound", "same-field", "pasted-variable", "short-sentences", "fewer-than-four-words"])
def test_check_10_stays_quiet(project, shot):
    lines = _warnings_for(project, [shot], refs_vars={"LID": LID_ACTION})
    assert _restated(lines) == []


def test_check_10_reports_at_most_three_lines_a_shot(project):
    beats = ["The brass lantern swings above the wooden table.", "A silver kettle whistles beside the cold window.",
             "Green curtains billow around the open doorway.", "Yellow petals scatter across the dusty floorboards."]
    shot = _clay_shot("S01", camera=" ".join(beats), action=" ".join(beats))
    assert len(_restated(_warnings_for(project, [shot]))) == 3


# ---------------------------------------------------------------- check 11: a prompt over 1,000 words

MARK[11] = "the prompt is"


def _long(words):
    return " ".join(["word"] * words)


def _prompt_words(project, sid="S01"):
    text = (project / "05_prompts" / f"{sid}.md").read_text(encoding="utf-8")
    return int(re.search(r"## Prompt \((\d+) words\)", text).group(1))


def _sized(project, total):
    """A shot whose built prompt has exactly `total` words (the labels count)."""
    shot = _clay_shot("S01", camera="Static.")
    _refs(project)
    _shots(project, [shot])
    build_prompts(project)
    return {**shot, "action": shot["action"] + " " + _long(total - _prompt_words(project))}


def test_check_11_fires_over_1000_words_and_stays_quiet_at_1000(project, capsys):
    over = _sized(project, 1001)
    _shots(project, [over])
    build_prompts(project)
    assert _prompt_words(project) == 1001
    (line,) = _lines_with(_out(capsys), MARK[11])
    assert line.startswith("warn  S01: the prompt is 1,001 words (own text 99")
    _shots(project, [_sized(project, 1000)])
    build_prompts(project)
    assert _prompt_words(project) == 1000
    assert _lines_with(_out(capsys), MARK[11]) == []


def test_check_11_advises_on_own_text_when_that_is_the_bigger_part(project):
    lines = _warnings_for(project, [_clay_shot("S01", camera="Static.", action=_long(1000))])
    (line,) = [x for x in lines if MARK[11] in x]
    assert line.endswith("Google warns that overly descriptive prompts can lead to unintended changes. "
                         "Say each beat once and drop what the references already show.")
    assert "(own text 1,0" in line and ", pasted 2)." in line


def test_check_11_names_the_biggest_pasted_variables_when_they_are_the_bigger_part(project):
    refs = {"BIG": _long(600), "MID": _long(300), "SMALL": _long(150), "TINY": _long(10)}
    shot = _clay_shot("S01", camera="Static.", action="{BIG} {MID} {SMALL} {TINY} {SMALL}")
    (line,) = [x for x in _warnings_for(project, [shot], refs_vars=refs) if MARK[11] in x]
    assert "pasted 1,212: {BIG} 600, {MID} 300, {SMALL} 300)." in line
    assert line.endswith("Ask the art designer to shorten those paragraphs; the camera pastes them as written.")


def test_the_word_count_is_the_one_the_built_file_reports(project, capsys):
    _shots(project, [_sized(project, 1200)])
    build_prompts(project)
    out = _out(capsys)
    assert "is 1,200 words (" in _lines_with(out, MARK[11])[0]
    assert f"built  05_prompts/S01.md ({_prompt_words(project)} words)" in out
    assert _prompt_words(project) == 1200


def test_the_camera_skills_s04_example_has_the_word_count_omni_prompting_states(project):
    """Built through the real path (refs.json variables, `story-shorts prompts`, the default 9:16 film), the camera
    skill's S04 example has the word count omni_prompting.md states, and checks 9 to 11 are quiet on it."""
    import shutil

    example = Path(omni_checks.__file__).parent / "templates" / "example" / "02_references"
    shutil.copytree(example, project / "02_references")
    refs_path = project / "02_references" / "refs.json"
    refs = json.loads(refs_path.read_text(encoding="utf-8"))
    style = "@02_references/style/example_style.md"
    refs["variables"].update({"STYLE": f"{style}#Locked style", "MOTION": f"{style}#Motion feel",
                              "RESTYLE": f"{style}#Restyle sentence",
                              "MOOD_WARM_ATTIC": "@02_references/style/example_colour-script.md#warm-attic"})
    refs_path.write_text(json.dumps(refs), encoding="utf-8")
    text = (SKILLS / "camera" / "SKILL.md").read_text(encoding="utf-8")
    block = re.search(r"^```\n(SHOT & CAMERA: <\{RESTYLE\}>.*?)\n```", text, re.S | re.M).group(1)
    fields = {}
    for line in block.splitlines():
        label, _, rest = line.partition(": ")
        key = {"SHOT & CAMERA": "camera", "STYLE": "style", "LIGHTING": "lighting", "LOCATION": "location",
               "ACTION": "action", "VOICE": "voice", "SOUND": "sound", "ON-SCREEN TEXT": "text"}[label]
        fields[key] = re.sub(r"<\{(\w+)\}>", r"{\1}", rest)
    _shots(project, [{"id": "S04", "dur": "5s", **fields}], variables_from="02_references/refs.json")
    build_prompts(project)
    built = int(re.search(r"## Prompt \((\d+) words\)", (project / "05_prompts" / "S04.md").read_text(
        encoding="utf-8")).group(1))
    row = next(l for l in (SKILLS / "camera" / "references" / "omni-prompting.md").read_text(
        encoding="utf-8").splitlines() if "Simple edit prompts" in l)
    stated = int(re.search(r"built S04 example, with the example film's paragraphs[^.]*? is (\d+) words", row).group(1))
    assert stated == built and built < 1000
    spec = prompts._load(project, Path(prompts.SHOTS_FILE))
    assert [x for x in prompt_checks.warnings(project, spec) if any(MARK[n] in x for n in (9, 10, 11))] == []


# --- the colour-script keys and the light states are pasted variables: check 9 reads them (#78) ---

MOOD_REF = "02_references/style/colour-script.md"
STATE_REF = "02_references/locations/attic/location.md"


def test_check_9_reads_a_mood_key_paragraph_and_names_its_variable_and_ref(project):
    _write_ref(project, MOOD_REF, "cold-night", "Cold blue grade, not warm, deep blacks.")
    lines = _warnings_for(project, [_clay_shot("S01", camera="Static.", style="{STYLE} {MOOD_COLD_NIGHT}")],
                          refs_vars={"STYLE": "Soft clay.", "MOOD_COLD_NIGHT": f"@{MOOD_REF}#cold-night"})
    (line,) = _neg(lines)
    assert "style has a negative in {MOOD_COLD_NIGHT}" in line and f"{MOOD_REF}#cold-night" in line
    assert "ask the art designer to reword it there" in line


def test_check_9_reads_a_light_state_with_weather(project):
    _write_ref(project, STATE_REF, "Rainy dusk", "Orange window light, no rain on the glass.")
    lines = _warnings_for(project, [_clay_shot("S01", camera="Static.", lighting="{DUSK}")],
                          refs_vars={"DUSK": f"@{STATE_REF}#Rainy dusk"})
    (line,) = _neg(lines)
    assert "lighting has a negative in {DUSK}" in line and f"{STATE_REF}#Rainy dusk" in line


def test_check_9_is_quiet_on_positive_mood_and_light_paragraphs(project):
    _write_ref(project, MOOD_REF, "cold-night", "Cold blue grade, deep blacks.")
    _write_ref(project, STATE_REF, "Rainy dusk", "Orange window light; rain streaks the glass.")
    lines = _warnings_for(project, [_clay_shot("S01", camera="Static.", style="{STYLE} {MOOD_COLD_NIGHT}",
                                               lighting="{DUSK}")],
                          refs_vars={"STYLE": "Soft clay.", "MOOD_COLD_NIGHT": f"@{MOOD_REF}#cold-night",
                                     "DUSK": f"@{STATE_REF}#Rainy dusk"})
    assert _neg(lines) == []


def test_mood_and_light_state_paragraphs_are_not_exempt():
    assert not ({"cold-night", "dusk", "rainy dusk"} & omni_checks.EXEMPT_HEADINGS)
    assert not {n for n in omni_checks.EXEMPT_NAMES if n.startswith("MOOD_")}
