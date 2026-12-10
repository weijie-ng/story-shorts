"""Optional video backend: Google Flow through gflow on the Docker MCP Toolkit.

UNOFFICIAL and untested in CI. gflow (github.com/ffroliva/gflow-cli) drives a Chrome session signed in to your
Google account and spends that account's Flow credits, not US$. This module only shells out to
`docker mcp tools call gflow_generate_video`; no test here ever runs Docker.

Before using it:
- set `[gflow] output_dir` in story-shorts.toml to the folder the gflow container sees as /output;
- accept Flow's upload-rights prompt yourself, in the browser; this tool never does;
- keep the Flow Agent switch off in Flow.

One Flow call is made per take (with count > 1 Flow makes every take but gflow downloads only the first), and
calls are spaced `[gflow] gap_s` seconds apart: back-to-back submits trip Google's "unusual activity" check
(HTTP 403, a WAF refusal), after which you must wait several hours.
"""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from story_shorts import folders
from story_shorts.backends import ROLES_R2V
from story_shorts.project import ProjectError

UPLOAD_LIMIT = 19 * 2**20  # Flow's image upload limit is 20 MB; stay a little under
DEFAULT_MODEL = "omni_1_2_flash"  # gflow's name for the model, not the Gemini API's
PROJECT_FILE = Path(folders.GENERATIONS) / "flow-project.txt"  # the Flow project id, once there is one
STAMP = Path(".story-shorts") / "gflow-last-call"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class GflowBackend:
    """A VideoBackend on Google Flow. generate() returns 0.0 (credits, not US$) on success, None on failure."""

    def __init__(self, cfg, root: Path):
        out = (cfg.gflow.get("output_dir") or "").strip()
        if not out:
            raise ProjectError("backend gflow needs [gflow] output_dir in story-shorts.toml")
        self.cfg = cfg
        self.root = Path(root)
        self.host_out = Path(out).expanduser().resolve()
        self.gap_s = float(cfg.gflow.get("gap_s", 90))
        self.model = cfg.gflow.get("model", DEFAULT_MODEL)
        self.billed = None
        self.last_id = None
        self._no_reuse = False  # set when a call on reused frame ids failed: later takes upload the files

    # -- public interface -------------------------------------------------------------------

    def generate(self, prompt, images, roles, res, duration, out, audio=True):
        self.billed = None
        self.last_id = None
        out = Path(out)
        sid = out.name.split("_")[0]
        mode = "r2v" if roles == ROLES_R2V else "i2v"
        staged = self.stage(sid, images)

        call = ["docker", "mcp", "tools", "call", "gflow_generate_video",
                f"prompt={prompt}", f"mode={mode}", f"aspect={self.cfg.aspect}", f"model={self.model}",
                f"duration={duration}", f"resolution={res}", "count=1"]
        project = self._project_id()
        call.append(f"project={project}" if project else f"project_name={self.cfg.title}")
        if mode == "r2v":
            call += [f"reference_images={p}" for p in staged]
        else:
            call.append(f"initial_frame={staged[0]}")
            if len(staged) > 1:
                call.append(f"end_frame={staged[1]}")

        with_paths = call
        call = with_paths if self._no_reuse else self.reuse_uploads(call, project)
        self.pace()
        try:
            run = self._run(call)
        except OSError as e:
            raise ProjectError(f"backend gflow needs docker on PATH (docker mcp tools call failed: {e})") from e
        text = (run.stdout or "") + (run.stderr or "")
        log = self.host_out / self.cfg.slug / sid / "last-call.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(text, encoding="utf-8")

        if "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in text:
            raise ProjectError("Flow refused the call (WAF). Wait several hours before the next call on this profile.")
        found = re.findall(r"/output/[^\s\"']+\.mp4", text)
        if not found:
            err = re.search(r'"error"\s*:\s*\{.*?\n  \}', text, re.S)  # gflow's error envelope, in full
            print(err.group(0) if err else text[-3000:])
            print(f"no video (exit {run.returncode}); full reply in {log}")
            if call is not with_paths:
                print("this call used reused frames; the next call uploads the files itself")
                self._no_reuse = True
            return None
        out.parent.mkdir(parents=True, exist_ok=True)
        src = self.host_out / found[0].removeprefix("/output/")
        try:
            shutil.copy2(src, out)
        except OSError as e:
            print(f"gflow reported {found[0]} but it could not be copied from {src}: {e}")
            return None
        return 0.0

    def edit(self, clip, instruction, res, out, refs=(), audio=True):
        raise ProjectError("video edits need the api backend")

    # -- internals --------------------------------------------------------------------------

    def env(self):
        env = dict(os.environ, MCP_GATEWAY_DOCKER_BIND_ALLOW_WRITABLE_PATHS=self.host_out.as_posix())
        if os.name == "nt":  # Git Bash would rewrite /output/... paths into Windows paths
            env["MSYS_NO_PATHCONV"] = "1"
        return env

    def _run(self, cmd):
        return subprocess.run(cmd, env=self.env(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def _project_id(self):
        f = self.root / PROJECT_FILE
        return f.read_text(encoding="utf-8").strip() if f.exists() else ""

    def pace(self):
        """Keep Flow calls at least gap_s apart, across runs."""
        stamp = self.root / STAMP
        if stamp.exists():
            wait = self.gap_s - (time.time() - stamp.stat().st_mtime)
            if wait > 0:
                print(f"pacing: waiting {wait:.0f}s before the next Flow call")
                time.sleep(wait)
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.touch()

    def stage(self, sid, paths):
        """Copy images into <output_dir>/<slug>/<sid>/; return their paths inside the container."""
        folder = self.host_out / self.cfg.slug / sid
        folder.mkdir(parents=True, exist_ok=True)
        inside = []
        for p in paths:
            src = Path(p)
            if not src.is_absolute():
                src = self.root / src
            name = "-".join(src.with_suffix("").parts[-2:]) + src.suffix
            if src.stat().st_size > UPLOAD_LIMIT:  # Flow refuses image uploads over 20 MB
                from PIL import Image

                name = Path(name).with_suffix(".jpg").name
                with Image.open(src) as im:
                    im.convert("RGB").save(folder / name, "JPEG", quality=92)
            else:
                shutil.copy2(src, folder / name)
            inside.append(f"/output/{self.cfg.slug}/{sid}/{name}")
        return inside

    def reuse_uploads(self, call, project):
        """Swap start/end frame paths for Flow media ids, so each image is uploaded to Flow only once.

        data/gflow_frames.py runs in the gflow container. Returns the call unchanged if that step fails."""
        frames = [a.partition("=")[2] for a in call if a.startswith(("initial_frame=", "end_frame="))]
        if not frames or not project:
            return call
        cmd = ["docker", "run", "--rm", "-v", "gflow-auth:/data", "-v", f"{self.host_out.as_posix()}:/output",
               "-v", f"{DATA_DIR.as_posix()}:/scripts:ro", "gflow-mcp:local",
               "python3", "/scripts/gflow_frames.py", project, self.cfg.title, *frames]
        try:
            run = self._run(cmd)
        except OSError as e:
            print(f"upload-once step could not start ({e}); the call uploads the frames itself")
            return call
        found = re.search(r"^FRAMES_JSON (.+)$", run.stdout or "", re.M)
        if not found:
            tail = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<account>", ((run.stdout or "") + (run.stderr or ""))[-800:])
            print(f"upload-once step failed (exit {run.returncode}); the call uploads the frames itself:\n{tail}")
            return call
        ids = json.loads(found.group(1))
        out = []
        for arg in call:
            key, _, value = arg.partition("=")
            entry = ids.get(value) or {}
            if key in ("initial_frame", "end_frame") and entry.get("media_id"):
                out.append(f"{key}={entry['media_id']}")
                print(f"{key}: {'reusing' if entry['reused'] else 'uploaded once'} {Path(value).name} ({entry['media_id']})")
            else:
                out.append(arg)
        return out
