"""Music from Google's Lyria on the Gemini API (Interactions API): one track per call, at a flat price.

One live call has confirmed the request and the reply's shape: a prompt asking for 60 s gave a 58.5 s WAV, with no
interaction id (`store` is false). The command's own wording, long tracks and a refusal are untried, so the reply is
read loosely: a shape not seen yet still hands back its bytes to be saved."""
import base64
import http.client
import json
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from story_shorts.backends.omni_api import API_URL
from story_shorts.project import ProjectError

TIMEOUT_S = 300  # Google's pages ask for a generous client timeout for a full song
# The error codes of a blocked request, which Google does not bill
BLOCKED = ("safety", "recitation", "language", "prohibited_content", "spii", "blocklist", "content_blocked")
MAYBE_BILLED = ("It may have been billed and is not in the spend log: check your Google billing before you run it "
                "again.")


@dataclass
class Reply:
    """What came back for a request the API accepted."""
    raw: bytes  # the whole body
    audio: bytes = b""  # empty when no audio could be read from it
    texts: list = field(default_factory=list)  # what the model wrote beside it: its song plan and any lyrics
    interaction_id: str = ""
    status: str = ""


def _dicts(node):
    """Every object in the reply, in order, without the echo of the request."""
    if isinstance(node, dict):
        if node.get("type") == "user_input":
            return
        yield node
        node = [v for k, v in node.items() if k != "input"]
    if isinstance(node, list):
        for v in node:
            yield from _dicts(v)


def read_reply(raw: bytes) -> Reply:
    """The audio and text of a reply body, wherever they sit in it; whatever cannot be read stays empty."""
    reply = Reply(raw)
    try:
        data = json.loads(raw)
    except ValueError:
        return reply
    if not isinstance(data, dict):
        return reply
    reply.interaction_id, reply.status = str(data.get("id") or ""), str(data.get("status") or "")
    audio = ""
    for block in _dicts(data):
        kind, mime = block.get("type"), str(block.get("mime_type") or "")
        if isinstance(block.get("data"), str) and (kind == "audio" or mime.startswith("audio/")):
            audio = block["data"]  # the last one, as Google's own `output_audio` takes it
        elif kind == "text" and isinstance(block.get("text"), str):
            reply.texts.append(block["text"])
    try:
        reply.audio = base64.b64decode(audio)
    except ValueError:
        pass
    return reply


class Lyria:
    def __init__(self, key: str, model: str):
        self.key = key
        self.model = model

    def compose(self, prompt: str) -> Reply:
        """One paid call, never sent twice. Returns the reply of an accepted request whatever its shape; raises
        ProjectError, saying whether it was billed, when it was refused or failed or its reply was lost. Ctrl-C while
        it waits says the call may be billed, and still stops the run."""
        body = {"model": self.model, "input": prompt,
                "response_format": {"type": "audio", "mime_type": "audio/wav"},
                "store": False}  # ask Google not to keep the interaction for later retrieval
        req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": self.key})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                return read_reply(r.read())
        except urllib.error.HTTPError as e:
            raise ProjectError(self._failure(e)) from None
        except KeyboardInterrupt:
            print(f"stopped while waiting for {self.model}. {MAYBE_BILLED}", file=sys.stderr)
            raise
        except (OSError, http.client.HTTPException) as e:  # URLError and a timeout are OSErrors
            raise ProjectError(f"no reply from {self.model} ({e}). {MAYBE_BILLED}") from None

    def _failure(self, e: urllib.error.HTTPError) -> str:
        """The message for an error status: a blocked prompt, a server failure, or a request that was not taken."""
        try:
            body = e.read().decode(errors="replace")
        except (OSError, http.client.HTTPException):
            body = ""
        code, message = "", body[:1000]
        try:
            error = json.loads(body)["error"]
            code, message = str(error.get("code", "")), str(error.get("message", message))
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
        said = f"HTTP {e.code} {code}".strip() + f": {message}"
        said = said.replace(self.key, "***") if self.key else said
        if code in BLOCKED:
            return (f"{self.model} refused the prompt ({said}). Google does not bill a blocked request. Describe a "
                    "style, not an artist or a song: reword the mood line.")
        if e.code == 408 or e.code >= 500:
            return f"{self.model} failed ({said}). {MAYBE_BILLED}"
        return f"{self.model} did not take the request ({said}). Nothing was billed. Lyria has no free tier."
