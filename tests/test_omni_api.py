import http.client
import json
import urllib.request

import pytest
from PIL import Image

from story_shorts.backends import omni_api, openrouter
from story_shorts.backends.omni_api import OmniAPI

PRICES = {"omni_in_per_token": 0, "omni_out_per_token": 0, "omni_think_per_token": 0}


class _Reply:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"{}"


@pytest.fixture
def bodies(monkeypatch):
    sent = []

    def fake_urlopen(req, timeout=None):
        sent.append(json.loads(req.data))
        return _Reply()

    monkeypatch.setattr(omni_api.urllib.request, "urlopen", fake_urlopen)
    return sent


@pytest.fixture
def uploads(monkeypatch):
    """Replace the Files API upload and delete: records the clips uploaded and the files deleted."""
    log = {"uploaded": [], "deleted": []}

    def fake_upload(self, path):
        log["uploaded"].append(path)
        return "https://example.test/files/abc", "files/abc"

    monkeypatch.setattr(OmniAPI, "_upload_clip", fake_upload)
    monkeypatch.setattr(OmniAPI, "_delete_file", lambda self, name: log["deleted"].append(name))
    return log


def test_generate_body_uses_aspect(bodies, tmp_path):
    img = tmp_path / "a.png"
    Image.new("RGB", (8, 8)).save(img)
    OmniAPI("k", "m", PRICES, aspect="16:9").generate("p", [img], "", "720p", 5, tmp_path / "o.mp4")
    assert bodies[0]["response_format"]["aspect_ratio"] == "16:9"


def test_edit_body_has_no_aspect_and_no_duration(bodies, uploads, tmp_path):
    """The API answers 400 to a duration or an aspect ratio on an edit task: the clip sets both."""
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    OmniAPI("k", "m", PRICES, aspect="16:9").edit(clip, "i", "720p", tmp_path / "o.mp4")
    OmniAPI("k", "m", PRICES).edit(clip, "i", "360p", tmp_path / "o.mp4")
    assert [b["response_format"] for b in bodies] == [{"type": "video", "resolution": "720p"},
                                                      {"type": "video", "resolution": "360p"}]


def test_generate_keeps_aspect_and_duration(bodies, tmp_path):
    img = tmp_path / "a.png"
    Image.new("RGB", (8, 8)).save(img)
    OmniAPI("k", "m", PRICES, aspect="9:16").generate("p", [img], "", "360p", 5, tmp_path / "o.mp4")
    assert bodies[0]["response_format"] == {"type": "video", "aspect_ratio": "9:16", "resolution": "360p",
                                            "duration": "5s"}
    assert "generation_config" not in bodies[0]


def _refs(tmp_path, n, size=(8, 8)):
    paths = []
    for i in range(n):
        p = tmp_path / f"r{i}.png"
        Image.new("RGB", size, (i * 30, 0, 0)).save(p)
        paths.append(p)
    return paths


def test_edit_body_order(bodies, uploads, tmp_path):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    OmniAPI("k", "m", PRICES).edit(clip, "restyle", "360p", tmp_path / "o.mp4", refs=_refs(tmp_path, 2))
    items = bodies[0]["input"]
    assert [i["type"] for i in items] == ["video", "image", "image", "text"]
    assert items[0] == {"type": "video", "uri": "https://example.test/files/abc", "mime_type": "video/mp4"}
    assert items[1]["mime_type"] == "image/jpeg"
    assert items[3]["text"] == "restyle"
    assert bodies[0]["generation_config"] == {"video_config": {"task": "edit"}}
    assert uploads["uploaded"] == [clip]


def test_edit_refs_downscaled(bodies, uploads, tmp_path):
    import base64
    import io

    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    OmniAPI("k", "m", PRICES).edit(clip, "i", "360p", tmp_path / "o.mp4", refs=_refs(tmp_path, 1, (3000, 2000)))
    with Image.open(io.BytesIO(base64.b64decode(bodies[0]["input"][1]["data"]))) as im:
        assert im.format == "JPEG" and max(im.size) <= 1536


def test_edit_sends_the_clip_by_uri_not_inline(bodies, uploads, tmp_path):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    OmniAPI("k", "m", PRICES).edit(clip, "i", "360p", tmp_path / "o.mp4")
    video = bodies[0]["input"][0]
    assert "data" not in video and video["uri"].endswith("/files/abc")


def test_edit_deletes_the_uploaded_file(bodies, uploads, tmp_path):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    OmniAPI("k", "m", PRICES).edit(clip, "i", "360p", tmp_path / "o.mp4")
    assert uploads["deleted"] == ["files/abc"]


def test_edit_deletes_the_file_when_the_request_fails(monkeypatch, uploads, tmp_path):
    def boom(req, timeout=None):
        raise omni_api.urllib.error.URLError("down")

    monkeypatch.setattr(omni_api.urllib.request, "urlopen", boom)
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    api = OmniAPI("k", "m", PRICES)
    assert api.edit(clip, "i", "360p", tmp_path / "o.mp4") is None
    assert uploads["deleted"] == ["files/abc"] and api.billed is None


def test_shape_is_recorded(bodies, uploads, tmp_path):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    img = tmp_path / "a.png"
    Image.new("RGB", (8, 8)).save(img)
    api = OmniAPI("k", "m", PRICES)
    api.edit(clip, "i", "360p", tmp_path / "o.mp4")
    assert api.last_shape == "edit task, uploaded clip"
    edit_shape = api.last_shape
    api.generate("p", [img], "", "360p", 5, tmp_path / "o.mp4")
    assert api.last_shape and api.last_shape != edit_shape
    for shape in (edit_shape, api.last_shape):
        for word in ("trim", "head"):  # shotfile.py parses the notes for these
            assert word not in shape


def test_edit_signature_has_one_shape():
    import inspect

    assert list(inspect.signature(OmniAPI.edit).parameters) == ["self", "clip", "instruction", "res", "out", "refs", "audio"]


# -- the upload ------------------------------------------------------------------------------

class _File:
    def __init__(self, state, name="files/abc", uri="https://example.test/files/abc"):
        self.state, self.name, self.uri = state, name, uri


class _State:
    def __init__(self, name):
        self.name = name


class _Files:
    def __init__(self, states, upload_error=None):
        self.states = list(states)
        self.upload_error = upload_error
        self.polls = 0
        self.deleted = []
        self.config = None

    def upload(self, file, config):
        if self.upload_error:
            raise self.upload_error
        self.config = config
        return _File(_State(self.states.pop(0) if len(self.states) > 1 else self.states[0]))

    def get(self, name):
        self.polls += 1
        return _File(_State(self.states.pop(0) if len(self.states) > 1 else self.states[0]))

    def delete(self, name, config=None):
        self.deleted.append(name)
        self.delete_config = config


class _Client:
    def __init__(self, files):
        self.files = files


@pytest.fixture
def sdk(monkeypatch):
    sleeps = []
    monkeypatch.setattr(omni_api.time, "sleep", sleeps.append)

    def make(states, upload_error=None):
        files = _Files(states, upload_error)
        monkeypatch.setattr(OmniAPI, "_client", lambda self: _Client(files))
        return files

    make.sleeps = sleeps
    return make


def test_upload_waits_for_active(sdk, tmp_path):
    files = sdk(["PROCESSING", "PROCESSING", "ACTIVE"])
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    assert OmniAPI("k", "m", PRICES)._upload_clip(clip) == ("https://example.test/files/abc", "files/abc")
    assert files.config == {"mime_type": "video/mp4"} and files.polls == 2
    assert sdk.sleeps == [2, 2]


def test_upload_failed_state_gives_none(sdk, tmp_path, capsys):
    files = sdk(["PROCESSING", "FAILED"])
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    assert OmniAPI("k", "m", PRICES)._upload_clip(clip) is None
    assert "could not process" in capsys.readouterr().out
    assert files.deleted == ["files/abc"]


def test_upload_timeout_gives_none(sdk, tmp_path, capsys):
    files = sdk(["PROCESSING"])
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    assert OmniAPI("k", "m", PRICES)._upload_clip(clip) is None
    assert "did not finish" in capsys.readouterr().out
    assert 140 <= files.polls <= 160 and files.deleted == ["files/abc"]


def test_upload_error_is_printed_without_the_key(sdk, tmp_path, capsys):
    sdk([], upload_error=RuntimeError("401 for key secret-key-1"))
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    assert OmniAPI("secret-key-1", "m", PRICES)._upload_clip(clip) is None
    out = capsys.readouterr().out
    assert "Files API" in out and "secret-key-1" not in out


def test_edit_returns_none_when_the_upload_fails(sdk, bodies, tmp_path):
    sdk([], upload_error=RuntimeError("network down"))
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    api = OmniAPI("k", "m", PRICES)
    assert api.edit(clip, "i", "360p", tmp_path / "o.mp4") is None
    assert bodies == [] and api.billed is None and api.last_id is None


def test_delete_file_ignores_errors(monkeypatch):
    class _Boom:
        class files:
            @staticmethod
            def delete(name, config=None):
                raise RuntimeError("x")

    monkeypatch.setattr(OmniAPI, "_client", lambda self: _Boom())
    OmniAPI("k", "m", PRICES)._delete_file("files/abc")  # no exception


def test_delete_file_is_bounded_by_a_timeout(monkeypatch):
    """The SDK has no default timeout, and the delete sits between the paid reply and the spend line."""
    files = _Files(["ACTIVE"])
    monkeypatch.setattr(OmniAPI, "_client", lambda self: _Client(files))
    OmniAPI("k", "m", PRICES)._delete_file("files/abc")
    assert files.delete_config == {"http_options": {"timeout": omni_api.DELETE_TIMEOUT_MS}}


def test_edit_rejects_7_refs(bodies, uploads, tmp_path):
    from story_shorts.project import ProjectError

    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    with pytest.raises(ProjectError):
        OmniAPI("k", "m", PRICES).edit(clip, "i", "360p", tmp_path / "o.mp4", refs=_refs(tmp_path, 7))
    assert bodies == [] and uploads["uploaded"] == []


def test_generate_rejects_7_images(bodies, tmp_path):
    from story_shorts.project import ProjectError

    with pytest.raises(ProjectError, match="at most 6"):
        OmniAPI("k", "m", PRICES).generate("p", _refs(tmp_path, 7), "", "360p", 5, tmp_path / "o.mp4")
    assert bodies == []


def _sides(body):
    import base64
    import io

    out = []
    for item in body["input"]:
        if item["type"] == "image":
            with Image.open(io.BytesIO(base64.b64decode(item["data"]))) as im:
                out.append(max(im.size))
    return out


def test_generate_downscales_references_not_frames(bodies, tmp_path):
    from story_shorts.backends import ROLES_R2V, frame_roles

    images = _refs(tmp_path, 3, (3000, 2000))
    OmniAPI("k", "m", PRICES).generate("p", images, frame_roles(2, 1), "360p", 5, tmp_path / "o.mp4")
    assert _sides(bodies[0]) == [3000, 3000, 1536]  # start and end frames whole, the reference fitted to 1536
    OmniAPI("k", "m", PRICES).generate("p", images, frame_roles(1, 2), "360p", 5, tmp_path / "o.mp4")
    assert _sides(bodies[1]) == [3000, 1536, 1536]
    OmniAPI("k", "m", PRICES).generate("p", images, ROLES_R2V, "360p", 5, tmp_path / "o.mp4")
    assert _sides(bodies[2]) == [1536, 1536, 1536]  # ingredients: every image is a reference


class _Transport:
    """One per Client, as in the SDK. Requests that reach the server are logged in `requests`."""

    def __init__(self, requests=None):
        self.closed = False
        self.requests = [] if requests is None else requests


class _ClosingFiles:
    """Holds the transport only, as the SDK's Files holds the API client, not the Client."""

    def __init__(self, transport, states=("ACTIVE",)):
        self.transport, self.states = transport, list(states)

    def _send(self, what, name):
        if self.transport.closed:
            raise RuntimeError("Cannot send a request, as the client has been closed.")
        self.transport.requests.append((what, name))

    def upload(self, file, config):
        self._send("upload", "files/abc")
        return _File(_State(self.states.pop(0)))

    def get(self, name):
        self._send("get", name)
        return _File(_State(self.states.pop(0) if len(self.states) > 1 else self.states[0]))

    def delete(self, name, config=None):
        self._send("delete", name)


class _ClosingClient:
    """Behaves as genai.Client does: when it is garbage collected it closes its transport."""

    def __init__(self, transport, states=("ACTIVE",)):
        self._transport = transport
        self.files = _ClosingFiles(transport, states)

    def __del__(self):
        self._transport.closed = True


@pytest.fixture
def closing_sdk(monkeypatch):
    server = _Transport()  # only its `requests` list is used: what the server received
    states = []
    monkeypatch.setattr(omni_api.time, "sleep", lambda s: None)
    monkeypatch.setattr(OmniAPI, "_client",
                        lambda self: _ClosingClient(_Transport(server.requests), states or ("ACTIVE",)))
    return server, states


def test_the_closing_fake_sees_a_dropped_client():
    """The fake itself: a delete through a client nobody holds fails, one through a held client is sent."""
    t = _Transport()
    files = _ClosingClient(t).files  # the Client is dropped here
    with pytest.raises(RuntimeError, match="closed"):
        files.delete("files/x")
    client = _ClosingClient(_Transport())
    client.files.delete("files/x")
    assert client._transport.requests == [("delete", "files/x")]


def test_delete_file_is_sent_through_a_live_client(closing_sdk):
    transport, _ = closing_sdk
    OmniAPI("k", "m", PRICES)._delete_file("files/abc")
    assert transport.requests == [("delete", "files/abc")]


def test_edit_sends_the_delete_after_the_reply(closing_sdk, bodies, tmp_path):
    transport, _ = closing_sdk
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    OmniAPI("k", "m", PRICES).edit(clip, "i", "360p", tmp_path / "o.mp4")
    assert ("delete", "files/abc") in transport.requests


def test_a_failed_upload_sends_the_delete(closing_sdk, tmp_path):
    transport, states = closing_sdk
    states += ["PROCESSING", "FAILED"]
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    assert OmniAPI("k", "m", PRICES)._upload_clip(clip) is None
    assert ("delete", "files/abc") in transport.requests


def test_the_poll_goes_through_the_client_that_uploaded(closing_sdk, tmp_path):
    transport, states = closing_sdk
    states += ["PROCESSING", "ACTIVE"]
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    assert OmniAPI("k", "m", PRICES)._upload_clip(clip) is not None
    assert ("get", "files/abc") in transport.requests


@pytest.mark.parametrize("call, tokens, hinted", [("edit", 0, True), ("edit", None, True), ("edit", 40, False),
                                                  ("generate", 0, False)])
def test_an_edit_with_no_video_and_no_output_tokens_names_the_region_limit(monkeypatch, uploads, tmp_path, capsys,
                                                                         call, tokens, hinted):
    usage = {"total_input_tokens": 10} | ({} if tokens is None else {"total_output_tokens": tokens})

    class NoVideo(_Reply):
        def read(self):
            return json.dumps({"id": "i1", "usage": usage}).encode()

    monkeypatch.setattr(omni_api.urllib.request, "urlopen", lambda req, timeout=None: NoVideo())
    api = OmniAPI("k", "m", PRICES)
    if call == "edit":
        clip = tmp_path / "c.mp4"
        clip.write_bytes(b"x")
        assert api.edit(clip, "i", "360p", tmp_path / "o.mp4") is None
    else:
        assert api.generate("p", [], "", "360p", 5, tmp_path / "o.mp4") is None
    assert api.billed == 0  # the billing is as before
    assert ("region limit" in capsys.readouterr().out) is hinted


# ---------------------------------------------------------------- a connection that drops

class _Dropped:
    status = 200

    def read(self, *a):
        raise http.client.IncompleteRead(b"half", 1000)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_a_reply_that_drops_says_the_call_may_be_billed(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Dropped())
    api = OmniAPI("k", "m", PRICES)
    assert api.generate("p", [], "", "360p", 5, tmp_path / "o.mp4") is None and api.billed is None
    assert omni_api.MAYBE_BILLED in capsys.readouterr().out
    assert api.recover("int-1", tmp_path / "o.mp4") is False and api.last_file is None


def test_a_download_that_drops_leaves_the_call_billed(monkeypatch, tmp_path):
    class Reply(_Dropped):
        def read(self, *a):
            usage = {"total_output_tokens": 10}
            video = {"type": "video", "uri": "x/files/abc"}
            return json.dumps({"id": "int-1", "usage": usage, "outputs": [video]}).encode()

    replies = [Reply(), _Dropped()]
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: replies.pop(0))
    api = OmniAPI("k", "m", {**PRICES, "omni_out_per_token": 0.01})
    assert api.generate("p", [], "", "360p", 5, tmp_path / "o.mp4") is None
    assert api.billed == pytest.approx(0.1) and api.last_id == "int-1" and api.last_file is None


def test_a_dropped_image_reply_from_openrouter_says_it_may_be_billed(monkeypatch):
    monkeypatch.setattr(openrouter, "openrouter_modalities", lambda model: ["image"])
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Dropped())
    with pytest.raises(RuntimeError, match="may have been billed"):
        openrouter.openrouter_image("a/b", [], "p", "9:16", "2K", "k")
