import json
import wave

import pytest

from fakes import FakeTts
from conftest import spend_lines
from story_shorts.cli import main
from story_shorts.narrate import run_narrate
from story_shorts.project import DEFAULT_MODELS, DEFAULT_PRICES, ProjectError

LINES = [
    {"id": "N01", "shot": "S01", "offset_s": 0.3, "text": "Once there was a quiet hill."},
    {"id": "N02", "shot": "S02", "offset_s": 0.3, "text": "Then the snow came down."},
]


@pytest.fixture
def narr(film):
    (film / "01_story" / "narration.json").write_text(json.dumps({"voice": "", "lines": LINES}), encoding="utf-8")
    voice = film / "02_references" / "voice"
    voice.mkdir(parents=True, exist_ok=True)
    (voice / "narrator.md").write_text(
        "# Narrator\n\n## Locked voice\nPaste.\n\n> warm, calm, unhurried\n> storybook pace\n\n## Delivery rules\n> not this\n",
        encoding="utf-8")
    return film


def takes(root):
    return json.loads((root / "07_edit" / "vo" / "takes.json").read_text(encoding="utf-8"))


def set_text(root, i, text):
    p = root / "01_story" / "narration.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["lines"][i]["text"] = text
    p.write_text(json.dumps(d), encoding="utf-8")


def test_defaults():
    assert DEFAULT_MODELS["tts"]
    assert DEFAULT_PRICES["tts_per_s"] > 0


def test_records_each_line(narr):
    tts = FakeTts()
    assert run_narrate(narr, tts=tts) == ["N01", "N02"]
    vo = narr / "07_edit" / "vo"
    with wave.open(str(vo / "N01.wav")) as w:
        assert (w.getnchannels(), w.getframerate()) == (1, 48000)
    t = takes(narr)
    assert set(t) == {"N01", "N02"}
    assert t["N01"]["voice"] == "Sulafat" and t["N01"]["dur_s"] == 1.0 and t["N01"]["cost_usd"] == 0.001
    assert t["N01"]["model"] == DEFAULT_MODELS["tts"] and len(t["N01"]["text_sha1"]) == 40
    assert tts.calls[0]["style"] == "warm, calm, unhurried storybook pace"
    spend = spend_lines(narr)
    assert [(s["command"], s["item"]) for s in spend] == [("narrate", "N01"), ("narrate", "N02")]


def test_skips_unchanged_text(narr):
    run_narrate(narr, tts=FakeTts())
    tts = FakeTts()
    assert run_narrate(narr, tts=tts) == []
    assert tts.calls == []


def test_force_rerecords(narr):
    run_narrate(narr, tts=FakeTts())
    tts = FakeTts()
    assert run_narrate(narr, force=True, only=["N02"], tts=tts) == ["N02"]
    assert len(tts.calls) == 1


def test_changed_text_rerecords(narr):
    run_narrate(narr, tts=FakeTts())
    set_text(narr, 1, "Then the rain came down.")
    tts = FakeTts()
    assert run_narrate(narr, tts=tts) == ["N02"]
    assert tts.calls[0]["text"] == "Then the rain came down."


def test_dry_run_spends_nothing(narr, capsys):
    tts = FakeTts()
    assert run_narrate(narr, dry_run=True, tts=tts) == ["N01", "N02"]
    out = capsys.readouterr().out
    assert "Estimate (not a quote)" in out and "N01" in out
    assert tts.calls == [] and spend_lines(narr) == []
    assert not (narr / "07_edit" / "vo").exists()


def test_audition_leaves_takes_alone(narr):
    run_narrate(narr, tts=FakeTts())
    before = takes(narr)
    tts = FakeTts()
    run_narrate(narr, audition=["N01"], voices=["Kore", "Achird"], tts=tts)
    vo = narr / "07_edit" / "vo"
    assert (vo / "audition" / "Kore_N01.wav").exists() and (vo / "audition" / "Achird_N01.wav").exists()
    assert takes(narr) == before and len(tts.calls) == 2


def test_audition_needs_known_voices(narr):
    with pytest.raises(ProjectError, match="Nope"):
        run_narrate(narr, audition=["N01"], voices=["Nope"], tts=FakeTts())
    with pytest.raises(ProjectError, match="voices"):
        run_narrate(narr, audition=["N01"], tts=FakeTts())


def test_unknown_line_id(narr):
    with pytest.raises(ProjectError, match="N99"):
        run_narrate(narr, only=["N99"], tts=FakeTts())


def test_missing_locked_voice_raises(narr):
    (narr / "02_references" / "voice" / "narrator.md").unlink()
    with pytest.raises(ProjectError, match="narrator.md"):
        run_narrate(narr, tts=FakeTts())


def test_unfilled_locked_voice_raises(narr):
    (narr / "02_references" / "voice" / "narrator.md").write_text("## Locked voice\n> <describe the voice>\n", encoding="utf-8")
    with pytest.raises(ProjectError, match="Locked voice"):
        run_narrate(narr, tts=FakeTts())


def test_cli_dry_run(narr, monkeypatch, capsys):
    monkeypatch.chdir(narr)
    assert main(["narrate", "--dry-run", "--only", "N01"]) == 0
    assert "Estimate (not a quote)" in capsys.readouterr().out


def test_cli_missing_narration(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["narrate", "--dry-run"]) == 2
    assert "narration.json" in capsys.readouterr().err


def test_billed_line_keeps_its_spend_line_when_the_file_move_fails(narr, monkeypatch):
    """The spend line is written as soon as speak returns, before the file moves that can fail."""
    import os
    real = os.replace

    def locked(src, dst, *a, **k):
        if str(dst).endswith("N01.wav"):
            raise PermissionError("being used by another process")
        return real(src, dst, *a, **k)

    monkeypatch.setattr("story_shorts.narrate.os.replace", locked)
    tts = FakeTts()
    with pytest.raises(ProjectError, match=r"N01.*\.part\.wav"):
        run_narrate(narr, tts=tts, only=["N01"])
    assert len(tts.calls) == 1
    assert [(s["command"], s["item"]) for s in spend_lines(narr)] == [("narrate", "N01")]


def test_a_failing_speak_keeps_the_line_id_in_the_error(narr):
    """The backend's own ProjectError (as GeminiTts raises) is named by its line."""
    class Failing:
        def speak(self, text, voice, style, out):
            raise ProjectError("the TTS reply held no audio")

    with pytest.raises(ProjectError) as e:
        run_narrate(narr, tts=Failing(), only=["N01"])
    assert str(e.value).startswith("N01: ") and "no audio" in str(e.value)
    assert spend_lines(narr) == []


def test_takes_json_that_cannot_be_saved_says_the_recording_is_in_place(narr, monkeypatch):
    """The move has happened: the error names the .wav, holds the entry to add by hand and warns off --force."""
    import os
    real = os.replace
    attempts = []

    def locked(src, dst, *a, **k):
        if str(dst).endswith("takes.json"):
            attempts.append(1)
            raise PermissionError("being used by another process")
        return real(src, dst, *a, **k)

    monkeypatch.setattr("story_shorts.narrate.os.replace", locked)
    monkeypatch.setattr("story_shorts.narrate.time.sleep", lambda s: None)
    tts = FakeTts()
    with pytest.raises(ProjectError) as e:
        run_narrate(narr, tts=tts, only=["N01"])
    msg = str(e.value)
    assert len(attempts) > 1  # tried again before giving up
    assert "07_edit/vo/N01.wav" in msg and ".part.wav" not in msg
    assert "being used by another process" in msg and "--force" in msg and "not" in msg.split("--force")[0][-20:]
    entry = json.loads(msg[msg.index('{"N01"'):msg.rindex("}") + 1])["N01"]
    assert entry["voice"] and entry["dur_s"] == 1.0 and entry["cost_usd"] == 0.001
    vo = narr / "07_edit" / "vo"
    assert (vo / "N01.wav").exists() and not (vo / "N01.wav.part.wav").exists()
    assert not (vo / "takes.json").exists()
    assert [(s["command"], s["item"]) for s in spend_lines(narr)] == [("narrate", "N01")]


def _locked_takes(monkeypatch):
    import os
    real = os.replace

    def locked(src, dst, *a, **k):
        if str(dst).endswith("takes.json"):
            raise PermissionError("being used by another process")
        return real(src, dst, *a, **k)

    monkeypatch.setattr("story_shorts.narrate.os.replace", locked)
    monkeypatch.setattr("story_shorts.narrate.time.sleep", lambda s: None)


def test_a_forced_line_whose_save_fails_says_to_replace_the_old_entry(narr, monkeypatch):
    """The old entry stays in takes.json and would read as up to date: the message says to replace it."""
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    _locked_takes(monkeypatch)
    with pytest.raises(ProjectError) as e:
        run_narrate(narr, tts=FakeTts(), only=["N01"], force=True)
    assert "add this entry" in str(e.value).lower()
    assert "replace the entry the line already has" in str(e.value)
    assert ("Do not run the line again, with or without --force, until the entry is in 07_edit/vo/takes.json: "
            "a run before that records it, and pays for it, again") in str(e.value)


def _no_entry_stop(narr):
    vo = narr / "07_edit" / "vo"
    vo.mkdir(parents=True, exist_ok=True)
    (vo / "N01.wav").write_bytes(b"x")
    with pytest.raises(ProjectError) as e:
        run_narrate(narr, tts=FakeTts(), only=["N01"])
    return str(e.value)


def test_a_wav_with_no_takes_entry_names_both_cases_and_that_force_pays_again(narr):
    msg = _no_entry_stop(narr)
    assert msg.startswith("N01: 07_edit/vo/N01.wav exists with no takes.json entry")
    assert "paid for" in msg and "save failed" in msg and "by hand" in msg  # case 1: narrate made it
    assert "made elsewhere" in msg  # case 2
    after_force = msg[msg.index("--force"):]
    assert "pays" in after_force or "costs money" in after_force
    assert msg.index("by hand") < msg.index("--force")  # the first advice is not --force


def test_editor_skill_bullet_matches_the_narrate_stop():
    """The editor skill's bullet about the stop says the same two cases as the code."""
    from conftest import PLUGIN
    text = (PLUGIN / "skills" / "editor" / "SKILL.md").read_text(encoding="utf-8")
    bullet = next(l for l in text.splitlines() if "exists with no takes.json entry" in l)
    assert "paid for" in bullet and "save failed" in bullet and "by hand" in bullet
    assert "made elsewhere" in bullet and "--force" in bullet and "pays again" in bullet
    assert bullet.index("by hand") < bullet.index("--force")


def test_takes_json_save_succeeds_on_a_later_try(narr, monkeypatch):
    import os
    real = os.replace
    fails = [2]

    def brief_lock(src, dst, *a, **k):
        if str(dst).endswith("takes.json") and fails[0]:
            fails[0] -= 1
            raise PermissionError("locked")
        return real(src, dst, *a, **k)

    monkeypatch.setattr("story_shorts.narrate.os.replace", brief_lock)
    monkeypatch.setattr("story_shorts.narrate.time.sleep", lambda s: None)
    assert run_narrate(narr, tts=FakeTts(), only=["N01"]) == ["N01"]
    assert "N01" in takes(narr)


class LongTts(FakeTts):
    """Like FakeTts but each recording is 2 s, so a first and a second take differ in bytes and length."""

    def speak(self, text, voice, style, out):
        super().speak(text, voice, style, out)
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"\x00\x00" * 96000)
        return 0.002


def _vo(root):
    return root / "07_edit" / "vo"


def _stamp(monkeypatch, stamp="20261209-101500"):
    import time
    monkeypatch.setattr(time, "strftime", lambda fmt: stamp)
    return stamp


def test_force_moves_the_old_take_to_old_and_notes_it_in_takes_json(narr, monkeypatch, capsys):
    stamp = _stamp(monkeypatch)
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    first = (_vo(narr) / "N01.wav").read_bytes()
    before = takes(narr)["N01"]
    capsys.readouterr()
    run_narrate(narr, tts=LongTts(), only=["N01"], force=True)
    second = (_vo(narr) / "N01.wav").read_bytes()
    assert len(first) != len(second)
    assert (_vo(narr) / "_old" / f"N01-{stamp}.wav").read_bytes() == first
    t = takes(narr)["N01"]
    assert t["dur_s"] == 2.0
    assert t["old"] == [{"file": f"_old/N01-{stamp}.wav", **before}] and before["dur_s"] == 1.0
    out = capsys.readouterr().out
    assert f"N01: previous take kept at 07_edit/vo/_old/N01-{stamp}.wav" in out
    assert out.index("N01: 2.00s") < out.index("previous take kept")


def test_changed_text_moves_the_old_take_too(narr, monkeypatch):
    stamp = _stamp(monkeypatch)
    run_narrate(narr, tts=FakeTts())
    old_hash = takes(narr)["N02"]["text_sha1"]
    set_text(narr, 1, "Then the rain came down.")
    run_narrate(narr, tts=LongTts())
    t = takes(narr)["N02"]
    assert t["old"][0]["file"] == f"_old/N02-{stamp}.wav" and t["old"][0]["text_sha1"] == old_hash
    assert t["text_sha1"] != old_hash
    assert "old" not in takes(narr)["N01"]


def test_a_first_recording_moves_nothing_and_has_no_old_key(narr):
    run_narrate(narr, tts=FakeTts())
    assert not (_vo(narr) / "_old").exists()
    assert all("old" not in v for v in takes(narr).values())


def test_a_second_forced_run_adds_to_the_history_in_order(narr, monkeypatch):
    stamp = _stamp(monkeypatch)
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    run_narrate(narr, tts=LongTts(), only=["N01"], force=True)
    run_narrate(narr, tts=FakeTts(), only=["N01"], force=True)
    old = takes(narr)["N01"]["old"]
    assert [o["file"] for o in old] == [f"_old/N01-{stamp}.wav", f"_old/N01-{stamp}-2.wav"]
    assert [o["dur_s"] for o in old] == [1.0, 2.0]
    assert takes(narr)["N01"]["dur_s"] == 1.0


def test_a_line_recorded_after_its_wav_is_gone_keeps_its_earlier_takes(narr, monkeypatch):
    stamp = _stamp(monkeypatch)
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    run_narrate(narr, tts=LongTts(), only=["N01"], force=True)
    (_vo(narr) / "N01.wav").unlink()
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    assert [o["file"] for o in takes(narr)["N01"]["old"]] == [f"_old/N01-{stamp}.wav"]
    assert len(list((_vo(narr) / "_old").glob("N01-*.wav"))) == 1


def test_force_over_a_hand_made_wav_with_no_entry_keeps_it(narr, monkeypatch):
    stamp = _stamp(monkeypatch)
    _vo(narr).mkdir(parents=True)
    (_vo(narr) / "N01.wav").write_bytes(b"hand made")
    run_narrate(narr, tts=FakeTts(), only=["N01"], force=True)
    assert (_vo(narr) / "_old" / f"N01-{stamp}.wav").read_bytes() == b"hand made"
    assert takes(narr)["N01"]["old"] == [{"file": f"_old/N01-{stamp}.wav"}]


def test_a_failing_speak_leaves_the_old_take_and_its_entry(narr):
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    wav, before = (_vo(narr) / "N01.wav").read_bytes(), takes(narr)

    class Failing:
        def speak(self, text, voice, style, out):
            raise ProjectError("the TTS reply held no audio")

    with pytest.raises(ProjectError):
        run_narrate(narr, tts=Failing(), only=["N01"], force=True)
    assert (_vo(narr) / "N01.wav").read_bytes() == wav and takes(narr) == before
    assert not (_vo(narr) / "_old").exists()


def test_an_empty_recording_leaves_the_old_take(narr):
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    wav, before = (_vo(narr) / "N01.wav").read_bytes(), takes(narr)

    class Empty(FakeTts):
        def speak(self, text, voice, style, out):
            with wave.open(str(out), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(48000)
            return 0.001

    with pytest.raises(ProjectError, match="the audio is empty"):
        run_narrate(narr, tts=Empty(), only=["N01"], force=True)
    assert (_vo(narr) / "N01.wav").read_bytes() == wav and takes(narr) == before
    assert not (_vo(narr) / "_old").exists()


def test_a_failed_swap_puts_the_old_take_back(narr, monkeypatch):
    import os
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    wav = (_vo(narr) / "N01.wav").read_bytes()
    real = os.replace

    def locked(src, dst, *a, **k):
        if str(src).endswith(".part.wav"):
            raise PermissionError("being used by another process")
        return real(src, dst, *a, **k)

    monkeypatch.setattr("story_shorts.narrate.os.replace", locked)
    with pytest.raises(ProjectError, match=r"N01.*\.part\.wav"):
        run_narrate(narr, tts=LongTts(), only=["N01"], force=True)
    assert (_vo(narr) / "N01.wav").read_bytes() == wav
    assert not list((_vo(narr) / "_old").glob("*.wav"))
    assert (_vo(narr) / "N01.wav.part.wav").exists()
    assert [s["item"] for s in spend_lines(narr)] == ["N01", "N01"]


def test_a_failed_swap_and_put_back_names_both_files(narr, monkeypatch):
    import os
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    real = os.replace

    def locked(src, dst, *a, **k):
        if str(dst).endswith("N01.wav"):
            raise PermissionError("being used by another process")
        return real(src, dst, *a, **k)

    monkeypatch.setattr("story_shorts.narrate.os.replace", locked)
    with pytest.raises(ProjectError) as e:
        run_narrate(narr, tts=LongTts(), only=["N01"], force=True)
    msg = str(e.value)
    assert "_old/N01-" in msg and ".part.wav" in msg
    assert len(list((_vo(narr) / "_old").glob("N01-*.wav"))) == 1


def test_dry_run_with_force_moves_nothing(narr):
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    wav, tts = (_vo(narr) / "N01.wav").read_bytes(), FakeTts()
    run_narrate(narr, dry_run=True, force=True, tts=tts)
    assert (_vo(narr) / "N01.wav").read_bytes() == wav and tts.calls == []
    assert not (_vo(narr) / "_old").exists()


def test_audition_never_touches_the_line_wav_or_old(narr):
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    wav = (_vo(narr) / "N01.wav").read_bytes()
    run_narrate(narr, audition=["N01"], voices=["Kore"], tts=LongTts())
    assert (_vo(narr) / "N01.wav").read_bytes() == wav
    assert not (_vo(narr) / "_old").exists()


def test_takes_json_keeps_another_runs_entry_written_meanwhile(narr):
    """Two runs on different lines: the later save must not drop the entry the other run wrote meanwhile."""
    other = {"voice": "Sulafat", "model": "m", "text_sha1": "a" * 40, "dur_s": 1.0, "cost_usd": 0.001}

    class Parallel(FakeTts):
        def speak(self, text, voice, style, out):
            if "snow" in text:
                _vo(narr).mkdir(parents=True, exist_ok=True)
                (_vo(narr) / "takes.json").write_text(json.dumps({"N01": other}), encoding="utf-8")
            return super().speak(text, voice, style, out)

    run_narrate(narr, tts=Parallel(), only=["N02"])
    t = takes(narr)
    assert t["N01"] == other and "N02" in t


@pytest.mark.parametrize("bad", ["[]", "not json"])
def test_takes_json_that_is_not_an_object_at_save_time_gets_the_run_takes(narr, bad):
    class Clobber(FakeTts):
        def speak(self, text, voice, style, out):
            _vo(narr).mkdir(parents=True, exist_ok=True)
            (_vo(narr) / "takes.json").write_text(bad, encoding="utf-8")
            return super().speak(text, voice, style, out)

    run_narrate(narr, tts=Clobber(), only=["N01"])
    assert list(takes(narr)) == ["N01"]


def _two_takes(narr, monkeypatch):
    """N01 recorded at 1 s, then again at 2 s: the 1 s take is in _old/. Returns its stamp and bytes."""
    stamp = _stamp(monkeypatch)
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    first = (_vo(narr) / "N01.wav").read_bytes()
    run_narrate(narr, tts=LongTts(), only=["N01"], force=True)
    assert (_vo(narr) / "N01.wav").read_bytes() != first
    return stamp, first


def test_restore_puts_the_newest_take_back_for_free(narr, monkeypatch, capsys):
    stamp, first = _two_takes(narr, monkeypatch)
    second = (_vo(narr) / "N01.wav").read_bytes()
    lines_before, current = len(spend_lines(narr)), takes(narr)["N01"]
    capsys.readouterr()
    monkeypatch.setattr("time.strftime", lambda fmt: "20261209-111111")
    run_narrate(narr, restore="N01")
    assert (_vo(narr) / "N01.wav").read_bytes() == first
    assert len(spend_lines(narr)) == lines_before
    t = takes(narr)["N01"]
    assert t["dur_s"] == 1.0 and "file" not in t
    cur = {k: v for k, v in current.items() if k != "old"}
    assert t["old"] == [{"file": "_old/N01-20261209-111111.wav", **cur}]
    assert (_vo(narr) / "_old" / "N01-20261209-111111.wav").read_bytes() == second
    out = capsys.readouterr().out
    assert f"N01: put back the take from {stamp} (Sulafat, 1.00s); the take it replaced is at " in out
    assert "differ" not in out


def test_restore_twice_swaps_back(narr, monkeypatch):
    _, first = _two_takes(narr, monkeypatch)
    second = (_vo(narr) / "N01.wav").read_bytes()
    run_narrate(narr, restore="N01")
    run_narrate(narr, restore="N01")
    assert (_vo(narr) / "N01.wav").read_bytes() == second
    assert takes(narr)["N01"]["dur_s"] == 2.0
    assert len(takes(narr)["N01"]["old"]) == 1


def test_restore_take_picks_by_stamp(narr, monkeypatch):
    stamp, first = _two_takes(narr, monkeypatch)
    run_narrate(narr, tts=FakeTts(), only=["N01"], force=True)  # a third take; the 1 s and 2 s are in _old/
    assert [o["file"] for o in takes(narr)["N01"]["old"]] == [f"_old/N01-{stamp}.wav", f"_old/N01-{stamp}-2.wav"]
    run_narrate(narr, restore="N01", take=f"{stamp}-2")
    assert takes(narr)["N01"]["dur_s"] == 2.0
    assert [o["file"] for o in takes(narr)["N01"]["old"]][0] == f"_old/N01-{stamp}.wav"
    assert len(takes(narr)["N01"]["old"]) == 2


def test_restore_with_nothing_to_restore_says_so(narr):
    run_narrate(narr, tts=FakeTts(), only=["N01"])
    with pytest.raises(ProjectError, match="N01: no earlier take to put back"):
        run_narrate(narr, restore="N01")


def test_restore_unknown_take_lists_the_stamps(narr, monkeypatch):
    stamp, _ = _two_takes(narr, monkeypatch)
    with pytest.raises(ProjectError, match=rf"N01: no earlier take named nope. Earlier takes: {stamp}"):
        run_narrate(narr, restore="N01", take="nope")


def test_restore_with_missing_file_says_so(narr, monkeypatch):
    stamp, _ = _two_takes(narr, monkeypatch)
    (_vo(narr) / "_old" / f"N01-{stamp}.wav").unlink()
    with pytest.raises(ProjectError, match=rf"N01: the earlier take's file 07_edit/vo/_old/N01-{stamp}.wav is missing"):
        run_narrate(narr, restore="N01")


def test_restore_unknown_line(narr):
    with pytest.raises(ProjectError, match="N99"):
        run_narrate(narr, restore="N99")


@pytest.mark.parametrize("extra", [{"force": True}, {"only": ["N01"]}, {"audition": ["N01"]}, {"dry_run": True}])
def test_restore_cannot_go_with_force_only_audition_or_dry_run(narr, extra):
    with pytest.raises(ProjectError, match="--restore cannot go with --force, --only, --audition or --dry-run"):
        run_narrate(narr, restore="N01", **extra)


def test_take_needs_restore(narr):
    with pytest.raises(ProjectError, match="--take needs --restore"):
        run_narrate(narr, take="20261209-101500", tts=FakeTts())


def test_restore_of_other_words_warns_and_a_plain_run_would_record_it(narr, monkeypatch, capsys):
    _two_takes(narr, monkeypatch)
    set_text(narr, 0, "Once there was a quiet valley.")
    capsys.readouterr()
    run_narrate(narr, restore="N01")
    out = capsys.readouterr().out
    assert "N01: these words differ from the line in narration.json." in out
    assert "story-shorts narrate --dry-run" in out and "story-shorts timing refuses the line until the words match" in out and "put the old words back in narration.json" in out
    assert run_narrate(narr, dry_run=True, only=["N01"]) == ["N01"]


def test_restore_that_cannot_swap_the_file_says_nothing_changed(narr, monkeypatch):
    _two_takes(narr, monkeypatch)
    second = (_vo(narr) / "N01.wav").read_bytes()
    before = takes(narr)
    import os
    from pathlib import Path
    real, fails = os.replace, []

    def locked(src, dst, *a, **k):
        if Path(dst).name == "N01.wav" and Path(src).parent.name == "_old" and not fails:
            fails.append(1)
            raise PermissionError("locked")
        return real(src, dst, *a, **k)
    monkeypatch.setattr("story_shorts.narrate.os.replace", locked)
    with pytest.raises(ProjectError, match="could not put the earlier take back .*nothing was changed"):
        run_narrate(narr, restore="N01")
    assert (_vo(narr) / "N01.wav").read_bytes() == second
    assert takes(narr) == before


def test_restore_whose_swap_and_put_back_both_fail_says_to_move_the_current_take_back(narr, monkeypatch):
    stamp, _first = _two_takes(narr, monkeypatch)
    before = takes(narr)
    import os
    from pathlib import Path
    real = os.replace

    def locked(src, dst, *a, **k):
        if Path(dst).name == "N01.wav":
            raise PermissionError("locked")
        return real(src, dst, *a, **k)
    monkeypatch.setattr("story_shorts.narrate.os.replace", locked)
    with pytest.raises(ProjectError) as e:
        run_narrate(narr, restore="N01")
    msg = str(e.value)
    assert "could not put the earlier take back" in msg and f"07_edit/vo/_old/N01-{stamp}-2.wav" in msg
    assert "move it back to 07_edit/vo/N01.wav" in msg and f"_old/N01-{stamp}.wav" in msg
    assert "new recording" not in msg
    assert takes(narr) == before
    assert (_vo(narr) / "_old" / f"N01-{stamp}.wav").exists() and (_vo(narr) / "_old" / f"N01-{stamp}-2.wav").exists()


def test_restore_of_a_take_narrate_did_not_make_says_so(narr, monkeypatch, capsys):
    stamp = _stamp(monkeypatch)
    _vo(narr).mkdir(parents=True)
    (_vo(narr) / "N01.wav").write_bytes(b"hand made")
    run_narrate(narr, tts=FakeTts(), only=["N01"], force=True)
    capsys.readouterr()
    run_narrate(narr, restore="N01")
    assert (_vo(narr) / "N01.wav").read_bytes() == b"hand made"
    out = capsys.readouterr().out
    assert f"N01: put back the take from {stamp}; the take it replaced is at " in out
    assert "N01: narrate did not make this take" in out and "0.00s" not in out and "differ" not in out


def test_restore_whose_takes_save_fails_gives_the_entry_to_add(narr, monkeypatch):
    _two_takes(narr, monkeypatch)
    _locked_takes(monkeypatch)
    with pytest.raises(ProjectError) as e:
        run_narrate(narr, restore="N01")
    msg = str(e.value)
    assert "the earlier take is back at 07_edit/vo/N01.wav" in msg and "paid" not in msg
    assert '"dur_s": 1.0' in msg


def test_cli_restore(narr, monkeypatch, capsys):
    _two_takes(narr, monkeypatch)
    monkeypatch.chdir(narr)
    assert main(["narrate", "--restore", "N01"]) == 0
    assert "put back the take from" in capsys.readouterr().out
    assert takes(narr)["N01"]["dur_s"] == 1.0


def test_editor_and_director_skills_say_a_re_recorded_take_goes_to_old_and_how_to_restore():
    from conftest import PLUGIN
    editor = (PLUGIN / "skills" / "editor" / "SKILL.md").read_text(encoding="utf-8")
    bullet = next(l for l in editor.splitlines() if "keeps its old take" in l)
    assert "_old/" in bullet and "--restore" in bullet and "takes.json" in bullet and "`story-shorts timing` refuses the line until the words match" in bullet
    director = (PLUGIN / "skills" / "director" / "SKILL.md").read_text(encoding="utf-8")
    assert "07_edit/vo/_old/" in director and "narrate --restore" in director


def test_a_second_audition_keeps_the_first_in_old(narr):
    run_narrate(narr, audition=["N01"], voices=["Kore"], tts=FakeTts())
    aud = _vo(narr) / "audition"
    first = (aud / "Kore_N01.wav").read_bytes()
    run_narrate(narr, audition=["N01"], voices=["Kore"], tts=LongTts())
    kept = list((aud / "_old").glob("Kore_N01-*.wav"))
    assert len(kept) == 1 and kept[0].read_bytes() == first
    assert (aud / "Kore_N01.wav").read_bytes() != first
    assert not list(aud.glob("*.part*"))
