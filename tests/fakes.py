"""Test doubles for the image backends."""
import io
from collections import namedtuple
from pathlib import Path

ImageCall = namedtuple("ImageCall", "model refs prompt")


class FakeImages:
    """An ImageBackend that draws a solid 9:16 PNG per call and costs 0.13.

    generate() gets no job id, so `fail_on` is matched against the prompt: a call raises
    when any string in `fail_on` appears in its prompt (tests put a marker such as
    "job-b" in each job's prompt). Every call is recorded in `calls` as an
    ImageCall(model, refs, prompt) named tuple, failed ones included.
    """

    def __init__(self, fail_on=(), echo_first=False):
        self.fail_on = set(fail_on)
        self.echo_first = echo_first  # return the first input file unchanged, as a model that ignores an edit does
        self.calls = []

    def generate(self, model, refs, prompt, aspect, size):
        from PIL import Image

        self.calls.append(ImageCall(model, list(refs), prompt))
        for marker in self.fail_on:
            if marker in prompt:
                raise RuntimeError(f"fake failure for {marker}")
        if self.echo_first and refs:
            return Path(refs[0]).read_bytes(), 0.13
        buf = io.BytesIO()
        Image.new("RGB", (90, 160), (200, 120, 60)).save(buf, "PNG")
        return buf.getvalue(), 0.13


class FakeVideo:
    """A VideoBackend that writes a synthetic clip of `seconds` (2 s by default) per call and costs 0.138, whatever
    length was asked for (Omni has returned double length).

    Every call is recorded in `calls` as a dict, failed ones included. `last_id` mimics OmniAPI's interaction id and
    `last_shape` its request shape. `size` is the (width, height) of every clip it writes: 9:16 by default, so a
    test that wants a wrong-shape take passes another. `fps` is the frame rate of every clip, and `audio` whether it
    carries a sound track (None: it carries one when the call asked for sound, like a model that sets it). `sizes` is
    a list of sizes, one per clip written in order (the call after the list ends uses `size`)."""

    def __init__(self, fail=False, seconds=2.0, size=(180, 320), fps=24, audio=True, sizes=None):
        self.sizes = list(sizes or [])
        self.written = 0
        self.fps = fps
        self.audio = audio
        self.fail = fail
        self.seconds = seconds
        self.size = size
        self.calls = []
        self.last_id = None
        self.last_shape = ""
        self.last_file = None  # as OmniAPI's
        self.billed = None

    def _clip(self, out, asked=True):
        from helpers import make_clip

        size = self.sizes[self.written] if self.written < len(self.sizes) else self.size
        self.written += 1
        make_clip(out, seconds=self.seconds, size=size, fps=self.fps,
                  audio=asked if self.audio is None else self.audio)
        self.last_file = out

    def generate(self, prompt, images, roles, res, duration, out, audio=True):
        self.calls.append({"prompt": prompt, "images": list(images), "roles": roles, "res": res,
                           "duration": duration, "out": out, "audio": audio})
        self.last_id = None
        self.last_shape = "generate, frames or references"
        if self.fail:
            print("fake failure")
            return None
        self.last_id = f"fake-{len(self.calls)}"
        self._clip(out, audio)
        return 0.138

    def recover(self, interaction_id, out):
        """Like OmniAPI.recover: write the finished interaction's video to `out`; False when there is none."""
        self.calls.append({"recover": interaction_id, "out": out})
        if self.fail:
            print("fake failure")
            return False
        self._clip(out)
        return True

    def edit(self, clip, instruction, res, out, refs=(), audio=True):
        self.calls.append({"edit": instruction, "clip": clip, "res": res, "out": out, "refs": list(refs),
                           "audio": audio})
        self.last_shape = "edit task, uploaded clip"
        if self.fail:
            return None
        self._clip(out, audio)
        return 0.138


class FakeReviewer:
    """A Reviewer that returns `reply` (or raises it, when it is an exception). Calls are recorded as (images, prompt)."""

    def __init__(self, reply, usage=None):
        self.reply = reply
        self.calls = []
        self.video_fps = []  # the video_fps of each call (None when not given)
        if usage is not None:
            self.last_usage = usage

    def review(self, images, prompt, schema, *, video_fps=None):
        self.calls.append((list(images), prompt))
        self.video_fps.append(video_fps)
        if isinstance(self.reply, Exception):
            raise self.reply
        return dict(self.reply)


class FakeTts:
    """A TtsBackend that writes a 1 s silent mono 48 kHz WAV per call and costs 0.001. Calls are recorded in `calls`."""

    def __init__(self):
        self.calls = []

    def speak(self, text, voice, style, out):
        import wave

        self.calls.append({"text": text, "voice": voice, "style": style, "out": out})
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"\x00\x00" * 48000)
        return 0.001


TUNNEL_HOST = "https://made-up-words-here.trycloudflare.com"
_FAKE_CLOUDFLARED = """
import os, sys, time
with open(sys.argv[1], "w") as f:
    f.write(f"{os.getpid()}\\n{sys.argv[sys.argv.index('--url') + 1]}")
print("INF |  %s  |", file=sys.stderr, flush=True)
print("INF Registered tunnel connection connIndex=0", file=sys.stderr, flush=True)
time.sleep(120)
""" % TUNNEL_HOST


def fake_cloudflared(monkeypatch, tmp_path):
    """Stand a script in for cloudflared, and send requests for its public address to the local server it was given.
    Returns a function giving (the script's pid, that server's address) of the tunnel opened last."""
    import sys

    from story_shorts import source_host

    script, seen = tmp_path / "fake_cloudflared.py", tmp_path / "tunnel.txt"
    script.write_text(_FAKE_CLOUDFLARED, encoding="utf-8")

    def opened():
        pid, origin = seen.read_text(encoding="utf-8").splitlines()
        return int(pid), origin

    fetch = source_host._fetch
    monkeypatch.setattr(source_host, "_command", lambda: [sys.executable, str(script), str(seen)])
    monkeypatch.setattr(source_host, "_fetch",
                        lambda url, headers, limit: fetch(url.replace(TUNNEL_HOST, opened()[1]), headers, limit))
    monkeypatch.setattr(source_host, "_flush_dns", lambda: None)
    monkeypatch.setattr(source_host, "DNS_SETTLE_S", 0)
    monkeypatch.setattr(source_host, "VERIFY_GAP_S", 0)
    return opened

