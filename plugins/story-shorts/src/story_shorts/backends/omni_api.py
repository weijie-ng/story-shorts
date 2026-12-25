"""Omni video on the Gemini API (Interactions API)."""
import base64
import http.client
import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from story_shorts import media
from story_shorts.backends import MAX_IMAGES, ROLES_R2V, ROLES_TWO
from story_shorts.project import ProjectError

API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
FILES_URL = "https://generativelanguage.googleapis.com/v1beta/files"
GENERATE_TIMEOUT_S = 1800
DOWNLOAD_TIMEOUT_S = 600
DELETE_TIMEOUT_MS = 20_000  # the SDK sets no timeout of its own, and the delete runs before the caller writes the spend line
DELETE_TIMEOUT_S = 20  # for a stored request: a tidy-up, never worth a wait
EDIT_REF_MAX_SIDE = 1536
UPLOAD_POLL_S = 2  # the Files API processes a video before it can be used: ask again this often ...
UPLOAD_POLL_MAX = 150  # ... and give up after this many asks (about 5 minutes)
MAYBE_BILLED = ("It may have been billed and is not in the spend log: check your Google billing before you run it "
                "again.")
SHAPE_EDIT = "edit task, uploaded clip"
SHAPE_GENERATE = "generate, frames or references"
# Google's Omni skill: an edit refused by region answers quickly with no video and no output tokens. Not tried by us.
NO_EDIT_HINT = ("an edit that gives no video and no output tokens may be Google's region limit: it does not edit an uploaded "
                "video in the EEA, Switzerland or the UK (some US states too, its Omni skill says), so a `blender` restyle "
                "and `edit` do not work there (camera/references/google-flow-omni.md)")


def _image_item(path, max_side=None):
    """An input image as an RGB JPEG (q92), downscaled to fit `max_side` when given."""
    buf = io.BytesIO()
    with media.open_upright(path) as im:
        im = im.convert("RGB")
        if max_side:
            im.thumbnail((max_side, max_side))
        im.save(buf, "JPEG", quality=92)
    return {"type": "image", "data": base64.b64encode(buf.getvalue()).decode(), "mime_type": "image/jpeg"}


def _body(e: urllib.error.HTTPError) -> str:
    """What an error reply says, when it arrives."""
    try:
        return e.read().decode(errors="replace")[:3000]
    except (OSError, http.client.HTTPException):
        return "(no message)"


class OmniAPI:
    """A VideoBackend on the Gemini API.

    After each generate/edit, `last_id` is the interaction id (or None) and `billed` is the US$ the call cost when it
    FAILED after the API reported usage (a reply without a usable video), else None. The caller records that spend.
    `on_id`, when set, is called with the id as soon as it is known, before the video is downloaded."""

    def __init__(self, api_key: str, model: str, prices: dict, aspect: str = "9:16"):
        self.api_key = api_key
        self.model = model
        self.prices = prices
        self.aspect = aspect
        self.last_id = None
        self.billed = None
        self.on_id = None
        self.last_file = None  # where the last call or recovery wrote its video
        self.last_shape = ""  # the request shape of the last call, for the take's notes and the spend log

    # -- public interface -------------------------------------------------------------------

    def generate(self, prompt, images, roles, res, duration, out, audio=True):  # the request cannot set sound
        images = list(images)
        if len(images) > MAX_IMAGES:
            raise ProjectError(f"Omni takes at most {MAX_IMAGES} images, got {len(images)}")
        # the frames go whole; the references after them (every image, for ingredients) fit EDIT_REF_MAX_SIDE
        frames = 0 if roles == ROLES_R2V else 2 if (roles or "").startswith(ROLES_TWO) else 1
        items = [_image_item(p, max_side=None if i < frames else EDIT_REF_MAX_SIDE) for i, p in enumerate(images)]
        items.append({"type": "text", "text": (roles + "\n\n" if roles else "") + prompt})
        self.last_shape = SHAPE_GENERATE
        return self._request(items, {"type": "video", "aspect_ratio": self.aspect, "resolution": res,
                                     "duration": f"{duration}s"}, Path(out))

    def edit(self, clip, instruction, res, out, refs=(), audio=True):
        """Restyle `clip` per `instruction`, with up to MAX_IMAGES reference images, written to `out`.

        One request shape serves every edit (`shot` on a clay, and `edit`): the clip is uploaded with the Files
        API and sent by uri, `video_config.task` is "edit", and `response_format` holds only the type and the
        resolution. An edit should take its shape and length from the clip, so there is no `duration` and no
        `aspect_ratio`. The output shape cannot be set on an edit, and it has come back 640x360 from a 9:16 clip
        (#40); if the API adds a way, send it here.

        Why: the API answers 400 to `duration` or `aspect_ratio` on an edit task; in one test an inline clip with
        the edit task came back 16:9 from a 9:16 clay while the uploaded clip came back 9:16 (an uploaded clip has
        since come back 640x360 too, #40); and a request with no task is accepted but is not an edit (Omni takes
        the clip as a loose guide and redraws the shot).

        Returns the cost, or None (the reason is printed). A failed upload costs nothing and leaves `billed` None."""
        refs = list(refs)
        if len(refs) > MAX_IMAGES:
            raise ProjectError(f"an Omni edit takes at most {MAX_IMAGES} reference images, got {len(refs)}")
        self.last_id = self.last_file = None
        self.billed = None
        self.last_shape = SHAPE_EDIT
        uploaded = self._upload_clip(Path(clip))
        if uploaded is None:
            return None
        uri, name = uploaded
        try:
            items = [{"type": "video", "uri": uri, "mime_type": "video/mp4"}]
            items += [_image_item(p, max_side=EDIT_REF_MAX_SIDE) for p in refs]
            items.append({"type": "text", "text": instruction})
            return self._request(items, {"type": "video", "resolution": res}, Path(out),
                                 {"generation_config": {"video_config": {"task": "edit"}}})
        finally:
            self._delete_file(name)

    def recover(self, interaction_id, out) -> bool:
        """Fetch a finished interaction and write its video, so a take is never paid for twice."""
        self.last_file = None
        req = urllib.request.Request(f"{API_URL}/{interaction_id}", method="GET", headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_S) as r:
                reply = json.loads(r.read())
        except urllib.error.HTTPError as e:
            print(f"Gemini API error {e.code}: {_body(e)}")
            return False
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            print(f"could not reach the Gemini API: {e}")
            return False
        except ValueError as e:
            print(f"the Gemini API reply is not valid JSON: {e}")
            return False
        if not isinstance(reply, dict):
            print("the Gemini API reply is not a JSON object")
            return False
        return self._write_video(reply, Path(out))

    def find_request(self, interaction_id) -> str:
        """Whether Google holds the stored request for this key: "found", "gone" (deleted, expired, or another key's) or
        why it could not be asked. Only the status is read: the body holds the whole video. Never raises for a failure."""
        status = self._request_status("GET", interaction_id)
        return "found" if status == 200 else "gone" if status == 404 else f"HTTP {status}" if isinstance(status, int) \
            else status

    def delete_request(self, interaction_id) -> str:
        """Delete the stored request, pictures and clips included: "deleted" or why it failed. Never raises for a failure.
        Google answers 200 for a request it no longer has too, so "deleted" shows one was there only for a request that
        is known to be (`find_request`, or a call just made with this key)."""
        status = self._request_status("DELETE", interaction_id)
        return "deleted" if status == 200 else f"HTTP {status}" if isinstance(status, int) else status

    def _request_status(self, method, interaction_id):
        """The HTTP status of `method` on a stored request, or what went wrong before there was one. The body is not
        read."""
        req = urllib.request.Request(f"{API_URL}/{urllib.parse.quote(interaction_id, safe='')}", method=method,
                                     headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=DELETE_TIMEOUT_S) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except Exception as e:  # a dropped connection, a reply that is not HTTP: the caller only needs to know why
            return self._say(e)[:200]

    def cost(self, usage: dict) -> float:
        p = self.prices
        return (usage.get("total_input_tokens", 0) * p["omni_in_per_token"]
                + usage.get("total_output_tokens", 0) * p["omni_out_per_token"]
                + usage.get("total_thought_tokens", 0) * p["omni_think_per_token"])

    # -- internals --------------------------------------------------------------------------

    def _client(self):
        from google import genai

        return genai.Client(api_key=self.api_key)

    def _say(self, text) -> str:
        """`text` with the API key taken out, for a message that is printed."""
        return str(text).replace(self.api_key, "***") if self.api_key else str(text)

    def _upload_clip(self, path):
        """Upload a clip with the Files API and wait until it is ACTIVE: (uri, file name), or None with the
        reason printed (nothing was paid)."""
        name = None
        try:
            client = self._client()
            f = client.files.upload(file=str(path), config={"mime_type": "video/mp4"})
            name = f.name
            for _ in range(UPLOAD_POLL_MAX):
                state = getattr(getattr(f, "state", None), "name", str(getattr(f, "state", "")))
                if state == "ACTIVE":
                    return f.uri, name
                if state == "FAILED":
                    print(f"the Files API could not process {Path(path).name}")
                    break
                time.sleep(UPLOAD_POLL_S)
                f = client.files.get(name=name)
            else:
                print(f"the Files API did not finish processing {Path(path).name} in "
                      f"{UPLOAD_POLL_S * UPLOAD_POLL_MAX // 60} minutes")
        except Exception as e:  # the SDK raises its own types; none of them may end in a traceback
            print(f"could not upload {Path(path).name} to the Files API: {self._say(e)[:500]}")
        if name:
            self._delete_file(name)
        return None

    def _delete_file(self, name) -> None:
        """Delete an uploaded file, best effort: it expires by itself, so any error is ignored. The delete is
        bounded by DELETE_TIMEOUT_MS: it runs between the paid reply and the caller's spend line."""
        try:
            client = self._client()  # held for the call: a dropped Client closes the transport it shares with `.files`
            client.files.delete(name=name, config={"http_options": {"timeout": DELETE_TIMEOUT_MS}})
        except Exception:
            pass

    def _headers(self):
        return {"Content-Type": "application/json", "x-goog-api-key": self.api_key}

    def _request(self, items, response_format, out, extra=None):
        self.last_id = self.last_file = None
        self.billed = None
        body = {"model": self.model, "input": items, "response_format": response_format, **(extra or {})}
        req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST", headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=GENERATE_TIMEOUT_S) as r:
                reply = json.loads(r.read())
        except urllib.error.HTTPError as e:
            print(f"Gemini API error {e.code}: {_body(e)}")
            return None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:  # a lost reply has no usage or id
            print(f"no reply from the Gemini API ({e}). {MAYBE_BILLED}")
            return None
        except ValueError as e:  # json.JSONDecodeError and bad UTF-8
            print(f"the Gemini API reply is not valid JSON: {e}. {MAYBE_BILLED}")
            return None
        if not isinstance(reply, dict):
            print(f"the Gemini API reply is not a JSON object. {MAYBE_BILLED}")
            return None
        self.last_id = reply.get("id")
        if self.last_id:
            print(f"interaction id: {self.last_id}", flush=True)
            if self.on_id:
                self.on_id(self.last_id)
        usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        if not self._write_video(reply, out):
            if usage:
                self.billed = self.cost(usage)
                print(f"this call was billed (US${self.billed:.3f}) but gave no video; "
                      + (f"its interaction id is {self.last_id}" if self.last_id
                         else "the reply had no interaction id, so it cannot be recovered"))
            if self.last_shape == SHAPE_EDIT and not usage.get("total_output_tokens"):
                print(NO_EDIT_HINT)
            return None
        return self.cost(usage)

    def _write_video(self, reply, out: Path) -> bool:
        # the video comes back in the "model_output" step (older replies: in "outputs")
        try:
            blocks = [c for s in reply.get("steps") or [] if s.get("type") == "model_output" for c in s.get("content") or []]
            video = next((o for o in blocks + (reply.get("outputs") or []) if o.get("type") == "video"), None)
        except (AttributeError, TypeError):
            video = None
        if not video:
            print("no video in the reply:", json.dumps({k: v for k, v in reply.items() if k != "input"})[:3000])
            return False
        try:
            if video.get("data"):
                data = base64.b64decode(video["data"])
            else:  # delivered as a file: .../files/<id>
                fid = video["uri"].rstrip("/").split("/")[-1]
                req = urllib.request.Request(f"{FILES_URL}/{fid}:download?alt=media",
                                             headers={"x-goog-api-key": self.api_key})
                with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_S) as r:
                    data = r.read()
        except urllib.error.HTTPError as e:
            print(f"video download failed: HTTP {e.code}")
            return False
        except (urllib.error.URLError, OSError, http.client.HTTPException, KeyError, ValueError, TypeError,
                AttributeError) as e:
            print(f"video could not be read from the reply: {e!r}")
            return False
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        except OSError as e:
            print(f"could not write {out}: {e}")
            return False
        self.last_file = out
        return True
