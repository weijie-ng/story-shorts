"""A client for a ComfyUI the user runs, for the free local features: `fix-frame`, the slow motion behind a cut's
`speed` edit and the sound effects of `sfx`. All of it is optional: story-shorts never starts, installs or changes a
ComfyUI, and every other command works without one.

`[local] comfy_url` in story-shorts.toml says where it listens (default DEFAULT_URL; "off" never asks). The graphs are
data (data/comfy/<name>.json: ComfyUI's API format, a title on every node) that the caller fills in. The node classes
and model files a graph names are what detection looks for, so a graph and its check cannot differ. An open port is not
enough: a ComfyUI with no models listens there too."""
import hashlib
import http.client
import ipaddress
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from story_shorts.project import CONFIG_NAME, ProjectError, load_config

DEFAULT_URL = "http://127.0.0.1:8188"
GRAPHS = Path(__file__).parent / "data" / "comfy"
# graph name -> what it is for, in doctor's words
FEATURES = {"qwen_edit": "masked frame edit (fix-frame)", "film": "slow motion (an edit's speed below 1)",
            "sfx": "sound effects (sfx)"}
# the node inputs that name a model file -> (the input, the folder under ComfyUI's models/)
MODEL_INPUTS = {"UNETLoader": ("unet_name", "diffusion_models"), "CLIPLoader": ("clip_name", "text_encoders"),
                "VAELoader": ("vae_name", "vae"), "CheckpointLoaderSimple": ("ckpt_name", "checkpoints"),
                "FrameInterpolationModelLoader": ("model_name", "frame_interpolation")}
PROBE_S = 3  # a local server answers at once; a closed port must not hold doctor up
LOOPBACK_S = 0.5  # a ComfyUI on this machine takes a connection at once
CALL_S = 120
RUN_S = 1800  # the first run loads the models, which takes minutes

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # a machine's proxy is not for its own ComfyUI


def url_for(root=None) -> "str | None":
    """Where the film at `root` (or no film) looks for ComfyUI, or None when that is turned off."""
    url = DEFAULT_URL
    if root is not None and (Path(root) / CONFIG_NAME).is_file():
        local = load_config(root).local
        unknown = [k for k in local if k != "comfy_url"]
        if unknown:
            raise ProjectError(f"{CONFIG_NAME}: [local] has unknown key(s) {', '.join(map(repr, unknown))}; the known "
                               "key is comfy_url")
        url = local.get("comfy_url", DEFAULT_URL)
    if url in ("", "off"):
        return None
    if not (isinstance(url, str) and url.startswith(("http://", "https://"))):
        raise ProjectError(f"{CONFIG_NAME}: [local] comfy_url = {url!r} is not valid; use a URL such as "
                           f'"{DEFAULT_URL}", or "off"')
    return url.rstrip("/")


def graph(name: str) -> dict:
    """A fresh copy of the graph `name`, for the caller to fill in."""
    return json.loads((GRAPHS / f"{name}.json").read_text(encoding="utf-8"))


def destination(url: str, stays: str = "stays in that ComfyUI's input/story-shorts folder") -> str:
    """The ComfyUI at `url` as the user is told of it before something is sent there: it may be another machine, where
    what is sent `stays`."""
    host = urllib.parse.urlparse(url).hostname or ""
    try:
        here = ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = host == "localhost"
    return f"ComfyUI at {url}" + ("" if here else f" (not this machine: what is sent leaves this one and {stays})")


def _loopback(url: str) -> str:
    """`url` with "localhost" given as the loopback address that answers, 127.0.0.1 first: Windows tries ::1 first and
    spends about 2 s on it before it reaches a ComfyUI on 127.0.0.1, on every call."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "http" or parts.hostname != "localhost":  # https: the certificate names "localhost"
        return url
    port = parts.port or 80
    for host, named in (("127.0.0.1", "127.0.0.1"), ("::1", "[::1]")):
        try:
            socket.create_connection((host, port), timeout=LOOPBACK_S).close()
        except OSError:
            continue
        return urllib.parse.urlunsplit(parts._replace(netloc=f"{named}:{port}"))
    return url


class Comfy:
    """The few calls of ComfyUI's HTTP API the local features use. Every failure is a ProjectError."""

    def __init__(self, url: str):
        self.url = url  # as the film's setting has it, for messages
        self._address = None  # where the calls go, found at the first one

    def _call(self, path: str, data: bytes = None, content_type: str = None, timeout: float = CALL_S) -> bytes:
        headers = {"Content-Type": content_type} if content_type else {}
        try:
            if self._address is None:
                self._address = _loopback(self.url)
            with _OPENER.open(urllib.request.Request(self._address + path, data, headers), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:  # a refused graph says why in the body
            body = e.read().decode("utf-8", "replace")[:2000]
            raise ProjectError(f"ComfyUI at {self.url} refused {path.split('?')[0]} ({e.code}): {body}") from None
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise ProjectError(f"ComfyUI at {self.url} did not answer {path.split('?')[0]} ({e})") from None

    def _json(self, path: str, payload: dict = None, timeout: float = CALL_S) -> dict:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        raw = self._call(path, data, "application/json" if data else None, timeout)
        try:
            found = json.loads(raw)
            if not isinstance(found, dict):
                raise ValueError
        except ValueError:
            raise ProjectError(f"{self.url} does not answer like a ComfyUI ({path})") from None
        return found

    def stats(self) -> dict:
        return self._json("/system_stats", timeout=PROBE_S)

    def missing(self, wanted: dict, timeout: float = CALL_S) -> list:
        """What the graph `wanted` needs that this ComfyUI lacks, as "node X" and "model folder/file". A model the
        server lists under a subfolder is written into the graph as the server spells it."""
        found = []
        for node in wanted.values():
            cls = node["class_type"]
            info = self._json(f"/object_info/{urllib.parse.quote(cls)}", timeout=timeout).get(cls)
            if not info:
                found.append(f"node {cls}")
                continue
            if cls not in MODEL_INPUTS:
                continue
            key, folder = MODEL_INPUTS[cls]
            spec = info.get("input", {}).get("required", {}).get(key) or [[]]
            # the list of files: the input's first item, or its "options" in the newer form ["COMBO", {...}]
            names = spec[0] if isinstance(spec[0], list) else (spec[1] if len(spec) > 1 else {}).get("options", [])
            want = node["inputs"][key]
            have = next((n for n in names if n.replace("\\", "/").rsplit("/", 1)[-1] == want), None)
            if have is None:
                found.append(f"model {folder}/{want}")
            else:
                node["inputs"][key] = have
        return found

    def upload(self, data: bytes, suffix: str) -> str:
        """Put a picture or a video in ComfyUI's input folder; returns the name a graph loads it by. The file is named
        by its content, so a re-run overwrites it rather than filling the folder."""
        name = f"ss_{hashlib.sha256(data).hexdigest()[:16]}{suffix}"
        edge = uuid.uuid4().hex
        parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                 for k, v in (("overwrite", "true"), ("type", "input"), ("subfolder", "story-shorts"))]
        parts.append(f'--{edge}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
                     "Content-Type: application/octet-stream\r\n\r\n".encode() + data + f"\r\n--{edge}--\r\n".encode())
        got = self._call("/upload/image", b"".join(parts), f"multipart/form-data; boundary={edge}")
        try:
            got = json.loads(got)
            return f"{got['subfolder']}/{got['name']}" if got.get("subfolder") else got["name"]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProjectError(f"ComfyUI at {self.url} did not say where it put the upload") from None

    def run(self, filled: dict, out_node: str, timeout: float = RUN_S) -> list:
        """Queue the graph, wait for it and return the files node `out_node` made, in order (for `fetch`)."""
        pid = self._json("/prompt", {"prompt": filled, "client_id": uuid.uuid4().hex}).get("prompt_id")
        if not pid:
            raise ProjectError(f"ComfyUI at {self.url} gave no prompt id")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            entry = self._json(f"/history/{pid}").get(pid)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    errors = [m[1].get("exception_message", "") for m in status.get("messages", [])
                              if m[0] == "execution_error"]
                    reason = " ".join(errors).strip()[:2000] or "no reason given"
                    raise ProjectError(f"the ComfyUI run failed: {reason}")
                output = entry.get("outputs", {}).get(out_node, {})
                items = next((output[k] for k in ("images", "videos", "gifs", "audio") if output.get(k)), None)
                if items:
                    return items
                if status.get("completed"):
                    raise ProjectError("the ComfyUI run finished without an output")
            time.sleep(0.5)
        raise ProjectError(f"the ComfyUI run did not finish in {timeout:.0f} s (prompt {pid}; see its queue)")

    def fetch(self, item: dict) -> bytes:
        query = {k: item.get(k, "") for k in ("filename", "subfolder", "type")}
        return self._call("/view?" + urllib.parse.urlencode(query))


def find(root=None) -> "tuple[Comfy | None, str]":
    """(client, "") for the ComfyUI that answers, else (None, why): "" when it is turned off."""
    url = url_for(root)
    if url is None:
        return None, ""
    client = Comfy(url)
    try:
        client.stats()
    except ProjectError:
        return None, f"no ComfyUI answers at {url}"
    return client, ""


def ready(root, name: str) -> "tuple[Comfy | None, dict, str]":
    """(client, graph, "") when the film's ComfyUI can run the graph `name`, else (None, graph, why not). Never
    raises: a bad setting is a reason too."""
    wanted = graph(name)
    try:
        client, why = find(root)
        if client is None:
            return None, wanted, why
        missing = client.missing(wanted)
    except ProjectError as e:
        return None, wanted, str(e)
    if missing:
        return None, wanted, f"ComfyUI at {client.url} lacks {', '.join(missing)}"
    return client, wanted, ""


def _gpu(stats: dict) -> str:
    cards = [d for d in stats.get("devices", []) if d.get("type") != "cpu" and d.get("vram_total")]
    if not cards:
        return "no GPU"
    card = max(cards, key=lambda d: d["vram_total"])
    return f"{card.get('name', 'GPU')}, {card['vram_total'] / 2 ** 30:.1f} GB VRAM"


def doctor_lines(root=None) -> list:
    """`doctor`'s lines on the optional local fixes. Information only: none of them is a failed check."""
    head = "local fixes (optional)"
    rest = "patch and every other command work without it"
    try:
        url = url_for(root)
        if url is None:
            return [f'{head}: unavailable, turned off ([local] comfy_url); {rest}']
        client, why = find(root)
        if client is None:
            return [f"{head}: unavailable, {why}; {rest}"]
        lines = [f"{head}: ComfyUI at {url}, {_gpu(client.stats())}"]
        for name, label in FEATURES.items():
            missing = client.missing(graph(name), PROBE_S)  # doctor is not to be held up
            state = f"unavailable, ComfyUI lacks {', '.join(missing)}" if missing else "ready"
            lines.append(f"  {label}: {state}")
    except ProjectError as e:
        return [f"{head}: unavailable, {e}"]
    return lines
