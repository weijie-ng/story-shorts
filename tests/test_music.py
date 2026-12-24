"""`story-shorts music`: the Lyria call, its price and cap, and what is kept of each reply."""
import base64
import io
import json
import urllib.error
import wave

import pytest

from conftest import spend_lines
from story_shorts import cli, music
from story_shorts.backends import lyria
from story_shorts.project import ProjectError

BRIEF = "01_story/brief.md"


def wav(seconds=1.0, fill=b"\0\0"):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(fill * int(8000 * seconds))
    return buf.getvalue()


def ok(audio=None, status="completed"):
    audio = wav() if audio is None else audio
    return json.dumps({"id": "int-1", "status": status, "steps": [
        {"type": "user_input", "content": [{"type": "text", "text": "the request, echoed"}]},
        {"type": "model_output", "content": [
            {"type": "text", "text": "[Intro] soft piano"},
            {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(audio).decode()}]}]}).encode()


def http(status, code, message="no"):
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    return urllib.error.HTTPError(lyria.API_URL, status, "x", {}, io.BytesIO(body))


@pytest.fixture
def sent(monkeypatch):
    """The requests made. `sent.replies` queues what each gets: bytes are the body, an exception is raised."""
    class Sent(list):
        replies = []

    calls = Sent()

    def urlopen(req, timeout=None):
        calls.append((req, timeout))
        reply = calls.replies.pop(0) if calls.replies else ok()
        if isinstance(reply, BaseException):
            raise reply
        return io.BytesIO(reply)

    monkeypatch.setattr(lyria.urllib.request, "urlopen", urlopen)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return calls


@pytest.fixture
def scored(film):
    """A film whose brief says what the music should be."""
    path = film / BRIEF
    path.write_text(path.read_text(encoding="utf-8").replace(
        "(style, instruments and tempo, no artist or song names)", "warm solo piano, slow."), encoding="utf-8")
    return film


def made(root):
    folder = root / music.MUSIC_DIR
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_dry_run_prints_the_price_and_the_whole_prompt_without_a_key(scored, sent, capsys):
    (scored / ".env").unlink()
    assert music.run_music(scored, seconds=60, dry_run=True) is None
    out = capsys.readouterr().out
    assert music.PROMPT.format(seconds=60, mood="warm solo piano, slow") in out
    assert "US$0.10" in out and "07_edit/music/music_v1.wav" in out and "provisional" in out
    assert not sent and not made(scored) and not spend_lines(scored)


def test_one_request_carries_the_mood_and_the_length_and_asks_not_to_be_stored(scored, sent, capsys):
    path = music.run_music(scored, seconds=60)
    [(req, timeout)] = sent
    assert req.full_url == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert req.get_method() == "POST" and req.get_header("X-goog-api-key") == "test-key" and timeout == 300
    assert json.loads(req.data) == {
        "model": "lyria-4", "input": music.PROMPT.format(seconds=60, mood="warm solo piano, slow"),
        "response_format": {"type": "audio", "mime_type": "audio/wav"}, "store": False}
    assert path == scored / "07_edit/music/music_v1.wav" and path.read_bytes() == wav()
    notes = path.with_suffix(".md").read_text(encoding="utf-8")
    assert "lyria-4" in notes and "int-1" in notes and "[Intro] soft piano" in notes and "SynthID" in notes
    assert "the request, echoed" not in notes
    [line] = spend_lines(scored)
    assert (line["command"], line["usd"], line["detail"]) == ("music", 0.10, "lyria-4, interaction int-1")
    assert "listen" in capsys.readouterr().out


def test_every_version_is_kept(scored, sent):
    sent.replies[:] = [ok(wav(1.0)), ok(wav(2.0))]
    first = music.run_music(scored, seconds=60)
    second = music.run_music(scored, seconds=60, mood="  brass\nfanfare. ")
    assert [first.name, second.name] == ["music_v1.wav", "music_v2.wav"]
    assert first.read_bytes() == wav(1.0) and second.read_bytes() == wav(2.0)
    assert "Mood and sound: brass fanfare. Keep" in json.loads(sent[1][0].data)["input"]
    assert len(spend_lines(scored)) == 2
    first.unlink()  # a number is never reused below the highest
    assert music.run_music(scored, seconds=60).name == "music_v3.wav"


def test_no_mood_and_no_length_stop_before_any_call(film, sent):
    with pytest.raises(ProjectError, match=r"Music / sound mood.*--mood"):
        music.run_music(film, seconds=60)
    with pytest.raises(ProjectError, match="--seconds"):
        music.run_music(film, mood="calm")
    with pytest.raises(ProjectError, match="above zero"):
        music.run_music(film, mood="calm", seconds=0)
    assert not sent and not spend_lines(film)


@pytest.mark.parametrize("film_s, asked", [(30, 45), (60, 60), (400, 300)])
def test_the_length_asked_stays_in_what_the_model_makes(scored, sent, film_s, asked):
    music.run_music(scored, seconds=film_s)
    assert f"about {asked} seconds long" in json.loads(sent[0][0].data)["input"]


@pytest.mark.ffmpeg
def test_the_length_is_the_latest_cuts(scored, sent, make_clip, capsys):
    make_clip(scored / "07_edit/roughcut_v1.mp4", seconds=2.0)
    make_clip(scored / "07_edit/roughcut_v2.mp4", seconds=61.0, size=(36, 64), fps=2, audio=False)
    music.run_music(scored, dry_run=True)
    assert "asking for 61 s (film: 61 s, from roughcut_v2.mp4)" in capsys.readouterr().out


def test_the_cap_refuses_before_the_call(scored, sent):
    toml = scored / "story-shorts.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("# cap_usd = 25.00", "cap_usd = 0.05"), encoding="utf-8")
    with pytest.raises(ProjectError, match="budget cap"):
        music.run_music(scored, seconds=60)
    assert not sent and not spend_lines(scored)


@pytest.mark.parametrize("reply, says", [
    (http(400, "prohibited_content"), "does not bill a blocked request"),
    (http(403, "permission_denied"), "Nothing was billed"),
    (http(500, "api_error"), "may have been billed"),
    (TimeoutError("timed out"), "may have been billed"),
    (urllib.error.URLError("reset"), "may have been billed"),
])
def test_a_refused_or_lost_call_is_made_once_and_logs_nothing(scored, sent, reply, says):
    sent.replies[:] = [reply]
    with pytest.raises(ProjectError, match=says):
        music.run_music(scored, seconds=60)
    assert len(sent) == 1 and not spend_lines(scored) and not made(scored)


def test_ctrl_c_during_the_call_says_it_may_be_billed(scored, sent, capsys):
    sent.replies[:] = [KeyboardInterrupt()]
    with pytest.raises(KeyboardInterrupt):
        music.run_music(scored, seconds=60)
    assert lyria.MAYBE_BILLED in capsys.readouterr().err
    assert len(sent) == 1 and not spend_lines(scored) and not made(scored)


def test_the_key_is_never_printed(scored, sent):
    sent.replies[:] = [http(400, "invalid_request", "bad key test-key")]
    with pytest.raises(ProjectError) as e:
        music.run_music(scored, seconds=60)
    assert "test-key" not in str(e.value) and "bad key ***" in str(e.value)


@pytest.mark.parametrize("body", [
    json.dumps({"id": "int-9", "status": "failed", "steps": []}).encode(),
    json.dumps({"steps": [{"type": "model_output", "content": [{"type": "audio", "data": "abc"}]}]}).encode(),
    b"[1, 2]",
    b"<html>not JSON</html>",
])
def test_a_reply_without_audio_is_logged_and_kept_whole(scored, sent, body):
    sent.replies[:] = [body]
    with pytest.raises(ProjectError, match="logged as billed"):
        music.run_music(scored, seconds=60)
    assert made(scored) == ["music_v1.reply.json"]
    assert (scored / music.MUSIC_DIR / "music_v1.reply.json").read_bytes() == body
    [line] = spend_lines(scored)
    assert line["usd"] == 0.10 and line["detail"].startswith("billed, no audio saved")
    assert music.run_music(scored, seconds=60).name == "music_v2.wav"


@pytest.mark.parametrize("reply, ext", [
    ({"output_audio": {"mime_type": "audio/mpeg", "data": base64.b64encode(b"ID3xx").decode()}}, ".mp3"),
    ({"outputs": [{"type": "audio", "data": base64.b64encode(wav()).decode()}]}, ".wav"),
])
def test_audio_in_another_place_is_still_saved(scored, sent, reply, ext):
    sent.replies[:] = [json.dumps(reply).encode()]
    path = music.run_music(scored, seconds=60)
    assert path.suffix == ext and path.stat().st_size


def test_an_unfinished_status_is_said(scored, sent, capsys):
    sent.replies[:] = [ok(status="requires_continuation")]
    music.run_music(scored, seconds=60)
    assert "may be incomplete" in capsys.readouterr().out


def test_the_spend_is_logged_before_the_file_is_written(scored, sent, monkeypatch):
    def full(*a):
        assert spend_lines(scored)
        raise OSError("disk full")

    monkeypatch.setattr(music, "_save", full)
    with pytest.raises(ProjectError, match="paid and logged"):
        music.run_music(scored, seconds=60)


def test_the_films_own_model_and_price_are_used(scored, sent):
    toml = scored / "story-shorts.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('music = "lyria-4"', 'music = "lyria-next"')
                    .replace("music_call = 0.1", "music_call = 0.25"), encoding="utf-8")
    music.run_music(scored, seconds=60)
    assert json.loads(sent[0][0].data)["model"] == "lyria-next"
    assert spend_lines(scored)[0]["usd"] == 0.25


def test_the_command_runs_from_the_cli(scored, sent, monkeypatch, capsys):
    monkeypatch.chdir(scored)
    assert cli.main(["music", "--seconds", "60", "--mood", "calm strings", "--dry-run"]) == 0
    assert "calm strings" in capsys.readouterr().out and not sent
