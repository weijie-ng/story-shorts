"""Anchors on narration lines, and the warning for a line that will not fit its slot."""
import json
import wave

import numpy as np
import pytest
from helpers import make_clip

from fakes import FakeTts
from conftest import spend_lines
from story_shorts import narration_place
from story_shorts.cli import main
from story_shorts.narrate import line_hash, run_narrate
from story_shorts.project import ProjectError
from story_shorts.timing import run_timing


def line(i, shot, text, **more):
    return {"id": i, "shot": shot, "text": text, **more}


def write_lines(root, lines):
    (root / "01_story" / "narration.json").write_text(json.dumps({"voice": "", "lines": lines}), encoding="utf-8")


def write_shots(root, *shots):
    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(json.dumps({"shots": list(shots)}), encoding="utf-8")


def record(root, x, bursts=((0.0, 1.0),), dur=None):
    """The line's WAV, sounding over each (start_s, end_s) of `bursts`, and its takes.json entry."""
    vo = root / "07_edit" / "vo"
    vo.mkdir(parents=True, exist_ok=True)
    dur = dur or max(b for _, b in bursts)
    pcm = np.zeros(round(dur * 48000), "<i2")
    for a, b in bursts:
        n = np.arange(round(a * 48000), round(b * 48000))
        pcm[n] = (0.5 * 32767 * np.sin(2 * np.pi * 1000 * n / 48000)).astype("<i2")
    with wave.open(str(vo / f"{x['id']}.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
        w.writeframes(pcm.tobytes())
    path = vo / "takes.json"
    takes = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    takes[x["id"]] = {"text_sha1": line_hash(x), "dur_s": dur, "voice": "Sulafat"}
    path.write_text(json.dumps(takes), encoding="utf-8")


def timed_lines(root):
    return json.loads((root / "01_story" / "timing.json").read_text(encoding="utf-8"))["shots"]


BEATS = {"id": "S01", "dur": "6s", "beats": {"lid": 3.0, "early": 0.1}}
TWO_CLAUSES = ((0.2, 0.8), (1.2, 1.8))  # the second clause is said from 1.2 s


# ---- anchors ----------------------------------------------------------------------------------------------------

def test_a_plain_offset_is_read_as_before(film):
    assert narration_place.offset_s(film, line("N01", "S01", "Hi.", offset_s=0.4)) == 0.4
    assert narration_place.offset_s(film, line("N01", "S01", "Hi.")) == 0.0
    with pytest.raises(ProjectError, match="N01.*offset_s"):
        narration_place.offset_s(film, line("N01", "S01", "Hi.", offset_s="soon"))


def test_an_anchor_puts_the_word_on_the_beat(film):
    write_shots(film, BEATS)
    x = line("N01", "S01", "Wait, open it.", anchor={"beat": "lid", "word": "open"})
    assert narration_place.offset_s(film, x) == 2.5  # no recording: one word before it, at two words a second
    record(film, x, TWO_CLAUSES)
    wav = film / "07_edit" / "vo" / "N01.wav"
    assert narration_place.offset_s(film, x, wav=wav) == pytest.approx(3.0 - 1.2, abs=0.02)
    assert narration_place.offset_s(film, x, wav=wav, row={"first_frame": 12}) == pytest.approx(3.0 - 0.5 - 1.2, abs=0.02)


def test_an_anchor_without_a_word_puts_the_first_sound_on_the_beat(film):
    write_shots(film, BEATS)
    x = line("N01", "S01", "Open it.", anchor={"shot": "S01", "beat": "lid"}, offset_s=9)  # the anchor wins
    assert narration_place.offset_s(film, x) == 3.0
    record(film, x, ((0.3, 0.9),))
    assert narration_place.offset_s(film, x, wav=film / "07_edit" / "vo" / "N01.wav") == pytest.approx(2.7, abs=0.02)


@pytest.mark.parametrize("anchor, said", [
    ({"beat": "nothing"}, 'beat "nothing".*S01 has no such beat.*lid'),
    ({"beat": "lid", "word": "shut"}, "'shut' is not a word"),
    ({"word": "open"}, '"anchor" must be like'),
    ({"beat": "lid", "frame": "3"}, '"anchor" must be like'),
    ("lid", '"anchor" must be like'),
    ({"beat": "lid", "shot": "S02"}, "names shot S02 but the line is in S01"),
])
def test_a_wrong_anchor_is_refused_by_name(film, anchor, said):
    write_shots(film, BEATS)
    with pytest.raises(ProjectError, match=said):
        narration_place.offset_s(film, line("N01", "S01", "Open it.", anchor=anchor))


def test_timing_resolves_an_anchor_and_a_rewrite_refits_it(film):
    write_shots(film, BEATS)
    x = line("N01", "S01", "Wait, open it.", anchor={"beat": "lid", "word": "open"})
    write_lines(film, [x])
    record(film, x, TWO_CLAUSES)
    run_timing(film)
    got = timed_lines(film)["S01"]["lines"][0]
    assert got["start_s"] == pytest.approx(1.8, abs=0.02) and got["end_s"] == pytest.approx(3.6, abs=0.02)

    x = {**x, "text": "Open it, then wait."}
    write_lines(film, [x])
    record(film, x, TWO_CLAUSES)
    run_timing(film)
    assert timed_lines(film)["S01"]["lines"][0]["start_s"] == pytest.approx(2.8, abs=0.02)


def test_timing_refuses_an_anchor_on_a_missing_beat(film):
    write_shots(film, BEATS)
    x = line("N01", "S01", "Open it.", anchor={"beat": "gone"})
    write_lines(film, [x])
    record(film, x)
    with pytest.raises(ProjectError, match="gone"):
        run_timing(film)


def _cut_film(film, *shots, head=None):
    write_shots(film, *[{"scene": s["id"], **s} for s in shots])
    for s in shots:
        (film / "05_prompts" / f"{s['id']}.md").write_text(
            f"# {s['id']} · 2s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"
            f"| T01 | 360p | ✓ | {f'head {head}s' if head else ''} |\n", encoding="utf-8")
        make_clip(film / "06_generations" / f"{s['id']}_T01_360p.mp4")


@pytest.mark.ffmpeg
def test_cut_and_captions_place_an_anchored_line(film):
    from story_shorts.cut import build_cut
    from story_shorts.export import caption_cues

    _cut_film(film, {"id": "S01", "beats": {"lid": 1.5}}, {"id": "S02", "beats": {"lid": 1.5}})
    x = line("N01", "S02", "Wait, open it.", anchor={"beat": "lid", "word": "open"})
    write_lines(film, [x])
    record(film, x, TWO_CLAUSES)
    out = build_cut(film, film / "07_edit" / "t.mp4")
    at = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))["narration"][0]["at_s"]
    assert at == pytest.approx(2.0 + 1.5 - 1.2, abs=0.02)
    assert caption_cues(film, out)[0].start == pytest.approx(at + 0.2, abs=0.05)  # its words begin 0.2 s into the file


@pytest.mark.ffmpeg
def test_cut_moves_a_beat_with_the_takes_head(film):
    from story_shorts.cut import build_cut

    _cut_film(film, {"id": "S01", "beats": {"lid": 1.5}}, head=0.5)
    x = line("N01", "S01", "Open it.", anchor={"beat": "lid"})
    write_lines(film, [x])
    record(film, x, ((0.0, 0.5),))
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=False)
    assert json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))["narration"][0]["at_s"] == 1.0


@pytest.mark.ffmpeg
def test_cut_starts_a_line_from_before_the_film_at_the_start(film, capsys):
    from story_shorts.cut import build_cut

    _cut_film(film, {"id": "S01", "beats": {"early": 0.1}})
    x = line("N01", "S01", "Wait, open it.", anchor={"beat": "early", "word": "open"})
    write_lines(film, [x])
    record(film, x, TWO_CLAUSES)
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=False)
    assert json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))["narration"][0]["at_s"] == 0.0
    assert "warn  narration N01: would start 1.10s before the cut" in capsys.readouterr().out


# ---- slots ------------------------------------------------------------------------------------------------------

TEN = "one two three four five six seven eight nine ten"  # about 5 s


def _voice(film):
    voice = film / "02_references" / "voice"
    voice.mkdir(parents=True, exist_ok=True)
    (voice / "narrator.md").write_text("## Locked voice\n> warm\n", encoding="utf-8")


def _rewritten(film, old="It was small.", new=TEN, **more):
    """A recorded and timed line of S01, then new words for it."""
    x = line("N01", "S01", old, offset_s=0.3, **more)
    write_lines(film, [x])
    record(film, x, ((0.0, 2.0),))
    run_timing(film)  # S01 needs 3 s: room for 2.2 s of speech from 0.3
    write_lines(film, [{**x, "text": new}])


def test_narrate_reports_a_rewritten_line_before_recording_it(film, capsys):
    _voice(film)
    _rewritten(film)
    capsys.readouterr()
    run_narrate(film, dry_run=True)
    out = capsys.readouterr().out
    assert ("warn  narration N01: 10 words (~5.0 s at 2 words a second) will not fit its slot of 2.2 s, from 0.30 s "
            "to 0.5 s before the end of S01 (3 s), which is kept free: cut it to 4 words") in out
    assert spend_lines(film) == []


def test_narrate_warns_before_the_first_call(film, capsys):
    _voice(film)
    _rewritten(film)
    capsys.readouterr()

    class Tts(FakeTts):
        def speak(self, *args):
            print("speaking")
            return super().speak(*args)

    run_narrate(film, tts=Tts())
    out = capsys.readouterr().out
    assert 0 <= out.index("warn  narration N01") < out.index("speaking")


def test_timing_reports_a_rewritten_line_before_it_asks_for_the_recording(film, capsys):
    _rewritten(film)
    capsys.readouterr()
    with pytest.raises(ProjectError, match="no up-to-date recording for N01"):
        run_timing(film)
    assert "warn  narration N01: 10 words" in capsys.readouterr().out


def test_a_line_that_fits_or_has_no_known_slot_is_not_reported(film, capsys):
    _voice(film)
    _rewritten(film, new="It was very small.")
    capsys.readouterr()
    run_narrate(film, dry_run=True)
    assert "will not fit" not in capsys.readouterr().out
    write_lines(film, [line("N09", "S09", TEN)])  # no plan, never recorded
    run_narrate(film, dry_run=True)
    assert "will not fit" not in capsys.readouterr().out


def test_a_longer_planned_shot_gives_a_rewritten_line_its_room(film):
    _rewritten(film)
    write_shots(film, {"id": "S01", "dur": "8s"})
    lines = json.loads((film / "01_story" / "narration.json").read_text(encoding="utf-8"))["lines"]
    assert narration_place.report(film, lines, {}) == []


def test_the_planned_length_is_the_slot_before_any_recording(film):
    write_shots(film, {"id": "S01", "dur": "4s"})
    found, errors = narration_place.slots(film, [line("N01", "S01", TEN, offset_s=0.5)], {})
    assert not errors and found[0].end_s == 3.5 and found[0].max_words == 6 and "6 words" in found[0].overrun()


def test_a_slot_ends_where_the_next_line_starts(film):
    write_shots(film, {"id": "S01", "dur": "15s"})
    lines = [line("N02", "S01", "And then.", offset_s=2.0), line("N01", "S01", TEN, offset_s=0.0)]
    got = narration_place.report(film, lines, {})
    assert len(got) == 1 and "N01" in got[0] and "to the next line N02: cut it to 4 words" in got[0]


def test_the_next_shots_early_line_ends_the_slot(film):
    write_shots(film, {"id": "S01", "dur": "6s"}, {"id": "S02", "dur": "6s"})
    lines = [line("N01", "S01", TEN, offset_s=0.0), line("N02", "S02", "Then.", offset_s=-2.0)]
    got = narration_place.report(film, lines, {})
    assert len(got) == 1 and "slot of 4.0 s" in got[0] and "N02, which starts before S02" in got[0]


def test_a_recording_too_long_for_the_planned_shot_is_reported_by_timing(film, capsys):
    write_shots(film, {"id": "S01", "dur": "4s"})
    x = line("N01", "S01", "Hello there.", offset_s=0.5)
    write_lines(film, [x])
    record(film, x, ((0.0, 4.5),))
    run_timing(film)
    assert "warn  narration N01: 4.5 s recorded will not fit its slot of 3.0 s" in capsys.readouterr().out
    assert timed_lines(film)["S01"]["min_s"] == 6


def test_a_wrong_anchor_is_a_warning_before_recording(film, capsys, monkeypatch):
    write_shots(film, BEATS)
    write_lines(film, [line("N01", "S01", "Open it.", anchor={"beat": "gone"})])
    monkeypatch.chdir(film)
    assert main(["narrate", "--dry-run"]) == 0
    assert "warn  narration N01: its anchor names beat" in capsys.readouterr().out


def test_an_older_timing_does_not_stretch_a_planned_shot(film, capsys):
    """What is reported before recording must be what is reported after it: the planned length is the shot's."""
    _voice(film)
    x = line("N01", "S01", "A long old line.", offset_s=0.5)
    write_lines(film, [x])
    record(film, x, ((0.0, 5.0),))
    run_timing(film)  # min_s 6
    write_shots(film, {"id": "S01", "dur": "4s"})
    write_lines(film, [{**x, "text": "one two three four five six seven eight nine"}])
    capsys.readouterr()
    run_narrate(film, dry_run=True)
    assert "warn  narration N01: 9 words" in capsys.readouterr().out


def test_a_new_recording_is_not_held_to_the_timing_it_is_about_to_replace(film, capsys):
    x = line("N01", "S01", "Short.", offset_s=0.3)
    write_lines(film, [x])
    record(film, x, ((0.0, 1.0),))
    run_timing(film)  # min_s 3, and no planned shot
    record(film, x, ((0.0, 4.0),))
    capsys.readouterr()
    run_timing(film)
    assert "will not fit" not in capsys.readouterr().out


def test_narrate_reports_a_rewrite_that_moves_an_anchored_line_onto_another(film, capsys):
    _voice(film)
    write_shots(film, {"id": "S01", "dur": "8s", "beats": {"lid": 4.0}})
    first = line("N01", "S01", "One two three four five.", offset_s=0.0)
    x = line("N02", "S01", "Open it.", anchor={"beat": "lid", "word": "open"})
    write_lines(film, [first, x])
    record(film, first, ((0.0, 2.5),))
    record(film, x)
    write_lines(film, [first, {**x, "text": "And now at long last they could open."}])
    run_narrate(film, dry_run=True)  # only N02 is to be recorded, and it now starts on top of N01
    assert "warn  narration N01: 2.5 s recorded will not fit its slot of 0.5 s" in capsys.readouterr().out


def test_narrate_reports_a_rewrite_that_reaches_back_into_the_shot_before(film, capsys):
    _voice(film)
    write_shots(film, {"id": "S01", "dur": "4s"}, {"id": "S02", "dur": "8s", "beats": {"lid": 1.0}})
    first = line("N01", "S01", "One two three four five.", offset_s=0.0)
    x = line("N02", "S02", "Open it.", anchor={"beat": "lid", "word": "open"})
    write_lines(film, [first, x])
    record(film, first, ((0.0, 2.5),))
    write_lines(film, [first, {**x, "text": "And now at long last they could open."}])
    run_narrate(film, dry_run=True)
    assert "N02, which starts before S02" in capsys.readouterr().out


@pytest.mark.parametrize("placed", [{"anchor": {"beat": "early", "word": "open"}}, {"offset_s": -3.4}])
def test_a_line_that_would_start_before_the_film_is_reported(film, placed):
    write_shots(film, {"id": "S01", "dur": "4s", "beats": {"early": 0.1}}, {"id": "S02", "dur": "4s"})
    x = line("N01", "S01", "Now at long last, they open.", **placed)
    found, _ = narration_place.slots(film, [x], {})
    assert found[0].start_s == 0.0 and found[0].max_words == 7  # the room there is, from the film's start
    said = narration_place.report(film, [x], {})
    assert len(said) == 1 and "N01: would start" in said[0] and "before the film does" in said[0]
    later = {**x, "shot": "S02", "anchor": None, "offset_s": -1.0}
    assert narration_place.report(film, [later], {}) == []  # only the film's first shot has nothing before it


def test_a_line_with_no_room_is_not_told_to_cut_to_nothing(film):
    write_shots(film, {"id": "S01", "dur": "3s"})
    said, = narration_place.report(film, [line("N01", "S01", "Late.", offset_s=2.8)], {})
    assert "slot of 0.0 s" in said and "cut it" not in said and said.endswith("move it or lengthen the shot")


@pytest.mark.ffmpeg
def test_cut_says_that_a_reworded_line_still_plays_the_old_recording(film, capsys):
    from story_shorts.cut import build_cut

    _cut_film(film, {"id": "S01", "beats": {"lid": 1.5}})
    x = line("N01", "S01", "Open it.", anchor={"beat": "lid"})
    write_lines(film, [x])
    record(film, x, ((0.0, 0.5),))
    build_cut(film, film / "07_edit" / "a.mp4", smooth=False)
    assert "words changed" not in capsys.readouterr().out
    write_lines(film, [{**x, "text": "Now open it."}])
    build_cut(film, film / "07_edit" / "b.mp4", smooth=False)
    assert "warn  narration N01: its words changed since it was recorded" in capsys.readouterr().out


# ---- the shot's edit ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("edit, at", [
    ({"speed": 2}, 1.5),
    ({"drop": [[0.0, 1.0]]}, 2.0),
    ({"reverse": True}, 71 / 24),  # take frame 72 of 144, seen from the other end
    ({"hold_s": 1.0, "pingpong_s": 1.0}, 3.0),
    ({"from": {"shot": "S02", "start_s": 2.0, "end_s": 4.0}}, 1.0),
])
def test_a_beat_is_heard_where_the_shots_edit_shows_it(film, edit, at):
    write_shots(film, {**BEATS, "edit": edit})
    x = line("N01", "S01", "Hi.", anchor={"beat": "lid"})
    write_lines(film, [x])
    record(film, x, ((0.0, 0.5),))
    run_timing(film)
    assert timed_lines(film)["S01"]["lines"][0]["start_s"] == pytest.approx(at, abs=0.01)


def test_a_beat_the_edit_leaves_out_is_refused_by_name(film):
    write_shots(film, {**BEATS, "edit": {"drop": [[2.5, 3.5]]}})
    with pytest.raises(ProjectError, match='beat "lid" .*"edit" of S01 leaves out'):
        narration_place.offset_s(film, line("N01", "S01", "Hi.", anchor={"beat": "lid"}))


def test_a_beat_of_a_shot_whose_drop_leaves_no_planned_frame_is_refused_the_same_way(film):
    write_shots(film, {**BEATS, "edit": {"drop": [[0.0, 6.0]]}})
    x = line("N01", "S01", "Hi.", anchor={"beat": "lid"})
    with pytest.raises(ProjectError, match='beat "lid" .*"edit" of S01 leaves out'):
        narration_place.offset_s(film, x)
    assert "leaves out" in narration_place.report(film, [x], {})[0]


def test_a_beat_at_the_very_end_of_a_retimed_take_is_its_last_frame(film):
    write_shots(film, {"id": "S01", "dur": "4s", "beats": {"shut": 4.0}, "edit": {"speed": 2}})
    at = narration_place.offset_s(film, line("N01", "S01", "Hi.", anchor={"beat": "shut"}))
    assert at == pytest.approx(47 / 24, abs=0.001)


@pytest.mark.parametrize("first, second, end", [
    ({}, {}, 6.0),
    ({"speed": 2}, {}, 3.0),
    ({"hold_s": 1.5}, {}, 7.5),
    ({"drop": [[1.0, 3.0]]}, {}, 4.0),
    ({}, {"dissolve_s": 1.0}, 5.0),
    ({"from": {"shot": "S02", "start_s": 0.0, "end_s": 2.5}}, {}, 2.5),
])
def test_a_slot_counts_the_shots_edit(film, first, second, end):
    write_shots(film, {"id": "S01", "dur": "6s", "edit": first}, {"id": "S02", "dur": "4s", "edit": second})
    found, errors = narration_place.slots(film, [line("N01", "S01", "Hi.")], {})
    assert not errors and found[0].end_s == pytest.approx(end - narration_place.TAIL_S)


def test_an_edit_only_shot_with_no_dur_still_has_a_slot(film):
    write_shots(film, {"id": "S01", "edit": {"from": {"shot": "S02", "start_s": 1.0, "end_s": 3.0}}},
                {"id": "S02", "dur": "4s"})
    found, _ = narration_place.slots(film, [line("N01", "S01", TEN)], {})
    assert found[0].max_words == 3


@pytest.mark.ffmpeg
def test_cut_places_an_anchored_line_in_an_edit_only_shot_that_dissolves(film):
    from story_shorts.cut import build_cut

    _cut_film(film, {"id": "S01"})
    write_shots(film, {"id": "S01", "scene": "a"},
                {"id": "S02", "scene": "a", "beats": {"lid": 1.5},
                 "edit": {"from": {"shot": "S01", "start_s": 0.5, "end_s": 2.0}, "speed": 2, "dissolve_s": 0.25}})
    x = line("N01", "S02", "Open it.", anchor={"beat": "lid"})
    write_lines(film, [x])
    record(film, x, ((0.0, 0.5),))
    out = build_cut(film, film / "07_edit" / "t.mp4", smooth=False)
    edl = json.loads(out.with_suffix(".edl.json").read_text(encoding="utf-8"))
    # S02 starts 6 frames before the 2 s of S01 end; take second 1.5 is (1.5 - 0.5) / 2 = 0.5 s into it
    assert edl["narration"][0]["at_s"] == pytest.approx(2.0 - 0.25 + 0.5, abs=1.5 / 24)  # the nearest frame
