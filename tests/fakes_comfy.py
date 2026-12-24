"""A local HTTP server that answers like the few ComfyUI calls story-shorts makes (no model, no GPU).

It "paints" the edit graph's picture with a flat colour per seed, and interpolates the FILM graph's video by
cross-fading, cutting off the fraction when it writes a PNG as ComfyUI does."""
import io
import json
import subprocess
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image

from story_shorts import comfy

QWEN = "qwen_image_2.1_turbo_int8_convrot.safetensors"
TEXT = "qwen3vl_8b_int8_convrot.safetensors"
VAE = "qwen_image_2.1_vae_bf16.safetensors"
FILM = "film_net_fp16.safetensors"
SFX = "stable_audio_3_small_sfx.safetensors"
SFX_TEXT = "t5gemma_b_b_ul2.safetensors"
MODELS = {"UNETLoader": [QWEN], "CLIPLoader": [TEXT, SFX_TEXT], "VAELoader": [VAE],
          "FrameInterpolationModelLoader": [FILM], "CheckpointLoaderSimple": [SFX]}
RATE = 44100  # what ComfyUI saves Stable Audio's sound at


def _png(array) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(array).save(buf, "PNG")
    return buf.getvalue()


def knock(seconds, seed):
    """Quiet noise with one loud knock a quarter of the way in: the stand-in's sound, a little longer than asked."""
    out = np.random.default_rng(seed).uniform(-0.002, 0.002, (round((seconds + 0.04) * RATE), 2))
    at = round(seconds / 4 * RATE)
    n = min(len(out) - at, RATE // 20)
    out[at:at + n] += (0.2 * np.sin(2 * np.pi * 900 * np.arange(n) / RATE) * np.exp(-np.arange(n) / (RATE / 100))
                       )[:, None]
    return out


def _flac(samples, tag) -> bytes:
    """The samples as ComfyUI saves a sound: 16 bit FLAC with the whole prompt in its tags."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.flac"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-",
                        "-metadata", f"prompt={tag}", "-sample_fmt", "s16", str(out)],
                       input=np.clip(samples, -1, 1).astype(np.float32).tobytes(), check=True)
        return out.read_bytes()


def use(film, url):
    """Point the film at `url`."""
    toml = film / "story-shorts.toml"
    text = toml.read_text(encoding="utf-8")
    assert '# comfy_url = "http://127.0.0.1:8188"' in text
    toml.write_text(text.replace('# comfy_url = "http://127.0.0.1:8188"', f'comfy_url = "{url}"'), encoding="utf-8")


class FakeComfy:
    """`lacks` names node classes and model files this server does not have; `error` makes every run fail with it;
    `paint(picture, seed)` returns the edited picture; `tint` is added to every interpolated frame; `stall` is how long
    the answer to what a node is takes, after the server has answered what it runs on; `sound(seconds, seed)` returns
    the sound made, (n, 2) floats at RATE."""

    def __init__(self, *, lacks=(), error=None, paint=None, tint=0, combo_form=False, subfolder="", stall=0,
                 sound=knock):
        self.lacks, self.error, self.tint, self.combo_form = set(lacks), error, tint, combo_form
        self.sound = sound
        self.paint = paint or (lambda picture, seed: np.full_like(picture, (40 * seed % 256, 200, 80)))
        self.stall = stall
        self.subfolder = subfolder  # the folder models are listed under, as a user may keep them
        self.files, self.graphs, self.requests, self.history = {}, [], [], {}

    def __enter__(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, body, code=200):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                fake.requests.append(("GET", self.path))
                url = urllib.parse.urlparse(self.path)
                if url.path == "/system_stats":
                    self._send({"devices": [{"name": "Test GPU", "type": "cuda", "vram_total": 16 * 2 ** 30}]})
                elif url.path.startswith("/object_info/"):
                    time.sleep(fake.stall)
                    self._send(fake.node_info(urllib.parse.unquote(url.path.rsplit("/", 1)[1])))
                elif url.path.startswith("/history/"):
                    pid = url.path.rsplit("/", 1)[1]
                    self._send({pid: fake.history[pid]} if pid in fake.history else {})
                elif url.path == "/view":
                    self._send(fake.files[urllib.parse.parse_qs(url.query)["filename"][0]])
                else:
                    self._send({}, 404)

            def do_POST(self):
                fake.requests.append(("POST", self.path))
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/upload/image":
                    self._send(fake.store(body, self.headers["Content-Type"]))
                elif self.path == "/prompt":
                    self._send(fake.queue(json.loads(body)["prompt"]))
                else:
                    self._send({}, 404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def node_info(self, cls):
        known = {n["class_type"] for name in comfy.FEATURES for n in comfy.graph(name).values()} | {"LoadImage"}
        if cls not in known or cls in self.lacks:
            return {}
        required = {}
        if cls in comfy.MODEL_INPUTS:
            names = [self.subfolder + m for m in MODELS[cls] if m not in self.lacks]
            key = comfy.MODEL_INPUTS[cls][0]
            required[key] = ["COMBO", {"options": names}] if self.combo_form else [names, {}]
        return {cls: {"input": {"required": required}}}

    def store(self, body, content_type):
        edge = b"--" + content_type.split("boundary=")[1].encode()
        fields, upload = {}, None
        for part in body.split(edge)[1:-1]:
            head, _, data = part[2:-2].partition(b"\r\n\r\n")
            name = head.split(b'name="')[1].split(b'"')[0].decode()
            if name == "image":
                upload = (head.split(b'filename="')[1].split(b'"')[0].decode(), data)
            else:
                fields[name] = data.decode()
        self.files[f"{fields['subfolder']}/{upload[0]}"] = upload[1]
        return {"name": upload[0], "subfolder": fields["subfolder"], "type": fields["type"]}

    def queue(self, graph):
        pid = f"p{len(self.graphs) + 1}"
        self.graphs.append(graph)
        if self.error:
            self.history[pid] = {"status": {"status_str": "error", "completed": False, "messages": [
                ["execution_error", {"exception_message": self.error}]]}, "outputs": {}}
            return {"prompt_id": pid}
        classes = {n["class_type"]: k for k, n in graph.items()}
        if "PreviewAudio" in classes:
            node = graph[classes["KSampler"]]["inputs"]
            seconds = graph[classes["EmptyLatentAudio"]]["inputs"]["seconds"]
            self.files[f"{pid}.flac"] = _flac(self.sound(seconds, node["seed"]), json.dumps(graph))
            self.history[pid] = {"status": {"status_str": "success", "completed": True}, "outputs": {
                classes["PreviewAudio"]: {"audio": [{"filename": f"{pid}.flac", "subfolder": "", "type": "temp"}]}}}
            return {"prompt_id": pid}
        if "FrameInterpolate" in classes:
            frames = self.interpolate(graph, classes)
        else:
            picture = np.asarray(Image.open(io.BytesIO(self.files[graph["5"]["inputs"]["image"]])).convert("RGB"))
            frames = [np.asarray(self.paint(picture, graph["9"]["inputs"]["noise_seed"]), np.uint8)]
        items = []
        for i, frame in enumerate(frames):
            name = f"{pid}_{i:05d}.png"
            self.files[name] = _png(frame)
            items.append({"filename": name, "subfolder": "", "type": "temp"})
        self.history[pid] = {"status": {"status_str": "success", "completed": True},
                             "outputs": {classes["PreviewImage"]: {"images": items}}}
        return {"prompt_id": pid}

    def interpolate(self, graph, classes):
        video = self.files[graph[classes["LoadVideo"]]["inputs"]["file"]]
        mult = graph[classes["FrameInterpolate"]]["inputs"]["multiplier"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "in.mp4"
            path.write_bytes(video)
            probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                    "stream=width,height", "-of", "csv=p=0", str(path)], capture_output=True,
                                   text=True, check=True)
            w, h = (int(x) for x in probe.stdout.strip().strip(",").split(",")[:2])
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                 capture_output=True, check=True).stdout
        src = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(np.float32)
        out = []
        for i in range((len(src) - 1) * mult + 1):
            a, t = i // mult, (i % mult) / mult
            mid = src[a] if not t else src[a] * (1 - t) + src[a + 1] * t + self.tint
            out.append(np.clip(mid, 0, 255).astype(np.uint8))  # cut off, as ComfyUI's image writers do
        return out
