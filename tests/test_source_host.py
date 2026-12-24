"""The public URL of a driver video: the one-file server, the quick tunnel (cloudflared is a fake script here; the
server is the real one) and the checks on a URL. Nothing leaves the machine."""
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from fakes import TUNNEL_HOST, fake_cloudflared
from helpers import _clay_shot, _shots
from story_shorts import progress, source_host
from story_shorts.doctor import run_checks
from story_shorts.project import ProjectError

VIDEO = b"\x00\x00\x00\x18ftypisom" + bytes(range(256)) * 20


def get(url, **headers):
    """(status, headers, body) of a local request."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, b""


def closed(url) -> bool:
    try:
        urllib.request.urlopen(url, timeout=20)
    except urllib.error.HTTPError:
        return False
    except urllib.error.URLError:
        return True
    return False


def test_the_server_serves_one_random_path_and_nothing_else():
    with source_host.serve(VIDEO) as (port, path), source_host.serve(VIDEO) as (_, other):
        base = f"http://127.0.0.1:{port}"
        assert path != other and len(path) > 30 and path.endswith(".mp4")
        status, headers, body = get(base + path)
        assert (status, body, headers["Content-Type"]) == (200, VIDEO, "video/mp4")
        for wrong in ("/", other, path[:-1], path + "x", "/..%2f" + path[1:]):
            assert get(base + wrong)[0] == 404, wrong
        status, headers, body = get(base + path, Range="bytes=4-11")
        assert (status, body) == (206, VIDEO[4:12])
        assert headers["Content-Range"] == f"bytes 4-11/{len(VIDEO)}"
        assert get(base + path, Range="bytes=-3")[2] == VIDEO[-3:]
        for bad in (f"bytes={len(VIDEO)}-", "bytes=9-2", "bytes=0-1,5-6", "lines=1-2"):
            status, headers, _ = get(base + path, Range=bad)
            assert status == 416 and headers["Content-Range"] == f"bytes */{len(VIDEO)}", bad
        head = urllib.request.urlopen(urllib.request.Request(base + path, method="HEAD"), timeout=20)
        assert head.headers["Content-Length"] == str(len(VIDEO)) and head.read() == b""
    assert closed(base + path)


@pytest.mark.parametrize("fails", [False, True], ids=["on exit", "on an error"])
def test_the_tunnel_is_checked_and_closed(monkeypatch, tmp_path, capsys, fails):
    opened = fake_cloudflared(monkeypatch, tmp_path)
    seen = {}
    try:
        with source_host.quick_tunnel(VIDEO) as url:
            pid, origin = opened()
            seen.update(pid=pid, url=url.replace(TUNNEL_HOST, origin))
            assert url.startswith(TUNNEL_HOST + "/") and origin.startswith("http://127.0.0.1:")
            assert get(seen["url"])[2] == VIDEO and progress._alive(pid)
            if fails:
                raise KeyboardInterrupt
    except KeyboardInterrupt:
        assert fails
    assert not progress._alive(seen["pid"]) and closed(seen["url"])
    out = capsys.readouterr().out
    assert f"tunnel open: {TUNNEL_HOST}" in out and "tunnel closed" in out


@pytest.mark.parametrize("script, message", [
    ("import sys; print('ERR failed to request quick tunnel', file=sys.stderr)", "gave no tunnel address and stopped"),
    ("import time; time.sleep(60)", "gave no tunnel address within"),
    (f"import sys, time; print({TUNNEL_HOST!r}, file=sys.stderr, flush=True); time.sleep(60)",
     "did not connect the tunnel within"),
])
def test_a_tunnel_that_does_not_come_up_submits_nothing(monkeypatch, tmp_path, script, message):
    import sys

    f = tmp_path / "broken.py"
    f.write_text(script, encoding="utf-8")
    monkeypatch.setattr(source_host, "_command", lambda: [sys.executable, str(f)])
    monkeypatch.setattr(source_host, "URL_WAIT_S", 5)
    monkeypatch.setattr(source_host, "REGISTER_WAIT_S", 1)
    with pytest.raises(ProjectError, match=message + ".*Nothing was submitted"):
        with source_host.quick_tunnel(VIDEO):
            pass


def test_a_killed_command_takes_cloudflared_with_it(monkeypatch, tmp_path):
    opened = fake_cloudflared(monkeypatch, tmp_path)
    killed = f"""
import os, sys
from story_shorts import source_host
source_host._command = lambda: [sys.executable, {str(tmp_path / "fake_cloudflared.py")!r}, {str(tmp_path / "tunnel.txt")!r}]
source_host._flush_dns = lambda: None
source_host.DNS_SETTLE_S = 0
source_host.url_problem = lambda url, expect=None: ""
with source_host.quick_tunnel({VIDEO[:64]!r}):
    os._exit(9)  # no finally and no atexit runs, as after a kill
"""
    run = subprocess.run([sys.executable, "-c", killed], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, timeout=120)
    assert run.returncode == 9
    pid = opened()[0]
    deadline = time.monotonic() + 30
    while progress._alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    left = progress._alive(pid)
    if left:
        os.kill(pid, signal.SIGTERM)
    assert not left


def test_the_api_address_in_an_error_is_not_taken_for_the_tunnel():
    line = 'ERR failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel": timeout'
    assert source_host.TUNNEL_URL.search(line) is None
    assert source_host.TUNNEL_URL.search(f"INF |  {TUNNEL_HOST}  |")[0] == TUNNEL_HOST


def test_a_tunnel_that_does_not_serve_the_video_submits_nothing(monkeypatch, tmp_path):
    opened = fake_cloudflared(monkeypatch, tmp_path)
    monkeypatch.setattr(source_host, "_fetch", lambda url, headers, limit: (530, b""))
    monkeypatch.setattr(source_host, "VERIFY_TRIES", 3)
    with pytest.raises(ProjectError, match="does not serve the video: it answered HTTP 530"):
        with source_host.quick_tunnel(VIDEO):
            pass
    assert not progress._alive(opened()[0])


def test_a_tunnel_opens_only_when_the_url_is_asked_for(monkeypatch):
    monkeypatch.setattr(source_host, "quick_tunnel", lambda data: pytest.fail("no tunnel for a run that sends nothing"))
    with source_host.hosted(VIDEO):
        pass


@pytest.mark.parametrize("answer, message", [
    ((302, b""), "redirects"),
    ((404, b""), "answered HTTP 404"),
    ((200, b"<!doctype html><title>download</title>"), "not an mp4"),
    ((200, VIDEO + b"x"), "not the approved driver"),
    ((200, VIDEO[:-1]), "not the approved driver"),
])
def test_a_users_url_must_serve_the_file_itself(monkeypatch, answer, message):
    monkeypatch.setattr(source_host, "_fetch", lambda url, headers, limit: (answer[0], answer[1][:limit]))
    with pytest.raises(ProjectError, match=f"--source-url: .*{message}.*Nothing was submitted"):
        source_host.check_url("https://example.org/a.mp4", VIDEO)


def test_a_users_url_must_be_https(monkeypatch):
    monkeypatch.setattr(source_host, "_fetch", lambda *a: pytest.fail("not fetched"))
    for url in ("http://example.org/a.mp4", "file:///C:/a.mp4", "example.org/a.mp4"):
        with pytest.raises(ProjectError, match="not an https URL"):
            source_host.check_url(url, VIDEO)


def test_a_redirect_is_not_followed():
    class Moved(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/other.mp4")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Moved)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert "redirects (HTTP 302)" in source_host.url_problem(f"http://127.0.0.1:{server.server_address[1]}/a.mp4")
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def no_cloudflared(monkeypatch, tmp_path):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.setenv(var, str(tmp_path))


def test_a_missing_cloudflared_says_how_to_install_it_or_do_without(no_cloudflared, tmp_path):
    with pytest.raises(ProjectError, match="needs cloudflared.*winget install.*--source-url.*Nothing was submitted"):
        with source_host.quick_tunnel(VIDEO):
            pass
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "cloudflared.exe").write_bytes(b"")
    assert source_host.find_cloudflared() == str(tmp_path / "tools" / "cloudflared.exe")


def test_doctor_checks_cloudflared_for_a_film_with_a_driver_shot(film, no_cloudflared):
    def line():
        return next((c for c in run_checks(film) if c.name.startswith("cloudflared")), None)

    assert line() is None, "a film with no driver shot needs none"
    _shots(film, [_clay_shot("S01", route="driver")])
    check = line()
    assert check is not None and not check.ok and "--source-url" in check.fix
