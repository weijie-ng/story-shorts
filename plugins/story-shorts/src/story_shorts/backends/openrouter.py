"""Image and video generation on OpenRouter (vendor/name model ids)."""
import http.client
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from story_shorts import media, model_table, video_models
from story_shorts.backends import ROLES_R2V, ROLES_TWO
from story_shorts.project import ProjectError

_MODALITIES: dict[str, list[str]] = {}


def openrouter_modalities(model: str) -> list[str]:
    """What the model outputs, from OpenRouter's public model page: ["image"] or ["image", "text"]."""
    if model not in _MODALITIES:
        import urllib.request

        try:
            with urllib.request.urlopen(f"https://openrouter.ai/api/v1/models/{model}/endpoints", timeout=30) as r:
                out = json.load(r)["data"]["architecture"]["output_modalities"]
            _MODALITIES[model] = ["image", "text"] if "text" in out else ["image"]
        except Exception:
            _MODALITIES[model] = ["image", "text"]
    return _MODALITIES[model]


def _jpeg_data_url(im, max_side: int) -> str:
    """A PIL image as a downscaled JPEG data URL, which keeps a request small."""
    import base64

    im = im.convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def openrouter_image(model, refs, prompt, aspect, size, key):
    """One image from an OpenRouter image model. Returns (image bytes, cost in US$ or None).

    refs are PIL images. Chat models that also draw (e.g. openai/gpt-5.4-image-2) go through
    /chat/completions; image-only models through /images, which has no size tier, so their
    resolution is the model's own.
    """
    import base64
    import urllib.error
    import urllib.request

    parts = [{"type": "image_url", "image_url": {"url": _jpeg_data_url(im, 1536)}} for im in refs]
    chat = "text" in openrouter_modalities(model)
    if chat:
        endpoint = "chat/completions"
        body = {
            "model": model,
            "modalities": ["image", "text"],
            "messages": [{"role": "user", "content": [*parts, {"type": "text", "text": prompt}]}],
            "image_config": {"aspect_ratio": aspect, "image_size": size},
            "usage": {"include": True},
        }
    else:
        endpoint = "images"
        body = {"model": model, "prompt": prompt, "aspect_ratio": aspect, "quality": "high", "n": 1}
        if parts:
            body["input_references"] = parts
    req = urllib.request.Request(
        f"https://openrouter.ai/api/v1/{endpoint}",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:  # OpenRouter explains the refusal in the body
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:400]}") from None
    except (OSError, http.client.HTTPException, ValueError) as e:  # a lost or cut-off reply says nothing of the money
        raise RuntimeError(f"no reply from OpenRouter ({e}). It may have been billed and is not in the spend log: "
                           "check your OpenRouter activity") from None
    if "error" in resp:
        raise RuntimeError(str(resp["error"])[:300])
    cost = (resp.get("usage") or {}).get("cost")
    if not chat:
        for img in resp.get("data") or []:
            if img.get("b64_json"):
                return base64.b64decode(img["b64_json"]), cost
        raise RuntimeError(f"no image: {json.dumps(resp)[:200]}")
    msg = resp["choices"][0]["message"]
    for img in msg.get("images") or []:
        return base64.b64decode(img["image_url"]["url"].split(",", 1)[1]), cost
    raise RuntimeError(f"no image: {(msg.get('content') or '')[:200]}")


class OpenRouterImages:
    def __init__(self, key: str):
        self.key = key

    def generate(self, model: str, refs: list[Path], prompt: str, aspect: str, size: str) -> tuple[bytes, float]:
        images = [media.open_upright(p) for p in refs]
        try:
            data, cost = openrouter_image(model, images, prompt, aspect, size, self.key)
        finally:
            for im in images:
                im.close()
        return data, cost or 0.0


# ---------------------------------------------------------------- video (HappyWan)

BASE = "https://openrouter.ai/api/v1"
POLL_S = 15  # OpenRouter asks for a poll every 10 to 30 s
POLL_MAX_CAP_S = 3400  # under spend.RESERVATION_TTL_S (3600), so a waiting call still holds its reservation
SUBMIT_TIMEOUT_S, DOWNLOAD_TIMEOUT_S, POLL_ERRORS = 120, 600, 4
FRAME_MAX_SIDE, REF_MAX_SIDE = 2048, 1024  # JPEG q90 data URLs; OpenRouter documents no size limit
ACTIVITY = "https://openrouter.ai/activity"
_sleep = time.sleep  # a test seam


def poll_timeout_s(duration: float) -> int:
    """How long to wait for a job: 30 minutes, or 60 s per clip second for a long clip, at most POLL_MAX_CAP_S."""
    return int(min(max(1800, 60 * duration), POLL_MAX_CAP_S))


def _is_openrouter(url: str) -> bool:
    """Whether `url` is https on openrouter.ai or one of its subdomains: the only hosts that get the key."""
    u = urlparse(url)
    return u.scheme == "https" and (u.hostname == "openrouter.ai" or (u.hostname or "").endswith(".openrouter.ai"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # urllib would forward the Authorization header to the new host
        return None


def _data_url(path, max_side: int) -> str:
    with media.open_upright(path) as im:
        return _jpeg_data_url(im, max_side)


def _image_part(path, max_side: int, **extra) -> dict:
    return {"type": "image_url", "image_url": {"url": _data_url(path, max_side)}, **extra}


class OpenRouterVideo:
    """A VideoBackend for HappyWan on OpenRouter: submit, poll, download. `generate` makes a clip from images; `edit`
    edits a video that sits on a public https URL, and `resume` fetches such a job sent earlier.

    `job`, when the caller sets it, is told `sent()` just before the POST and `submitted(job id)` as soon as the reply
    names one (or `resume` finds the job), so a paid job is on disk before anything waits for it. After a call, `may_have_started` is True when a
    job may exist on OpenRouter (anything but a clear 4xx refusal of a request that was sent), and `job_state` is
    "failed", "cancelled", "expired" or "gone" for a job that will never give a video.

    After each call: `last_id` is the job id (None when none was made), `billed` is the US$ a call that gave no
    video is known to have cost (else None), `billed_note` says how that is known when it is only an estimate, and
    `recoverable` says whether `--recover <job id>` can still fetch the video. `cost_note` is set when the cost
    returned is the estimate, because the poll gave no usage.cost. A failed job reports no usage, so a failure
    OpenRouter still charged is not in the spend log: the activity page has it."""

    recoverable = True

    def __init__(self, api_key: str, model: str, prices: dict, aspect: str = "9:16"):
        self.api_key = api_key
        self.model = model
        self.prices = prices
        self.aspect = aspect
        self.caps = video_models.video_model(model)
        self.job = None
        self._reset()
        self.last_shape = ""

    def _reset(self) -> None:
        self.last_id = None
        self.billed = None
        self.billed_note = None
        self.cost_note = ""
        self.recoverable = True
        self.may_have_started = False
        self.job_state = ""
        self._editing = False  # an edit is priced per source second, by the record's edit prices

    # -- public interface -------------------------------------------------------------------

    def generate(self, prompt, images, roles, res, duration, out, audio=True):
        """One clip: frames (first, and last when `roles` says two) or references, never both. The role text is not
        sent: `roles` only says which of the images are frames. Returns the cost (usage.cost), or None."""
        self._reset()
        images = list(images)
        if len(images) > self.caps.max_images:
            raise ProjectError(f"{self.caps.family} takes at most {self.caps.max_images} images, got {len(images)}")
        body = {"model": self.model, "prompt": prompt, "duration": duration, "resolution": res,
                "aspect_ratio": self.aspect, "generate_audio": audio}
        if roles == ROLES_R2V:
            body["input_references"] = [_image_part(p, REF_MAX_SIDE) for p in images]
            self.last_shape = f"input_references, {len(images)} images"
        else:
            two = (roles or "").startswith(ROLES_TWO) and len(images) >= 2
            frames = images[:2] if two else images[:1]
            kinds = ("first_frame", "last_frame")
            body["frame_images"] = [_image_part(p, FRAME_MAX_SIDE, frame_type=kinds[i]) for i, p in enumerate(frames)]
            self.last_shape = "frame_images, first and last frame" if two else "frame_images, first frame"
        return self._run(body, res, duration, out)

    def _run(self, body, res, duration, out):
        job = self._submit(body)
        if job is None:
            return None
        job_id, poll_url = job
        reply = self._wait(job_id, poll_url, res, duration)
        if reply is None:
            return None
        return self._finish(job_id, reply, res, duration, Path(out))

    def recover(self, job_id, out) -> bool:
        """Fetch a finished job and write its video, so a take is never paid for twice."""
        status, data = self._call("GET", f"{BASE}/videos/{job_id}")
        reply = self._parse(status, data)
        if reply is None:
            print(f"OpenRouter answered {status or 'no reply'} for job {job_id}: "
                  f"{self._say(data.decode(errors='replace'))[:300]}")
            return False
        if reply.get("status") != "completed":
            print(f"OpenRouter job {job_id} is {reply.get('status')}, not completed" + self._error_text(reply))
            return False
        return self._download(job_id, reply, Path(out))

    def edit(self, clip, instruction, res, out, refs=(), audio=True, *, seconds=None):
        """The edit task: the video at the public https URL `clip`, changed as `instruction` says, with the images
        `refs` as data URLs. `seconds` is the source's length, which the estimate and the wait need. No duration,
        aspect or size is sent (OpenRouter refuses them: the output follows the source). Returns the cost, or None."""
        self._reset()
        if not str(clip).startswith("https://") or not seconds:
            raise ProjectError(f"{self.caps.family} edits a video from a public https URL of a known length only; a "
                               "driver shot sends one with `story-shorts shot` (`story-shorts edit` runs on Omni)")
        if len(refs) > self.caps.max_images:
            raise ProjectError(f"{self.caps.family} takes at most {self.caps.max_images} images, got {len(refs)}")
        self._editing = True
        body = {"model": self.model, "task": "edit", "prompt": instruction, "resolution": res,
                "generate_audio": audio,
                "input_references": [{"type": "video_url", "video_url": {"url": str(clip)}},
                                     *(_image_part(p, REF_MAX_SIDE) for p in refs)]}
        self.last_shape = f"edit, video_url and {len(refs)} images"
        return self._run(body, res, seconds, out)

    def resume(self, job_id, res, seconds, out):
        """Wait for an edit job sent earlier and save its video, without sending anything new: the cost, or None
        (the reason is printed, and `job_state` says when the job will never give a video)."""
        self._reset()
        self._editing = True
        self.last_id = job_id
        url = f"{BASE}/videos/{job_id}"
        status, data = self._call("GET", url)
        reply = self._parse(status, data)
        if reply is None:
            self.job_state = "gone" if status in (404, 410) else ""
            print(f"OpenRouter answered {status or 'no reply'} for job {job_id}: "
                  f"{self._say(data.decode(errors='replace'))[:300]}")
            return None
        if self.job:  # the job exists: a run that recorded no id for it has one now
            self.job.submitted(job_id)
        if reply.get("status") != "completed":
            reply = self._wait(job_id, url, res, seconds)
            if reply is None:
                return None
        return self._finish(job_id, reply, res, seconds, Path(out))

    # -- internals --------------------------------------------------------------------------

    def _say(self, text) -> str:
        """`text` with the API key taken out, for a message that is printed."""
        return str(text).replace(self.api_key, "***") if self.api_key else str(text)

    def _http(self, method, url, body=None, timeout=SUBMIT_TIMEOUT_S):
        """(status, bytes). The key goes only to openrouter.ai hosts, and a redirect is not followed."""
        if not _is_openrouter(url):
            raise ProjectError(f"the OpenRouter key is sent only to openrouter.ai, not to {urlparse(url).hostname}")
        req = urllib.request.Request(
            url, data=json.dumps(body).encode() if body is not None else None, method=method,
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def _call(self, method, url, body=None, timeout=None):
        """_http, with a network error as (0, message)."""
        try:
            return (self._http(method, url, body) if timeout is None else self._http(method, url, body, timeout))
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            return 0, self._say(e).encode()

    @staticmethod
    def _parse(status, data):
        try:
            reply = json.loads(data)
        except ValueError:
            return None
        return reply if status == 200 and isinstance(reply, dict) else None

    def _error_text(self, reply) -> str:
        err = reply.get("error")
        err = err.get("message") if isinstance(err, dict) else err
        return f": {self._say(err)[:500]}" if err else ""

    def _submit(self, body):
        """POST the job: (job id, poll url), or None with the reason printed. Nothing is retried: a second POST
        can create a second paid job."""
        if self.job:
            self.job.sent()
        self.may_have_started = True
        status, data = self._call("POST", f"{BASE}/videos", body)
        if status not in (200, 202):
            self.may_have_started = not (400 <= status < 500 and status != 408)
            text = data.decode(errors="replace")
            try:
                err = json.loads(text).get("error")
                msg = err.get("message") if isinstance(err, dict) else err
                code = f"{err.get('code', '')} {err.get('type', '')}" if isinstance(err, dict) else ""
            except (ValueError, AttributeError):
                msg, code = text[:500], ""
            msg = self._say(msg or text[:500])
            if self.may_have_started:  # anything but a clear 4xx leaves the job's state unknown
                head = "could not reach OpenRouter" if status == 0 else f"OpenRouter error {status}"
                print(f"{head}: {msg}; the job may have started on OpenRouter; story-shorts did not send it "
                      f"again. Check {ACTIVITY} before you run the shot again")
            else:
                more = (" (too many paid jobs at once; wait and run it again)"
                        if "in_flight_budget_exhausted" in code + text else "")
                print(f"OpenRouter error {status}: {msg}{more}")
            return None
        reply = self._parse(200, data)
        if reply is None or not reply.get("id"):
            print(f"OpenRouter's reply to the job has no id: {self._say(data.decode(errors='replace'))[:500]}")
            return None
        job_id = str(reply["id"])
        self.last_id = job_id
        print(f"job id: {job_id}", flush=True)
        if self.job:
            self.job.submitted(job_id)
        url = reply.get("polling_url")
        return job_id, url if isinstance(url, str) and _is_openrouter(url) else f"{BASE}/videos/{job_id}"

    def _estimate(self, res, duration) -> float:
        return duration * self.prices[model_table.video_price_key(self.caps, res, edit=self._editing)]

    def _unconfirmed(self, job_id, res, duration, why,
                     state="still running when story-shorts stopped waiting") -> None:
        """Stop waiting for a job that may still finish and bill: log the estimate, so the cap sees it. `state` is
        what the spend line says was last known of the job."""
        self.last_id = job_id
        self.billed = self._estimate(res, duration)
        self.billed_note = f"unconfirmed: {state}"
        self.recoverable = True
        print(f"{why} If it finishes it is billed.")

    def _wait(self, job_id, poll_url, res, duration):
        """Poll until the job is over: its last reply when completed, else None (a failed job, or a stop)."""
        limit, waited, errors, shown = poll_timeout_s(duration), 0, 0, None
        while True:
            status, data = self._call("GET", poll_url)
            reply = self._parse(status, data)
            if reply is None and status not in (401, 403, 404):
                errors += 1
                if errors > POLL_ERRORS:
                    self._unconfirmed(job_id, res, duration,
                                      f"OpenRouter job {job_id} could not be polled ({status or 'no reply'}); "
                                      "story-shorts stopped waiting.",
                                      state=f"its poll kept failing ({status or 'no reply'})")
                    return None
            elif reply is None:
                self._unconfirmed(job_id, res, duration,
                                  f"OpenRouter answered {status} when polling job {job_id}: "
                                  f"{self._say(data.decode(errors='replace'))[:300]}.",
                                  state=f"its poll got HTTP {status}")
                return None
            else:
                errors = 0
                state = reply.get("status")
                if state == "completed":
                    return reply
                if state in ("failed", "cancelled", "expired"):
                    self._failed(job_id, reply, state)
                    return None
                now = (state, reply.get("status_detail"), reply.get("progress"))
                if now != shown:
                    shown = now
                    print(f"job {job_id}: {state}" + "".join(f", {x}" for x in now[1:] if x not in (None, "")),
                          flush=True)
            if waited >= limit:
                self._unconfirmed(job_id, res, duration,
                                  f"OpenRouter job {job_id} is still running after {waited // 60} minutes; "
                                  "story-shorts stopped waiting.")
                return None
            _sleep(POLL_S)
            waited += POLL_S

    def _failed(self, job_id, reply, state) -> None:
        self.last_id = job_id
        self.job_state = state
        self.recoverable = False
        cost = (reply.get("usage") or {}).get("cost") if isinstance(reply.get("usage"), dict) else None
        print(f"OpenRouter job {job_id} {state}{self._error_text(reply)}")
        if isinstance(cost, (int, float)) and cost > 0:  # not expected: the poll gives usage for completed jobs
            self.billed = float(cost)
            print(f"this job was billed (US${cost:.3f}) but gave no video")
        else:
            print(f"OpenRouter says a failed job can still be charged: check {ACTIVITY} for job {job_id}")

    def _finish(self, job_id, reply, res, duration, out: Path):
        cost = (reply.get("usage") or {}).get("cost") if isinstance(reply.get("usage"), dict) else None
        if not isinstance(cost, (int, float)):
            cost = self._estimate(res, duration)
            self.cost_note = "cost estimated: the poll gave no usage.cost"
        if not self._download(job_id, reply, out):
            self.billed = float(cost)  # the job completed, so it is billed: the log must say so
            self.recoverable = True
            return None
        return float(cost)

    def _download(self, job_id, reply, out: Path) -> bool:
        urls = reply.get("unsigned_urls")
        url = urls[0] if isinstance(urls, list) and urls and isinstance(urls[0], str) and _is_openrouter(urls[0]) \
            else f"{BASE}/videos/{job_id}/content?index=0"
        status, data = self._call("GET", url, None, DOWNLOAD_TIMEOUT_S)
        if status != 200 or not data:
            print(f"video download of job {job_id} failed: " + (f"HTTP {status}" if status else self._say(data.decode(errors='replace'))))
            return False
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        except OSError as e:
            print(f"could not write {out}: {e}")
            return False
        return True
