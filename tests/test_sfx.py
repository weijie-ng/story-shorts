"""A shot's "sfx" that names a sound file, in the cut."""
import json
import subprocess

import numpy as np
import pytest

from story_shorts import cut, sfx
from story_shorts.cli import main
from story_shorts.edit_ops import check_edit
from story_shorts.project import ProjectError
from story_shorts.prompts import FIELDS, build_prompts

SR = 48000


def _burst(at_s, seconds=2.0, amp=0.5, rate=SR):
    """Silence with one burst of noise from `at_s`, dying away: (n, 2) floats."""
    out = np.zeros((round(seconds * rate), 2), np.float32)
    start = round(at_s * rate)
    n = min(len(out) - start, rate // 10)
    noise = np.random.default_rng(1).uniform(-1, 1, n) * np.exp(-np.arange(n) / (rate / 40))
    noise[0] = 1
    out[start:start + n] = (amp * noise)[:, None]
    return out


def _sound_file(path, samples, rate=SR):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "2", "-i", "-", str(path)],
                   input=np.asarray(samples, np.float32).tobytes(), check=True)


# ---- the loudest onset

@pytest.mark.parametrize("at", [0.0, 0.0125, 0.4, 1.7])
def test_the_hit_is_where_the_loudest_sound_starts(at):
    assert sfx.hit_s(_burst(at)) == pytest.approx(at, abs=0.002)


def test_a_quiet_creak_before_and_a_long_ring_after_are_not_the_hit():
    t = np.arange(2 * SR) / SR
    x = np.where(t >= 0.2, 0.03, 0.0) * np.sin(2 * np.pi * 300 * t)           # a creak
    x += np.where(t >= 1.1, 0.8 * np.exp(-(t - 1.1) * 3), 0) * np.sin(2 * np.pi * 90 * t + 1.5)  # the slam, ringing
    assert sfx.hit_s(x) == pytest.approx(1.1, abs=0.005)
    assert sfx.hit_s(np.zeros(SR)) == 0.0


# ---- a "sfx" entry that names a file

GOOD = {"file": "07_edit/sfx/door.wav", "at_s": 0.5}


def test_a_file_entry_needs_no_range():
    check_edit({"sfx": [GOOD, {**GOOD, "in_s": 0.2}, {**GOOD, "out_s": 1.0, "gain_db": -3, "under_narration": True},
                        {"file": None, "shot": "S01", "in_s": 0, "out_s": 1, "at_s": 0}]}, "S01")


@pytest.mark.parametrize("entry, says", [
    ({**GOOD, "shot": "S01", "in_s": 0, "out_s": 1}, 'names both a "file" and a take'),
    ({**GOOD, "take": "T01"}, 'names both a "file" and a take'),
    ({**GOOD, "file": ""}, '"sfx" must be'),
    ({**GOOD, "in_s": 1.0, "out_s": 0.5}, '"sfx" must be'),
    ({**GOOD, "in_s": -1}, '"sfx" must be'),
    ({"file": "07_edit/sfx/door.wav"}, '"sfx" must be'),
    ({**GOOD, "gain": 2}, '"sfx" must be'),
])
def test_a_bad_file_entry_is_refused(entry, says):
    with pytest.raises(ProjectError, match=says):
        check_edit({"sfx": [entry]}, "S01")


def _shots(film, *edits):
    """The film's shots.json as shots S01, S02... with these "edit" blocks, a kept silent 2 s take for each."""
    from helpers import make_clip
    from story_shorts import shotfile

    shots = []
    for i, edit in enumerate(edits):
        sid = f"S{i + 1:02d}"
        words = {key: "a small room" for key, _ in FIELDS}
        shots.append({"id": sid, "dur": "2s", **words, **({"edit": edit} if edit else {})})
        make_clip(film / "06_generations" / f"{sid}_T01_360p.mp4", seconds=2, audio=False)
        (film / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid}\n\n" + shotfile.TAKES_HEADER + "| T01 | 360p | ✓ | |\n", encoding="utf-8")
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": shots}), encoding="utf-8")


def _first_loud(x, start_s, threshold=0.05):
    a = round(start_s * SR)
    return a + int(np.argmax(np.abs(x[a:]).max(axis=1) > threshold))


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_a_named_file_is_laid_so_its_hit_meets_the_frame(film, monkeypatch, capsys, smooth):
    _sound_file(film / "07_edit" / "sfx" / "knock.wav", _burst(0.3))
    _sound_file(film / "raw" / "slam.mp3", _burst(0.75, rate=44100), rate=44100)
    frames = {"knock": 18, "slam": 60}  # the frames of the cut the two hits are asked on
    hit_mp3 = sfx.hit_s(cut.read_audio(film / "raw" / "slam.mp3"))  # where an mp3 as decoded has it
    assert hit_mp3 == pytest.approx(0.75, abs=0.02)
    _shots(film, {"sfx": [{"file": "07_edit/sfx/knock.wav", "at_s": frames["knock"] / 24 - 0.3}]},
           {"sfx": [{"file": "raw/slam.mp3", "in_s": 0.25, "at_s": (frames["slam"] - 48) / 24 - (hit_mp3 - 0.25),
                     "gain_db": -6}]})
    monkeypatch.chdir(film)
    assert main(["cut", *([] if smooth else ["--plain"])]) == 0
    printed = capsys.readouterr().out
    assert "sfx knock.wav 0.00-2.00s at 0.45s, 0 dB, its hit at 0.750s" in printed
    edl = json.loads((film / "07_edit" / "roughcut_v1.edl.json").read_text(encoding="utf-8"))
    first, second = (r["ops"][0] for r in edl["shots"])
    assert first == {"op": "sfx", "file": "07_edit/sfx/knock.wav", "in_s": 0, "out_s": 2.0, "hit_at_s": 0.75,
                     "at_s": pytest.approx(0.45), "gain_db": 0, "under_narration": False}
    assert second["file"] == "raw/slam.mp3" and second["hit_at_s"] == pytest.approx(0.5, abs=1e-3)
    mixed = cut.read_audio(film / "07_edit" / "roughcut_v1.mp4")
    for name, after in (("knock", 0.2), ("slam", 2.2)):
        at = _first_loud(mixed, after)
        assert abs(at - frames[name] * SR // 24) <= SR // 200, name  # within 5 ms of the frame's start


@pytest.mark.ffmpeg
@pytest.mark.parametrize("entry, says", [
    ({"file": "07_edit/sfx/none.wav"}, r'"sfx" file 07_edit/sfx/none.wav does not exist'),
    ({"file": "../outside.wav"}, r'"sfx" file ../outside.wav is not inside the film folder'),
    ({"file": "07_edit/sfx/silent.wav"}, r'"sfx" file 07_edit/sfx/silent.wav has no sound'),
    ({"file": "06_generations/S01_T01_360p.mp4"}, r"S01_T01_360p.mp4 has no sound"),
    ({"file": "07_edit/sfx/text.wav"}, r'"sfx" file 07_edit/sfx/text.wav is not a sound ffmpeg can read'),
    ({"file": "07_edit/sfx/knock.wav", "out_s": 3}, r"knock.wav goes to 3s, past its end \(2.00s\)"),
    ({"file": "07_edit/sfx/knock.wav", "in_s": 2.0}, r"knock.wav starts at 2s, past its end \(2.00s\)"),
    ({"file": "07_edit/sfx/knock.wav", "shot": "S01"}, r'names both a "file" and a take'),
])
def test_prompts_and_cut_refuse_a_file_they_cannot_use(film, entry, says):
    _sound_file(film / "07_edit" / "sfx" / "knock.wav", _burst(0.3))
    _sound_file(film / "07_edit" / "sfx" / "silent.wav", np.zeros((SR, 2)))
    _sound_file(film.parent / "outside.wav", _burst(0.3))
    (film / "07_edit" / "sfx" / "text.wav").write_text("not a sound", encoding="utf-8")
    _shots(film, {"sfx": [{**entry, "at_s": 0}]})
    with pytest.raises(ProjectError, match="S01: .*" + says):
        cut.build_cut(film, film / "07_edit" / "c.mp4")
    with pytest.raises(ProjectError, match="S01: .*" + says):
        build_prompts(film)
    assert not (film / "05_prompts" / "S01.md").read_text(encoding="utf-8").count("## Prompt")
