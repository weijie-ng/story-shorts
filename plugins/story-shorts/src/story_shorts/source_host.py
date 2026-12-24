"""Put one video on a public https URL for as long as a paid job needs it, and check a URL before it is sent.

A video model that edits a clip fetches it itself, so the clip must be on the open web. Two ways, both asked for by
the user: a Cloudflare quick tunnel from this machine (no account; one random path on a loopback server that holds
the video's bytes and nothing else; closed when the command ends, however it ends: cloudflared runs under `tether`,
so it goes even when the command is killed), or a URL the user hosts. Free
file hosts are not used: they serve web pages for direct links, fail often, and keep copies.

Only the bytes handed in are served: nothing is read from the film folder while the tunnel is open."""
import atexit
import contextlib
import hashlib
import http.client
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from story_shorts import tether
from story_shorts.backends.openrouter import _NoRedirect
from story_shorts.project import ProjectError

TUNNEL_URL = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")  # api.: named when a request fails
REGISTERED = "Registered tunnel connection"
URL_WAIT_S, REGISTER_WAIT_S = 90, 60
# A new tunnel name asked for too early is cached by Windows as "does not exist" for minutes, so wait before the first
# request and flush the cache.
DNS_SETTLE_S, VERIFY_TRIES, VERIFY_GAP_S, FETCH_TIMEOUT_S = 12, 60, 3, 20
HEAD_BYTES = 1024
INSTALL = ("install cloudflared (Windows: winget install Cloudflare.cloudflared; "
           "https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/), or host the "
           "file yourself and give --source-url")
_sleep = time.sleep  # a test seam


def find_cloudflared() -> "str | None":
    """The cloudflared program: on PATH, else in the folders its Windows installers use."""
    found = shutil.which("cloudflared")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    places = [Path.home() / "tools" / "cloudflared.exe",
              *(Path(os.environ[v]) / "cloudflared" / "cloudflared.exe"
                for v in ("ProgramFiles(x86)", "ProgramFiles") if os.environ.get(v)),
              *([Path(local) / "Microsoft" / "WinGet" / "Links" / "cloudflared.exe"] if local else [])]
    return next((str(p) for p in places if p.is_file()), None)


def doctor_line() -> tuple:
    """(name, ok, fix) of doctor's line for a film with a driver shot."""
    return "cloudflared (for `shot --tunnel`)", find_cloudflared() is not None, INSTALL


def _command() -> list:
    exe = find_cloudflared()
    if exe is None:
        raise ProjectError(f"--tunnel needs cloudflared, which was not found: {INSTALL}. Nothing was submitted.")
    return [exe]


# ---------------------------------------------------------------- the one-file server

def byte_range(header: str, size: int) -> "tuple | None":
    """(first, last) byte of a Range header over `size` bytes; None when it is not one satisfiable byte range."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not m or not (m[1] or m[2]):
        return None
    if not m[1]:  # the last N bytes
        first, last = max(0, size - int(m[2])), size - 1
    else:
        first, last = int(m[1]), min(int(m[2]), size - 1) if m[2] else size - 1
    return (first, last) if first <= last and first < size else None


@contextlib.contextmanager
def serve(data: bytes):
    """A loopback server with `data` at one random path and nothing anywhere else: yields (port, path)."""
    path = "/" + secrets.token_urlsafe(24) + ".mp4"

    class One(BaseHTTPRequestHandler):
        server_version, sys_version = "story-shorts", ""

        def do_GET(self):
            self._send(True)

        def do_HEAD(self):
            self._send(False)

        def log_message(self, *a):
            pass

        def _send(self, body):
            if self.path.split("?")[0] != path:
                self.send_error(404)
                return
            asked = self.headers.get("Range")
            span = (0, len(data) - 1) if asked is None else byte_range(asked, len(data))
            if span is None:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(data)}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            first, last = span
            self.send_response(200 if asked is None else 206)
            if asked is not None:
                self.send_header("Content-Range", f"bytes {first}-{last}/{len(data)}")
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(last - first + 1))
            self.end_headers()
            if body:
                with contextlib.suppress(ConnectionError):  # the other side may stop early
                    self.wfile.write(data[first:last + 1])
                    print(f"video fetched: bytes {first}-{last} of {len(data)}", flush=True)

    server = ThreadingHTTPServer(("127.0.0.1", 0), One)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1], path
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------- checking a URL

def _fetch(url: str, headers: dict, limit: int) -> tuple:
    """(status, at most `limit` bytes). A redirect is not followed."""
    request = urllib.request.Request(url, headers={"User-Agent": "story-shorts", **headers})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=FETCH_TIMEOUT_S) as r:
            return r.status, r.read(limit)
    except urllib.error.HTTPError as e:
        return e.code, b""


def url_problem(url: str, expect: "bytes | None" = None) -> str:
    """Why `url` must not be sent to a video model, or "": it must answer with an mp4 itself, with no redirect and no
    web page. With `expect` the whole file is read and must be those bytes; without it only its head is read."""
    try:
        if expect is None:
            status, data = _fetch(url, {"Range": f"bytes=0-{HEAD_BYTES - 1}"}, HEAD_BYTES)
        else:
            status, data = _fetch(url, {}, len(expect) + 1)
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
        return f"it could not be fetched ({e})"
    if 300 <= status < 400:
        return f"it redirects (HTTP {status}); give the direct link to the file"
    if status not in (200, 206):
        return f"it answered HTTP {status}"
    if b"ftyp" not in data[:64]:
        return "it is not an mp4 (a web page, not the file itself?)"
    if expect is not None and hashlib.sha256(data).digest() != hashlib.sha256(expect).digest():
        return "it is not the approved driver video (the bytes differ)"
    return ""


def check_url(url: str, data: bytes) -> None:
    """Refuse, before anything is submitted, a URL the user gave that does not serve exactly the video `data`."""
    parsed = urlparse(url)
    why = "it is not an https URL" if parsed.scheme != "https" or not parsed.hostname else url_problem(url, expect=data)
    if why:
        raise ProjectError(f"--source-url: {why}. Nothing was submitted.")


# ---------------------------------------------------------------- the tunnel

def _stop(process) -> None:
    """End cloudflared by closing its tether's pipe; a kill of the tether alone could leave cloudflared running."""
    with contextlib.suppress(OSError):
        process.stdin.close()
    try:
        process.wait(tether.STOP_WAIT_S + 15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(15)


def _wait_for(lines: list, process, reader, pattern, seconds: float, what: str) -> str:
    """The first match of `pattern` in what cloudflared has written, within `seconds`."""
    deadline = time.monotonic() + seconds
    while True:
        ended = process.poll() is not None
        if ended:
            reader.join(5)  # read what it wrote before it stopped
        if found := re.search(pattern, "".join(lines)):
            return found[0]
        if ended or time.monotonic() >= deadline:
            tail = " | ".join(line.strip() for line in lines[-3:])[-300:]
            raise ProjectError(f"cloudflared {what}{' and stopped' if ended else f' within {seconds:g} s'}: "
                               f"{tail or 'it wrote nothing'}. Nothing was submitted.")
        time.sleep(0.1)


def _flush_dns() -> None:
    if sys.platform == "win32":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["ipconfig", "/flushdns"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)


@contextlib.contextmanager
def quick_tunnel(data: bytes):
    """Open a Cloudflare quick tunnel to a server that holds `data`, check the public URL serves it, and yield the
    URL. The tunnel and the server are closed on the way out."""
    command = _command()
    with serve(data) as (port, path):
        try:
            process = subprocess.Popen(
                [sys.executable, "-I", tether.__file__, *command, "tunnel", "--no-autoupdate", "--url",
                 f"http://127.0.0.1:{port}"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace")
        except OSError as e:
            raise ProjectError(f"cloudflared could not be started ({e}). Nothing was submitted.") from None
        atexit.register(_stop, process)
        lines: list = []
        reader = threading.Thread(target=lambda: lines.extend(iter(process.stderr.readline, "")), daemon=True)
        reader.start()  # everything cloudflared says is on stderr, and an unread pipe would stop it
        try:
            print("opening a Cloudflare quick tunnel (about half a minute)", flush=True)
            host = _wait_for(lines, process, reader, TUNNEL_URL, URL_WAIT_S, "gave no tunnel address")
            _wait_for(lines, process, reader, REGISTERED, REGISTER_WAIT_S, "did not connect the tunnel")
            _sleep(DNS_SETTLE_S)
            _flush_dns()
            url = host + path
            for attempt in range(VERIFY_TRIES):
                why = url_problem(url)
                if not why:
                    break
                if attempt == VERIFY_TRIES - 1:
                    raise ProjectError(f"the tunnel does not serve the video: {why}. Nothing was submitted.")
                _sleep(VERIFY_GAP_S)
            print(f"tunnel open: {url}", flush=True)
            yield url
        finally:
            _stop(process)
            atexit.unregister(_stop)
            reader.join(5)
            process.stderr.close()
            print("tunnel closed", flush=True)


@contextlib.contextmanager
def hosted(data: bytes, source_url: "str | None" = None):
    """Yields a function that gives the public URL of `data`: the user's `source_url`, checked, else a quick tunnel.
    The URL is made at the first call, so nothing is opened for a run that stops before it sends."""
    with contextlib.ExitStack() as stack:
        made: list = []

        def url() -> str:
            if not made:
                if source_url:
                    check_url(source_url, data)
                    made.append(source_url)
                else:
                    made.append(stack.enter_context(quick_tunnel(data)))
            return made[0]

        yield url
