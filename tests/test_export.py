import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from helpers import make_clip
from test_cut import _setup

from story_shorts.cli import main
from story_shorts.export import run_export
from story_shorts.known_flaws import next_numbered
from story_shorts.media import clip_frames, clip_size
from story_shorts.project import ProjectError

pytestmark = pytest.mark.ffmpeg


def _film(root, aspect, letterbox=False):
    cfg = root / "story-shorts.toml"
    text = cfg.read_text(encoding="utf-8").replace('aspect = "9:16"', f'aspect = "{aspect}"')
    if letterbox:
        text = text.replace('backend = "api"', 'backend = "api"\nletterbox = "2.39"')
    cfg.write_text(text, encoding="utf-8")


def _frame(path, t=1.0):
    w, h = clip_size(path)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def _cut(root, size, n=1, narration=False):
    out = root / "07_edit" / f"roughcut_v{n}.mp4"
    make_clip(out, seconds=3.0, size=size)
    if narration:
        (root / "01_story").mkdir(exist_ok=True)
        (root / "01_story" / "narration.json").write_text(json.dumps(
            {"voice": "", "lines": [{"id": "N01", "shot": "S01", "text": "A small rabbit found a scarf."}]}),
            encoding="utf-8")
        out.with_suffix(".edl.json").write_text(json.dumps(
            {"narration": [{"id": "N01", "at_s": 0.5, "dur_s": 2.0}], "shots": []}), encoding="utf-8")
    return out


def test_export_letterbox_bars(film):
    _film(film, "16:9", letterbox=True)
    _cut(film, (1280, 720), narration=True)
    out = run_export(film)
    assert out == film / "08_exports" / "test-film_v1.mp4"
    assert clip_size(out) == (1280, 720)
    f = _frame(out).astype(int)
    assert f[:92].max() <= 20 and f[-92:].max() <= 20
    assert f[92:-92].max() > 100
    assert f[92:96].max() > 20 or f[96:100].max() > 20  # the band starts at row 92


def test_export_no_letterbox_in_9_16(film):
    _cut(film, (360, 640))
    out = run_export(film, captions=False)
    f = _frame(out).astype(int)
    assert clip_size(out) == (360, 640)
    assert f[:20].max() > 100 and f[-20:].max() > 100
    assert clip_frames(out) == clip_frames(film / "07_edit" / "roughcut_v1.mp4")


@pytest.mark.parametrize("music", [False, True])
def test_export_keeps_every_frame_of_the_cut_under_captions(film, music):
    cut = _cut(film, (180, 320), narration=True)
    bed = None
    if music:
        bed = film / "bed.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=1",
                        str(bed)], check=True)
    assert clip_frames(run_export(film, music=bed)) == clip_frames(cut) == 72


def test_export_versions_increment(film):
    _cut(film, (360, 640))
    assert run_export(film, captions=False).name == "test-film_v1.mp4"
    assert run_export(film, captions=False).name == "test-film_v2.mp4"


def test_export_music_and_captions_cli(film, monkeypatch, capsys):
    _cut(film, (360, 640), narration=True)
    music = film / "bed.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=1",
                    str(music)], check=True)
    monkeypatch.chdir(film)
    assert main(["export", "--music", str(music)]) == 0
    out = film / "08_exports" / "test-film_v1.mp4"
    assert out.is_file()
    assert "test-film_v1.mp4" in capsys.readouterr().out
    # looped to the cut's length: audio present for the whole film
    d = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=duration",
                              "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.strip())
    assert d > 2.8
    from test_cut import _tone_db

    cut = film / "07_edit" / "roughcut_v1.mp4"
    # the 220 Hz bed is in the export's sound (before the line at 0.5 s and its ramp), and not in the cut's
    assert _tone_db(out, 220, 0.05, 0.3) > _tone_db(cut, 220, 0.05, 0.3) + 20
    assert _tone_db(out, 220, 2.8, 2.95) > _tone_db(cut, 220, 2.8, 2.95) + 20  # still there at the end: looped
    # a caption is burned in over the line (0.5-2.5 s): the picture differs from the cut's
    assert (np.abs(_frame(out) - _frame(cut).astype(int)) > 60).sum() > 200


def test_export_missing_cut_errors(film):
    with pytest.raises(ProjectError):
        run_export(film)


def test_music_duck_clamps_spans_past_the_end():
    from story_shorts.export import _duck_envelope

    n = 2 * 48000
    assert (_duck_envelope(n, [(2.5, 1.0)]) == 1).all()
    assert len(_duck_envelope(n, [(1.95, 1.0)])) == n


def test_failed_export_leaves_no_partial_file(film, monkeypatch):
    """ffmpeg writes to a temporary name; a failure part way leaves nothing at the export's name."""
    from story_shorts import export

    cut = make_clip(film / "07_edit" / "roughcut_v1.mp4")
    real = subprocess.run

    def broken(cmd, **kw):
        if "08_exports" not in str(cmd[-1]):  # the probes of the cut run as usual
            return real(cmd, **kw)
        Path(cmd[-1]).write_bytes(b"half a film")
        return subprocess.CompletedProcess(cmd, 1, b"", b"disk full")

    monkeypatch.setattr(export.subprocess, "run", broken)
    with pytest.raises(ProjectError, match="disk full"):
        export.run_export(film, cut=cut)
    assert list((film / "08_exports").glob("*")) == []


def test_export_prints_known_flaws(film, monkeypatch, capsys):
    _cut(film, (360, 640))
    cut = film / "07_edit" / "roughcut_v1.mp4"
    cut.with_suffix(".edl.json").write_text(json.dumps(
        {"narration": [], "shots": [{"id": "S01", "start": 1.5, "clip": "06_generations/S01_T01_360p.mp4"}]}),
        encoding="utf-8")
    report = film / "qc" / "clips" / "S01_T01.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"adjusted_verdict": "reject", "review": {"score": 4, "summary": "the cat jumps"}}),
                      encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["export", "--no-captions"]) == 0
    out = capsys.readouterr().out
    assert out.index("saved") < out.index("Known flaws")
    assert "S01 T01 reject 4/10 at 1.50s: the cat jumps" in out
    assert (film / "08_exports" / "test-film_v1.mp4").is_file()
    cut.with_suffix(".edl.json").unlink()
    assert main(["export", "--no-captions"]) == 0
    assert "Known flaws" not in capsys.readouterr().out


def test_captions_are_burned_without_changing_the_films_colour(film):
    from story_shorts import media

    out = _cut(film, (360, 640), narration=True)
    part = out.with_name("src.mp4")
    out.rename(part)  # a smooth mid-grey-to-colour film tagged as a cut is
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(part), "-vf",
                    "setparams=colorspace=bt709:color_primaries=bt709:color_trc=iec61966-2-1:range=tv", "-c:v",
                    "libx264", "-crf", "12", "-c:a", "copy", str(out)], check=True)
    done = run_export(film)
    top = np.zeros((640, 360), np.uint8)
    top[:320] = 1  # captions sit in the lower part
    assert media.mean_luma(done, mask=top) == pytest.approx(media.mean_luma(out, mask=top), abs=0.3)
    assert media.colour_tags(done) == media.colour_tags(out)
    assert media.mean_luma(done, frames=[24]) != pytest.approx(media.mean_luma(out, frames=[24]), abs=0.3)


LINE = "Once upon a time, a small grey rabbit hid."  # two phrases, with a pause between them in the recording


def _spoken_film(root):
    """A 3 s cut with one line placed at 0.5 s whose recording says its phrases at 0.5-1.0 s and 1.6-2.0 s."""
    _cut(root, (360, 640))
    (root / "01_story" / "narration.json").write_text(
        json.dumps({"voice": "", "lines": [{"id": "N01", "shot": "S01", "text": LINE}]}), encoding="utf-8")
    vo = root / "07_edit" / "vo"
    vo.mkdir(parents=True, exist_ok=True)
    said = "between(t,0.5,1.0)+between(t,1.6,2.0)"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='0.5*sin(2*PI*300*t)*({said})':s=48000:d=2", "-c:a", "pcm_s16le",
                    str(vo / "N01.wav")], check=True)
    cut = root / "07_edit" / "roughcut_v1.mp4"
    cut.with_suffix(".edl.json").write_text(
        json.dumps({"narration": [{"id": "N01", "at_s": 0.5, "dur_s": 2.0}], "shots": []}), encoding="utf-8")
    return cut


def _overrides(root, data):
    (root / "01_story" / "captions.json").write_text(json.dumps(data), encoding="utf-8")


def _changed_box(a, b):
    """(left, top, right, bottom) of the pixels that differ between two frames."""
    ys, xs = np.nonzero((np.abs(a.astype(int) - b.astype(int)) > 60).any(axis=2))
    return (xs.min(), ys.min(), xs.max(), ys.max()) if len(xs) else None


def test_captions_start_when_their_words_are_spoken(film):
    from story_shorts.export import caption_cues

    cut = _spoken_film(film)
    cues = caption_cues(film, cut)
    assert [c.text for c in cues] == ["Once upon a time,", "a small grey rabbit hid."]
    assert cues[0].start == pytest.approx(1.0, abs=0.03) and cues[1].start == pytest.approx(2.1, abs=0.03)
    assert cues[0].end == cues[1].start and cues[1].end == 2.5
    out = run_export(film)
    assert _changed_box(_frame(out, 0.75), _frame(cut, 0.75)) is None  # not before it is spoken
    assert _changed_box(_frame(out, 1.5), _frame(cut, 1.5)) is not None


def test_captions_json_moves_and_hides_captions_in_the_export(film, capsys):
    cut = _spoken_film(film)
    plain = run_export(film)
    _overrides(film, {"N01": {"phrases": [{"i": 0, "dx": 0.0, "dy": -0.5}, {"i": 1, "hide": True}]}})
    moved = run_export(film)
    before, after = (_changed_box(_frame(x, 1.5), _frame(cut, 1.5)) for x in (plain, moved))
    assert after[1] == pytest.approx(before[1] - 320, abs=4) and after[0] == pytest.approx(before[0], abs=4)
    assert _changed_box(_frame(moved, 2.3), _frame(cut, 2.3)) is None
    assert "off the picture" not in capsys.readouterr().out
    _overrides(film, {"N01": {"phrases": [{"i": 0, "dy": 0.5}]}, "N09": {"hide": True}})
    run_export(film)
    said = capsys.readouterr().out
    assert "'Once upon a time,' is moved off the picture" in said and "N09 is not a line" in said


def test_stale_caption_overrides_are_warned_about(film, capsys):
    from story_shorts.export import caption_cues
    from story_shorts.narrate import line_hash

    cut = _spoken_film(film)
    now = line_hash({"text": LINE})
    _overrides(film, {"N01": {"text_sha1": now, "phrases": [{"i": 0, "start_s": 0.25}]}})
    assert caption_cues(film, cut)[0].start == 0.75
    assert "stale" not in capsys.readouterr().out
    _overrides(film, {"N01": {"text_sha1": "0" * 40, "phrases": [{"i": 0, "start_s": 0.25}]}})
    assert caption_cues(film, cut)[0].start == 0.75  # still applied
    assert f"N01 was written for other words (its text_sha1 is stale; the line's is now {now})" in \
        capsys.readouterr().out


def test_a_recording_that_changed_since_the_cut_is_timed_by_length(film, capsys):
    from story_shorts.export import caption_cues

    cut = _spoken_film(film)
    cut.with_suffix(".edl.json").write_text(
        json.dumps({"narration": [{"id": "N01", "at_s": 0.5, "dur_s": 2.4}], "shots": []}), encoding="utf-8")
    assert caption_cues(film, cut)[0].start == 0.5
    assert "changed since the cut was built" in capsys.readouterr().out
    (film / "07_edit" / "vo" / "N01.wav").write_bytes(b"junk")  # not a WAV at all: still captioned, and named
    assert caption_cues(film, cut)[0].start == 0.5
    assert "N01.wav could not be read (EOFError)" in capsys.readouterr().out


def test_a_new_cut_and_export_are_numbered_above_the_highest(film, monkeypatch, capsys):
    """Low numbers that are free are not reused: every reader of "the latest" takes the highest."""
    _cut(film, (360, 640), n=5)
    make_clip(film / "08_exports" / "test-film_v7.mp4", seconds=1.0, size=(360, 640))
    assert next_numbered(film / "07_edit", "roughcut").name == "roughcut_v6.mp4"
    monkeypatch.chdir(film)
    assert main(["export", "--no-captions"]) == 0
    assert "saved 08_exports/test-film_v8.mp4 (from 07_edit/roughcut_v5.mp4)" in capsys.readouterr().out


def test_a_caption_ends_where_the_next_lines_caption_starts(film, capsys):
    """Two lines that overlap in time are never drawn on top of each other; one moved aside is left alone."""
    from story_shorts.export import caption_cues

    cut = _cut(film, (180, 320))
    texts = {"N01": "One two three four five, six seven eight nine ten.", "N02": "A later line."}
    (film / "01_story").mkdir(exist_ok=True)
    (film / "01_story" / "narration.json").write_text(json.dumps(
        {"voice": "", "lines": [{"id": i, "shot": "S01", "text": t} for i, t in texts.items()]}), encoding="utf-8")
    cut.with_suffix(".edl.json").write_text(json.dumps({"shots": [], "narration": [
        {"id": "N02", "at_s": 0.5, "dur_s": 2.0}, {"id": "N01", "at_s": 0.0, "dur_s": 2.0}]}), encoding="utf-8")
    first, later = caption_cues(film, cut)
    assert (first.start, first.end, later.start) == (0.0, 0.5, 0.5)
    said = capsys.readouterr().out
    assert "captions N01 and N02 would be on screen at once: N01's end at 0.50s" in said
    assert "captions N01: 'six seven eight nine ten.' would start after that and are not shown" in said
    (film / "01_story" / "captions.json").write_text(json.dumps(
        {"N02": {"phrases": [{"i": 0, "dy": -0.5}]}}), encoding="utf-8")
    assert [c.end for c in caption_cues(film, cut) if c.text.startswith("six")] == [2.0]
    assert "at once" not in capsys.readouterr().out


def test_a_short_track_loses_its_silent_ends_and_repeats_with_a_crossfade():
    from story_shorts.export import SEAM_S, loop_bed

    sr = 48000
    tone = 0.5 * np.sin(2 * np.pi * 220 * np.arange(10 * sr) / sr).astype(np.float32)
    quiet = np.zeros(3 * sr, np.float32)
    bed = np.stack([np.concatenate([quiet, tone, quiet])] * 2, axis=1)
    out, seams = loop_bed(bed, 30 * sr)
    assert len(out) == 30 * sr
    turn = len(tone) / sr - SEAM_S  # a repeat starts where the one before has SEAM_S left
    assert seams == pytest.approx([turn, 2 * turn, 3 * turn], abs=0.01)
    blocks = np.abs(out[: len(out) // 480 * 480, 0]).reshape(-1, 480).max(axis=1)
    assert blocks.min() > 0.3  # no hole at a seam, and none of the silent ends
    assert np.abs(np.diff(out[:, 0])).max() < 0.05  # no click: the tone's own steps are under 0.015
    same, none = loop_bed(bed, 5 * sr)
    assert none == [] and (same == bed[: 5 * sr]).all()


def test_a_track_a_little_short_of_the_film_is_not_repeated():
    from story_shorts.export import loop_bed

    sr = 48000
    for seconds, tail in ((59, 0), (59, 1), (56, 0)):  # the film is 60 s; `tail` s of the track are silent
        bed = np.zeros((seconds * sr, 2), np.float32)
        bed[: (seconds - tail) * sr] = 0.5
        out, seams = loop_bed(bed, 60 * sr)
        assert seams == [] and len(out) == 60 * sr
        assert (out[: len(bed)] == bed).all() and not out[len(bed):].any()
    assert loop_bed(np.full((54 * sr, 2), 0.5, np.float32), 60 * sr)[1]  # 6 s short: repeated
    assert loop_bed(np.full((8 * sr, 2), 0.5, np.float32), 10 * sr)[1]  # a fifth of a short film: repeated


@pytest.mark.ffmpeg
def test_a_slightly_short_track_is_faded_at_its_own_end(tmp_path, capsys):
    from story_shorts.export import mix_music

    sr = 48000
    cut = _sound_cut(tmp_path, "0", seconds=20.0)
    track = tmp_path / "music.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=19", str(track)],
                   check=True)
    mix = np.abs(mix_music(cut, track, [])[:, 0])
    assert mix[17 * sr] > 0.03
    assert mix[19 * sr - 100: 19 * sr].max() < 0.001 and mix[19 * sr:].max() < 0.001  # faded out, not cut off
    assert "not repeated, so it ends before the film does" in capsys.readouterr().out


def _sound_cut(root, expr, seconds=6.0):
    """A cut in 07_edit whose sound is the aevalsrc expression `expr`, the same on both sides."""
    out = root / "07_edit" / "roughcut_v1.mp4"
    out.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=180x320:r=24:d={seconds}",
                    "-f", "lavfi", "-i", f"aevalsrc='{expr}|{expr}':s=48000:d={seconds}", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", "-b:a", "192k", str(out)], check=True)
    return out


def _levels(path):
    from story_shorts.loudness import measure

    return measure(["-i", str(path)])


def _audio_md5(path):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-c", "copy", "-f", "md5", "-"],
                          capture_output=True, check=True).stdout


def test_export_brings_the_sound_to_the_asked_loudness(film, capsys):
    _sound_cut(film, "0.05*sin(2*PI*440*t)")
    out = run_export(film, captions=False)
    lufs, peak = _levels(out)
    assert lufs == pytest.approx(-14, abs=1) and peak <= -1
    assert "-> -14.0 LUFS" in capsys.readouterr().out
    assert clip_frames(out) == 144
    assert _levels(run_export(film, captions=False, loudness=-20))[0] == pytest.approx(-20, abs=1)


def test_the_limiter_holds_a_loud_moment_and_stays_with_the_picture(film, capsys):
    from story_shorts.cut import read_audio

    cut = _sound_cut(film, "0.1*sin(2*PI*440*t)+0.8*sin(2*PI*1000*t)*between(t,3,3.02)")
    out = run_export(film, captions=False)
    lufs, peak = _levels(out)
    assert lufs == pytest.approx(-14, abs=1) and peak <= -1
    said = capsys.readouterr().out
    assert "off the loudest moment (3.0" in said and "warn  sound: the limiter takes a lot off" in said
    starts = [np.argmax(np.abs(read_audio(x)[:, 0]) > 0.3) / 48000 for x in (cut, out)]
    assert starts[1] == pytest.approx(starts[0], abs=0.002)


def test_a_very_quiet_film_is_not_blown_up_and_silence_is_left(film, capsys):
    _sound_cut(film, "0.002*sin(2*PI*440*t)")
    before = _levels(film / "07_edit" / "roughcut_v1.mp4")[0]
    out = run_export(film, captions=False)
    assert _levels(out)[0] == pytest.approx(before + 15, abs=1)
    assert "the largest boost is +15 dB" in capsys.readouterr().out
    cut = _sound_cut(film, "0")
    out = run_export(film, captions=False)
    assert _audio_md5(out) == _audio_md5(cut)
    assert "the sound is silent" in capsys.readouterr().out


def test_loudness_off_keeps_the_cuts_own_sound(film, monkeypatch, capsys):
    cut = _sound_cut(film, "0.05*sin(2*PI*440*t)")
    monkeypatch.chdir(film)
    assert main(["export", "--no-captions", "--loudness", "off"]) == 0
    assert _audio_md5(film / "08_exports" / "test-film_v1.mp4") == _audio_md5(cut)
    assert "sound:" not in capsys.readouterr().out
    assert main(["export", "--no-captions", "--loudness", "-20"]) == 0
    assert "-> -20.0 LUFS" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["export", "--loudness", "14"])


@pytest.mark.ffmpeg
@pytest.mark.parametrize("hit_ms", [2, 5])  # 2: the first gain already meets the limit; 5: it is under it
def test_a_few_loud_moments_do_not_drive_the_limiter_without_end(tmp_path, monkeypatch, hit_ms):
    from story_shorts import loudness

    sr = 48000
    sound = (np.random.default_rng(0).standard_normal((20 * sr, 2)) * 0.001).astype(np.float32)
    hit = 0.89 * np.sin(2 * np.pi * 300 * np.arange(hit_ms * sr // 1000) / sr)
    for at in range(0, 20 * sr, 2 * sr):
        sound[at:at + len(hit)] = hit[:, None]
    tries, encode = [], loudness._encode

    def seen(raw, gain, ceiling, out):
        tries.append((gain, ceiling))
        encode(raw, gain, ceiling, out)

    monkeypatch.setattr(loudness, "_encode", seen)
    said = loudness.set_loudness(sound, -14.0, tmp_path)[1]
    peak = 20 * np.log10(0.89)
    assert max(peak + gain - ceiling for gain, ceiling in tries) <= loudness.MAX_LIMIT_DB + 0.2
    assert max(gain for gain, _ in tries) == tries[0][0]  # more gain would only feed the limiter
    assert any("short of -14: its peaks leave no more room" in line for line in said)


@pytest.mark.parametrize("before, peak, why", [
    (-24.0, -3.0, "the limiter already takes 8.5 dB off them"),  # no retry adds gain past 6 dB taken
    (-30.0, 0.0, "the limiter takes at most 10 dB off them"),  # the first gain asked for all it may
])
def test_a_film_left_short_says_what_held_it(tmp_path, monkeypatch, before, peak, why):
    from story_shorts import loudness

    monkeypatch.setattr(loudness, "_encode", lambda raw, gain, ceiling, out: None)
    heard = iter([(before, peak), *[(-15.3, -1.2)] * 3])
    monkeypatch.setattr(loudness, "measure", lambda source: next(heard))
    said = loudness.set_loudness(np.zeros((48000, 2), np.float32), -14.0, tmp_path)[1]
    assert any("short of -14" in line and why in line for line in said)


@pytest.mark.parametrize("music, advice", [(False, "add narration or music, or use"), (True, "add narration, or use")])
def test_a_very_quiet_film_is_not_told_to_add_music_it_has(tmp_path, monkeypatch, music, advice):
    from story_shorts import loudness

    monkeypatch.setattr(loudness, "_encode", lambda raw, gain, ceiling, out: None)
    heard = iter([(-40.0, -30.0), *[(-25.0, -15.0)] * 3])
    monkeypatch.setattr(loudness, "measure", lambda source: next(heard))
    said = loudness.set_loudness(np.zeros((48000, 2), np.float32), -14.0, tmp_path, music=music)[1]
    assert any(advice in line for line in said)


@pytest.mark.ffmpeg
def test_music_that_is_the_only_sound_is_not_lowered(tmp_path):
    from story_shorts.export import mix_music

    track = tmp_path / "music.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=6", str(track)],
                   check=True)
    alone = np.abs(mix_music(_sound_cut(tmp_path, "0"), track, [])[:, 0])
    under = np.abs(mix_music(_sound_cut(tmp_path, "0.05*sin(2*PI*440*t)"), track, [])[:, 0])
    assert alone[48000] == pytest.approx(0.354, abs=0.02)  # the track's own level (mono, on two channels)
    assert under[48000] < 0.12  # 18 dB down, plus the cut's own tone


HIT = "0.5*sin(2*PI*440*t)*between(t,3,3.5)"
TALK = "0.05*sin(2*PI*440*t)*between(t,20,22)"


@pytest.mark.ffmpeg
@pytest.mark.parametrize("sound, laid, spans, db", [
    (TALK, None, [], -18),  # takes that speak for 2 s of a long film
    (f"{HIT}+{TALK}", 3.0, [], -18),  # the same beside a laid effect
    (HIT, 3.0, [], -10),  # only a laid effect
    (HIT, None, [], 0),  # under 1 s of sound, none of it laid
    ("0.003*sin(2*PI*440*t)", None, [], 0),  # faint room tone
    (HIT, 3.0, [(3.0, 0.5)], -18),  # a narration line
])
def test_the_music_is_lowered_as_far_as_what_is_under_it_needs(tmp_path, capsys, sound, laid, spans, db):
    from story_shorts.export import mix_music

    track = tmp_path / "music.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=30", str(track)],
                   check=True)
    cut = _sound_cut(tmp_path, sound, seconds=30.0)
    if laid is not None:
        op = {"op": "sfx", "at_s": laid, "in_s": 0, "out_s": 0.5}
        cut.with_suffix(".edl.json").write_text(json.dumps({"shots": [{"start_frame": 0, "ops": [op]}]}),
                                                encoding="utf-8")
    bed = np.abs(mix_music(cut, track, spans)[48000, 0])  # where the cut itself is silent or faint
    assert bed == pytest.approx(0.354 * 10 ** (db / 20), abs=0.01)
    said = capsys.readouterr().out
    assert (f"music: at {db} dB, " if db else "music: at its own level, ") in said


@pytest.mark.ffmpeg
@pytest.mark.parametrize("smooth", [True, False])
def test_a_bed_laid_across_talking_takes_does_not_turn_the_music_up(film, capsys, smooth):
    """Only the cut knows the takes' own sound once an effect lies over all of it."""
    from story_shorts.cut import build_cut
    from story_shorts.export import mix_music

    track = film / "music.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=4", str(track)],
                   check=True)
    _setup(film, [("S01", "A", None, None), ("S02", "B", None, None)])
    path = film / "05_prompts" / "shots.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    said = []
    for bed in (False, True):
        if bed:
            sfx = film / "07_edit" / "sfx" / "bed.wav"
            sfx.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.1*sin(2*PI*220*t):d=4",
                            str(sfx)], check=True)
            spec["shots"][0]["edit"] = {"sfx": [{"file": "07_edit/sfx/bed.wav", "at_s": 0}]}
            path.write_text(json.dumps(spec), encoding="utf-8")
        cut = build_cut(film, film / "07_edit" / f"bed{bed:d}.mp4", smooth=smooth)
        capsys.readouterr()
        mix_music(cut, track, [])
        said.append(capsys.readouterr().out)
    assert said[0] == said[1] and "music: at -18 dB" in said[0]


@pytest.mark.ffmpeg
def test_a_shortfall_nobody_can_hear_is_not_mentioned(tmp_path, capsys):
    from story_shorts.export import mix_music

    track = tmp_path / "music.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=19.99", str(track)],
                   check=True)
    mix_music(_sound_cut(tmp_path, "0", seconds=20.0), track, [])
    assert "listen there" not in capsys.readouterr().out


@pytest.mark.ffmpeg
@pytest.mark.parametrize("sound, laid, spans, counted, say", [
    (HIT, 3.0, [], False, True),  # an earlier cut: what is under the effect may be the take's own sound
    (HIT, 3.0, [], True, False),
    (HIT, None, [], False, False),  # no effect to hide anything
    (HIT, 3.0, [(3.0, 0.5)], False, False),  # the narration sets the level
    (f"{HIT}+{TALK}", 25.0, [], False, False),  # the takes are heard outside the effect, so the level is the lowest
])
def test_an_earlier_cut_without_the_count_of_the_takes_sound_asks_to_be_cut_again(tmp_path, capsys, sound, laid,
                                                                                  spans, counted, say):
    from story_shorts.export import mix_music

    track = tmp_path / "music.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=30", str(track)],
                   check=True)
    cut = _sound_cut(tmp_path, sound, seconds=30.0)
    ops = [] if laid is None else [{"op": "sfx", "at_s": laid, "in_s": 0, "out_s": 0.5}]
    record = {"shots": [{"start_frame": 0, "ops": ops}], **({"own_sound_s": 0.0} if counted else {})}
    cut.with_suffix(".edl.json").write_text(json.dumps(record), encoding="utf-8")
    mix_music(cut, track, spans)
    assert ("run `story-shorts cut` again" in capsys.readouterr().out) == say


@pytest.mark.ffmpeg
@pytest.mark.parametrize("spans, said", [
    ([], "music: at -6 dB, as --music-db asks\n"),
    ([(3.0, 0.5)], "music: at -6 dB, as --music-db asks, and lowered 8 dB more under each narration line\n"),
])
def test_music_db_sets_the_music_between_the_lines_whatever_is_under_it(tmp_path, capsys, spans, said):
    from story_shorts.export import mix_music

    track = tmp_path / "music.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=6", str(track)],
                   check=True)
    bed = np.abs(mix_music(_sound_cut(tmp_path, "0"), track, spans, -6.0)[:, 0])
    assert capsys.readouterr().out == said
    assert bed[48000] == pytest.approx(0.354 * 10 ** (-6 / 20), abs=0.01)
    if spans:
        assert bed[round(3.25 * 48000)] == pytest.approx(0.354 * 10 ** (-14 / 20), abs=0.01)


@pytest.mark.parametrize("value", ["-61", "13", "loud", "nan"])
def test_music_db_out_of_range_is_refused(film, monkeypatch, capsys, value):
    monkeypatch.chdir(film)
    with pytest.raises(SystemExit):
        main(["export", "--music", "m.wav", "--music-db", value])
    assert "give a level from -60 to 12 dB" in capsys.readouterr().err


def test_music_db_without_music_is_refused(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["export", "--music-db", "-12"]) == 2
    assert "give --music too" in capsys.readouterr().err
