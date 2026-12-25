"""`story-shorts sfx` against a stand-in ComfyUI, and a shot's "sfx" that names a sound file in the cut."""
import io
import json
import subprocess
import sys

import numpy as np
import pytest

from fakes_comfy import SFX, FakeComfy, knock, use
from story_shorts import cut, media, sfx
from story_shorts.cli import main
from story_shorts.edit_ops import check_edit
from story_shorts.project import ProjectError
from story_shorts.prompts import FIELDS, build_prompts

SR = 48000
PEAK = 10 ** (-6 / 20)


def _tags(path) -> dict:
    raw = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    found = json.loads(raw)
    return {**found.get("format", {}).get("tags", {}),
            **{k: v for s in found.get("streams", []) for k, v in s.get("tags", {}).items()}}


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


# ---- the command

@pytest.mark.ffmpeg
def test_sfx_writes_takes_of_the_length_and_peak_asked_with_a_record(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    with FakeComfy() as fake:
        use(film, fake.url)
        assert main(["sfx", "a wooden door closing", "--seconds", "1.6", "--name", "door", "--takes", "2",
                     "--seed", "7"]) == 0
    out = capsys.readouterr().out
    folder = film / "07_edit" / "sfx"
    assert sorted(p.name for p in folder.iterdir()) == ["door_v1.json", "door_v1.wav", "door_v2.json", "door_v2.wav"]
    for n, seed in ((1, 7), (2, 8)):
        x = cut.read_audio(folder / f"door_v{n}.wav")
        assert len(x) == round(1.6 * SR)
        assert np.abs(x).max() == pytest.approx(PEAK, abs=1e-3)
        assert np.abs(x[-1]).max() == 0 and np.abs(x[-48:]).max() < 0.01  # faded out: no click
        assert _tags(folder / f"door_v{n}.wav") == {}
        record = json.loads((folder / f"door_v{n}.json").read_text(encoding="utf-8"))
        assert record == {"words": "a wooden door closing", "prompt": "TrackType: SFX, a wooden door closing",
                          "seconds": 1.6, "seed": seed, "model": SFX, "hit_s": pytest.approx(0.4, abs=0.003)}
        assert f"saved 07_edit/sfx/door_v{n}.wav: 1.6 s, hit at {record['hit_s']:.3f} s, seed {seed}" in out
    asked = fake.graphs[0]
    assert asked["3"]["inputs"]["text"] == "TrackType: SFX, a wooden door closing"
    assert asked["5"]["inputs"]["seconds"] == 1.6 and asked["6"]["inputs"]["seed"] == 7
    assert not (film / ".story-shorts" / "spend.jsonl").exists()


@pytest.mark.ffmpeg
def test_sfx_never_writes_over_a_file_and_asks_the_model_for_its_shortest_length(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    mine = film / "07_edit" / "sfx" / "a-short-soft-whoosh_v3.wav"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"mine")
    with FakeComfy() as fake:
        use(film, fake.url)
        assert main(["sfx", "A short, soft whoosh past the ear", "--seconds", "0.5", "--takes", "1"]) == 0
    assert mine.read_bytes() == b"mine"
    assert len(cut.read_audio(mine.with_name("a-short-soft-whoosh_v4.wav"))) == SR // 2
    assert fake.graphs[0]["5"]["inputs"]["seconds"] == 1.0
    assert isinstance(fake.graphs[0]["6"]["inputs"]["seed"], int)


@pytest.mark.ffmpeg
def test_a_sound_that_comes_back_near_silent_is_said_and_not_raised(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    with FakeComfy(sound=lambda seconds, seed: knock(seconds, seed) / 500) as fake:
        use(film, fake.url)
        assert main(["sfx", "a moth", "--seconds", "1", "--takes", "1"]) == 0
    out = capsys.readouterr().out
    assert "near silent (peak -" in out and "not raised" in out
    assert np.abs(cut.read_audio(film / "07_edit" / "sfx" / "a-moth_v1.wav")).max() < 0.001


@pytest.mark.ffmpeg
def test_each_line_is_out_before_the_next_wait_on_comfyui_even_through_a_pipe(film, monkeypatch):
    monkeypatch.chdir(film)
    pipe = io.BytesIO()  # holds only what was flushed
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(pipe, encoding="utf-8"))
    seen = []

    def silent(seconds, seed):  # called as each take is queued
        seen.append(pipe.getvalue().decode())
        return knock(seconds, seed) * 0

    with FakeComfy(sound=silent) as fake:
        use(film, fake.url)
        assert main(["sfx", "a moth", "--seconds", "1", "--takes", "2"]) == 0
    assert "07_edit/sfx/a-moth: 2 take(s)" in seen[0]
    assert "saved 07_edit/sfx/a-moth_v1.wav" in seen[1] and "warn  a-moth_v1.wav: near silent" in seen[1]


@pytest.mark.ffmpeg
def test_sfx_without_comfyui_or_its_models_says_what_is_missing_and_writes_nothing(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    args = ["sfx", "rain on a window", "--seconds", "4"]
    assert main(args) == 2  # turned off for tests
    assert "needs a local ComfyUI with Stable Audio 3 Small SFX: turned off" in capsys.readouterr().err
    use(film, "http://127.0.0.1:1")
    assert main(args) == 2
    err = capsys.readouterr().err
    assert "no ComfyUI answers at http://127.0.0.1:1" in err and "07_edit/sfx/" in err and '"file"' in err
    toml = film / "story-shorts.toml"
    with FakeComfy(lacks={SFX}) as fake:
        toml.write_text(f'title = "T"\n[local]\ncomfy_url = "{fake.url}"\n', encoding="utf-8")
        assert main(args) == 2
        assert f"lacks model checkpoints/{SFX}" in capsys.readouterr().err
        assert main([*args, "--dry-run"]) == 0
        out = capsys.readouterr().out
        assert f"not usable (ComfyUI at {fake.url} lacks" in out and "dry run: nothing sent" in out
    assert not fake.graphs and not (film / "07_edit" / "sfx").exists()


@pytest.mark.ffmpeg
def test_a_dry_run_shows_the_prompt_and_sends_nothing(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    with FakeComfy() as fake:
        use(film, fake.url)
        assert main(["sfx", "rain", "--seconds", "4", "--seed", "3", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "3 take(s) of 4 s, seeds 3 to 5, to ComfyUI at " + fake.url in out and "prompt: TrackType: SFX, rain" in out
    assert "local ComfyUI: ready" in out and not fake.graphs and not (film / "07_edit" / "sfx").exists()


@pytest.mark.parametrize("args, says", [
    (["  ", "--seconds", "1"], "say what is heard"),
    (["rain", "--seconds", "0"], "--seconds must be from 0.1 to 120"),
    (["rain", "--seconds", "121"], "--seconds must be from 0.1 to 120"),
    (["rain", "--seconds", "nan"], "--seconds must be from 0.1 to 120"),
    (["rain", "--seconds", "1", "--takes", "0"], "--takes must be 1 or more"),
    (["rain", "--seconds", "1", "--seed", "-1"], "--seed must be 0 or more"),
    (["rain", "--seconds", "1", "--name", "../door"], "--name goes into a file name"),
])
def test_sfx_refuses_what_it_cannot_make(film, monkeypatch, capsys, args, says):
    monkeypatch.chdir(film)
    assert main(["sfx", *args]) == 2
    assert says in capsys.readouterr().err


def test_the_words_sent_to_another_machine_are_said_to_leave_this_one():
    from story_shorts import comfy

    text = comfy.destination("http://10.0.0.5:8188", sfx.STAYS)
    assert "not this machine: what is sent leaves this one and stays in that ComfyUI's history" in text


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


# ---- the cut's edges

def _lay(film, at_s, samples, seconds=1.0, **entry):
    """add_sfx's mix of `samples`, as a file entry at `at_s` of the one shot, into a silent cut of `seconds`."""
    _sound_file(film / "07_edit" / "sfx" / "bed.wav", samples)
    op = {"op": "sfx", "file": "07_edit/sfx/bed.wav", "in_s": 0, "out_s": len(samples) / SR, "at_s": at_s,
          "gain_db": 0, "under_narration": False, **entry}
    mix = np.zeros((round(seconds * SR), 2), np.float32)
    return cut.add_sfx(mix, film, [{"id": "S01", "start_frame": 0, "ops": [op]}], under=False)


@pytest.mark.ffmpeg
@pytest.mark.parametrize("at_s, says", [
    (0.5, "runs past the cut's end: 1.50 s of it is left out"),
    (-1.5, "starts before the cut: 1.50 s of it is left out"),
    (-0.5, "starts before the cut and runs past its end: 1.00 s of it is left out"),
])
def test_a_sound_the_cut_cuts_into_is_ramped_at_that_edge_and_said(film, capsys, at_s, says):
    mix = _lay(film, at_s, np.full((2 * SR, 2), 0.25, np.float32))
    assert capsys.readouterr().out == f"warn  S01: the sfx at {at_s:g}s {says}\n"
    first, last = max(0, round(at_s * SR)), min(SR, round((at_s + 2) * SR)) - 1
    assert mix[first, 0] == 0 and mix[last, 0] == 0  # no click at either edge
    assert mix[first + SR // 125, 0] == pytest.approx(0.25, abs=1e-3)
    assert mix[last - SR // 25, 0] == pytest.approx(0.25, abs=1e-3)


@pytest.mark.ffmpeg
def test_a_sound_inside_the_cut_or_with_only_silence_past_it_is_not_said(film, capsys):
    bed = np.full((SR // 2, 2), 0.25, np.float32)
    mix = _lay(film, 0.5, bed)  # ends with the cut
    ramped = bed.copy()
    ramped[:SR // 125] *= np.linspace(0, 1, SR // 125, dtype=np.float32)[:, None]
    ramped[-SR // 25:] *= np.linspace(1, 0, SR // 25, dtype=np.float32)[:, None]
    assert np.array_equal(mix[SR // 2:], ramped) and not mix[:SR // 2].any()
    _lay(film, 0.5, np.concatenate([bed, np.zeros((SR, 2), np.float32)]))
    assert capsys.readouterr().out == ""


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_a_bed_longer_than_the_cut_ends_quietly(film, monkeypatch, capsys, smooth):
    _sound_file(film / "07_edit" / "sfx" / "bed.wav", np.full((5 * SR, 2), 0.25, np.float32) *
                np.sin(2 * np.pi * 440 * np.arange(5 * SR) / SR, dtype=np.float32)[:, None])
    _shots(film, {"sfx": [{"file": "07_edit/sfx/bed.wav", "at_s": 1.0}]})
    monkeypatch.chdir(film)
    assert main(["cut", *([] if smooth else ["--plain"])]) == 0
    assert "runs past the cut's end: 4.00 s" in capsys.readouterr().out
    mixed = cut.read_audio(film / "07_edit" / "roughcut_v1.mp4")[:2 * SR]
    assert np.abs(mixed[-SR // 10:-SR // 20]).max() > 0.2 and np.abs(mixed[-SR // 200:]).max() < 0.08


# ---- a mono file

@pytest.mark.ffmpeg
@pytest.mark.parametrize("channels, rate", [(1, SR), (1, 44100), (2, SR), (6, SR)])
def test_a_mono_file_is_laid_at_its_own_level_in_both_channels(film, channels, rate):
    path = film / "07_edit" / "sfx" / "tone.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    wave = "0.5*sin(2*PI*440*t)"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc={'|'.join([wave] * channels)}:s={rate}:d=1", str(path)], check=True)
    op = {"op": "sfx", "file": "07_edit/sfx/tone.wav", "in_s": 0, "out_s": 1.0, "at_s": 0, "gain_db": 0,
          "under_narration": False}
    mix = cut.add_sfx(np.zeros((SR, 2), np.float32), film, [{"id": "S01", "start_frame": 0, "ops": [op]}], False)
    want = np.abs(cut.read_audio(path)[SR // 4:SR // 2]).max() if channels > 2 else 0.5  # ffmpeg's mix of more
    assert np.abs(mix[SR // 4:SR // 2]).max() == pytest.approx(want, abs=0.005)
    assert np.array_equal(mix[:, 0], mix[:, 1])
