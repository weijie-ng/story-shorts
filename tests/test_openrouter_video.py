import http.client
import json
from pathlib import Path

import pytest
from PIL import Image

from story_shorts.backends import ROLES_ONE, ROLES_R2V, ROLES_TWO, frame_roles
from story_shorts.backends import openrouter as orv
from story_shorts.backends.openrouter import OpenRouterVideo
from story_shorts.project import DEFAULT_PRICES, ProjectError

KEY = "sk-or-secret-key"
JOB = "job-abc"
POLL = f"{orv.BASE}/videos/{JOB}"
CONTENT = f"{orv.BASE}/videos/{JOB}/content?index=0"


def _json(d, status=200):
    return status, json.dumps(d).encode()


def accepted(**extra):
    return _json({"id": JOB, "polling_url": POLL, "status": "pending", **extra}, 202)


def done(cost=0.5, **extra):
    return _json({"id": JOB, "status": "completed", "usage": {"cost": cost}, **extra})


class Http:
    """A scripted `_http`: each call takes the next reply; calls are recorded as (method, url, body)."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, method, url, body=None, timeout=None):
        self.calls.append((method, url, body))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def sleeps(monkeypatch):
    seen = []
    monkeypatch.setattr(orv, "_sleep", seen.append)
    return seen


@pytest.fixture
def png(tmp_path):
    def make(name="a.png", size=(90, 160)):
        p = tmp_path / name
        Image.new("RGB", size, (200, 100, 50)).save(p)
        return p
    return make


def backend(http, model="alibaba/happywan", aspect="9:16"):
    b = OpenRouterVideo(KEY, model, dict(DEFAULT_PRICES), aspect)
    b._http = http
    return b


def body_of(http):
    return http.calls[0][2]


def test_generate_audio_follows_the_call(tmp_path, png, sleeps):
    http = Http(accepted(), done(), (200, b"VIDEO"))
    backend(http).generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4", audio=False)
    assert body_of(http)["generate_audio"] is False


def test_submit_body_for_a_first_frame(tmp_path, png, sleeps):
    http = Http(accepted(), done(), (200, b"VIDEO"))
    b = backend(http)
    assert b.generate("the prompt", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") == 0.5
    method, url, body = http.calls[0]
    assert (method, url) == ("POST", f"{orv.BASE}/videos")
    assert body["model"] == "alibaba/happywan" and body["duration"] == 6 and body["resolution"] == "480p"
    assert body["aspect_ratio"] == "9:16" and body["generate_audio"] is True
    (frame,) = body["frame_images"]
    assert frame["frame_type"] == "first_frame" and frame["image_url"]["url"].startswith("data:image/jpeg;base64,")
    for absent in ("input_references", "size", "seed", "task", "callback_url", "provider"):
        assert absent not in body
    assert b.last_shape == "frame_images, first frame"


def test_two_frames_then_references_never_together(tmp_path, png, sleeps):
    http = Http(accepted(), done(), (200, b"V"))
    b = backend(http)
    b.generate("p", [png("a.png"), png("b.png")], ROLES_TWO, "480p", 6, tmp_path / "o.mp4")
    body = body_of(http)
    assert [f["frame_type"] for f in body["frame_images"]] == ["first_frame", "last_frame"]
    assert "input_references" not in body and b.last_shape == "frame_images, first and last frame"

    http = Http(accepted(), done(), (200, b"V"))
    b = backend(http)
    refs = [png(f"r{i}.png") for i in range(50)]
    b.generate("p", refs, ROLES_R2V, "480p", 6, tmp_path / "o2.mp4")
    body = body_of(http)
    assert len(body["input_references"]) == 50 and "frame_images" not in body
    assert all(r["type"] == "image_url" for r in body["input_references"])
    assert b.last_shape == "input_references, 50 images"

    with pytest.raises(ProjectError, match="at most 50"):
        backend(Http()).generate("p", refs + [png("x.png")], ROLES_R2V, "480p", 6, tmp_path / "o3.mp4")


def test_roles_text_is_not_sent(tmp_path, png, sleeps):
    http = Http(accepted(), done(), (200, b"V"))
    backend(http).generate("SHOT PROMPT", [png()], frame_roles(1, 0), "480p", 6, tmp_path / "o.mp4")
    assert body_of(http)["prompt"] == "SHOT PROMPT"


def test_the_films_aspect_is_sent(tmp_path, png, sleeps):
    http = Http(accepted(), done(), (200, b"V"))
    backend(http, aspect="16:9").generate("p", [png()], ROLES_ONE, "720p", 6, tmp_path / "o.mp4")
    assert body_of(http)["aspect_ratio"] == "16:9" and body_of(http)["resolution"] == "720p"


def test_polls_until_completed_then_downloads(tmp_path, png, sleeps, capsys):
    http = Http(accepted(), _json({"id": JOB, "status": "pending"}),
                _json({"id": JOB, "status": "in_progress", "progress": 40}), done(0.5), (200, b"MP4DATA"))
    b = backend(http)
    out = tmp_path / "o.mp4"
    assert b.generate("p", [png()], ROLES_ONE, "480p", 6, out) == 0.5
    assert out.read_bytes() == b"MP4DATA" and sleeps == [15, 15]
    assert [c[0:2] for c in http.calls[1:]] == [("GET", POLL)] * 3 + [("GET", CONTENT)]
    assert b.last_id == JOB and b.billed is None
    assert f"job id: {JOB}" in capsys.readouterr().out


def test_cost_null_falls_back_to_the_estimate(tmp_path, png, sleeps):
    http = Http(accepted(), _json({"id": JOB, "status": "completed", "usage": {"cost": None}}), (200, b"V"))
    b = backend(http, "alibaba/happywan-prime")
    assert b.generate("p", [png()], ROLES_ONE, "720p", 10, tmp_path / "o.mp4") == pytest.approx(1.4)
    assert "estimated" in b.cost_note


def test_a_signed_url_on_openrouter_is_used_for_the_download(tmp_path, png, sleeps):
    url = "https://openrouter.ai/api/v1/videos/job-abc/content?index=0&x=1"
    http = Http(accepted(), done(unsigned_urls=[url]), (200, b"V"))
    backend(http).generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4")
    assert http.calls[-1][1] == url


def test_failed_job_is_unbilled(tmp_path, png, sleeps, capsys):
    http = Http(accepted(), _json({"id": JOB, "status": "failed", "error": "blocked by moderation"}))
    b = backend(http)
    assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
    out = capsys.readouterr().out
    assert "blocked by moderation" in out
    assert b.billed is None and b.last_id == JOB and b.recoverable is False
    assert not (tmp_path / "o.mp4").exists()


def test_failed_job_prints_the_activity_pointer_and_logs_nothing(tmp_path, png, sleeps, capsys):
    for status in ("failed", "cancelled", "expired"):
        http = Http(accepted(), _json({"id": JOB, "status": status}))
        b = backend(http)
        assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
        assert b.billed is None
    out = capsys.readouterr().out
    assert out.count(f"check https://openrouter.ai/activity for job {JOB}") == 3


def test_failed_poll_with_usage_cost_is_billed(tmp_path, png, sleeps):
    http = Http(accepted(), _json({"id": JOB, "status": "failed", "error": "x", "usage": {"cost": 0.3}}))
    b = backend(http)
    assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
    assert b.billed == pytest.approx(0.3) and b.last_id == JOB and b.recoverable is False


def test_completed_but_download_fails_is_billed_and_recoverable(tmp_path, png, sleeps, capsys):
    for bad in ((404, b"nope"), (409, b""), OSError("reset"),
                http.client.IncompleteRead(b"partial", 99000)):
        b = backend(Http(accepted(), done(0.5), bad))
        assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
        assert b.billed == pytest.approx(0.5) and b.last_id == JOB and b.recoverable is True
    assert not (tmp_path / "o.mp4").exists()


def test_a_poll_cut_short_is_retried(tmp_path, png, sleeps):
    b = backend(Http(accepted(), http.client.IncompleteRead(b""), done(0.5), (200, b"V")))
    assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") == pytest.approx(0.5)
    assert (tmp_path / "o.mp4").exists()


def test_submit_errors_are_unbilled(tmp_path, png, sleeps, capsys):
    for status, body in ((400, {"error": {"message": "bad size"}}), (401, {"error": {"message": "no key"}}),
                         (402, {"error": {"message": "x", "code": "in_flight_budget_exhausted"}})):
        http = Http(_json(body, status))
        b = backend(http)
        assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
        assert b.billed is None and b.last_id is None and len(http.calls) == 1
    out = capsys.readouterr().out
    assert "OpenRouter error 400: bad size" in out and "OpenRouter error 401: no key" in out
    assert "too many paid jobs at once; wait and run it again" in out


def test_a_server_error_on_submit_is_never_retried(tmp_path, png, sleeps, capsys):
    for status in (408, 500, 502, 503, 504):
        http = Http(_json({"error": {"message": "busy"}}, status), accepted())
        b = backend(http)
        assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
        assert len(http.calls) == 1 and sleeps == []
        out = capsys.readouterr().out
        assert "did not send it again" in out and "https://openrouter.ai/activity" in out, status


def test_timeout_scales_with_duration_and_stays_under_the_reservation_ttl():
    from story_shorts import spend

    assert orv.poll_timeout_s(45) == 2700 and orv.poll_timeout_s(6) == 1800 and orv.poll_timeout_s(600) == 3400
    assert orv.poll_timeout_s(600) < spend.RESERVATION_TTL_S


def test_timeout_logs_the_estimate_as_unconfirmed_and_prints_the_recover_command(tmp_path, png, sleeps, capsys):
    running = _json({"id": JOB, "status": "in_progress"})
    http = Http(accepted(), *[running] * 200)
    b = backend(http)
    assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
    assert b.billed == pytest.approx(6 * 0.05) and b.last_id == JOB and b.recoverable is True
    assert "unconfirmed" in b.billed_note
    assert sum(sleeps) >= 1800
    assert f"OpenRouter job {JOB} is still running after 30 minutes" in capsys.readouterr().out


def test_poll_5xx_retried_four_times_then_stops(tmp_path, png, sleeps):
    http = Http(accepted(), *[_json({"error": "boom"}, 502)] * 5, done())
    b = backend(http)
    assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
    assert len(http.calls) == 1 + 5  # the submit, then the first poll and four retries
    assert b.billed == pytest.approx(0.3) and b.recoverable is True
    assert b.billed_note.startswith("unconfirmed: its poll kept failing")


def test_a_poll_5xx_that_clears_goes_on(tmp_path, png, sleeps):
    http = Http(accepted(), _json({"error": "boom"}, 502), OSError("blip"), done(), (200, b"V"))
    assert backend(http).generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") == 0.5


def test_a_poll_429_or_a_bad_200_body_is_retried_like_a_5xx(tmp_path, png, sleeps):
    http = Http(accepted(), _json({"error": "slow down"}, 429), (200, b"<html>"), done(), (200, b"V"))
    assert backend(http).generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") == 0.5


def test_a_poll_401_403_or_404_stops_the_wait_at_once(tmp_path, png, sleeps):
    for status in (401, 403, 404):
        http = Http(accepted(), _json({"error": "no"}, status), done())
        b = backend(http)
        assert b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4") is None
        assert len(http.calls) == 2 and b.recoverable is True
        assert f"HTTP {status}" in b.billed_note and "still running" not in b.billed_note


def test_key_only_sent_to_openrouter_hosts(tmp_path, png, sleeps):
    evil = "https://evil.example.com/steal"
    http = Http(accepted(polling_url=evil), done(unsigned_urls=[evil]), (200, b"V"))
    b = backend(http)
    b.generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4")
    assert all("evil.example.com" not in c[1] for c in http.calls)
    assert http.calls[1][1] == POLL and http.calls[2][1] == CONTENT
    sub = "https://eu.openrouter.ai/api/v1/videos/job-abc"
    http = Http(accepted(polling_url=sub), done(), (200, b"V"))
    backend(http).generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o2.mp4")
    assert http.calls[1][1] == sub


def test_the_real_http_never_sends_the_key_off_openrouter():
    b = OpenRouterVideo(KEY, "alibaba/happywan", dict(DEFAULT_PRICES))
    with pytest.raises(ProjectError, match="only to openrouter.ai"):
        b._http("GET", "https://evil.example.com/x")
    with pytest.raises(ProjectError, match="only to openrouter.ai"):
        b._http("GET", "https://openrouter.ai.evil.com/x")


def test_the_key_is_never_printed(tmp_path, png, sleeps, capsys):
    http = Http(_json({"error": {"message": f"bad key {KEY}"}}, 401))
    backend(http).generate("p", [png()], ROLES_ONE, "480p", 6, tmp_path / "o.mp4")
    out = capsys.readouterr().out
    assert KEY not in out and "bad key ***" in out


def test_recover_downloads_a_completed_job(tmp_path):
    http = Http(done(), (200, b"V"))
    out = tmp_path / "r.mp4"
    assert backend(http).recover(JOB, out) is True and out.read_bytes() == b"V"
    assert http.calls[0][:2] == ("GET", POLL)


def test_recover_of_a_running_job_returns_false(tmp_path, capsys):
    http = Http(_json({"id": JOB, "status": "in_progress"}))
    assert backend(http).recover(JOB, tmp_path / "r.mp4") is False
    assert "in_progress" in capsys.readouterr().out


def test_recover_says_why_it_failed(tmp_path, capsys):
    for status, body in ((401, {"error": {"message": "no key"}}), (404, {"error": {"message": "no such job"}})):
        assert backend(Http(_json(body, status))).recover(JOB, tmp_path / "r.mp4") is False
        out = capsys.readouterr().out
        assert f"OpenRouter answered {status} for job {JOB}" in out
    assert backend(Http((0, b"down"))).recover(JOB, tmp_path / "r.mp4") is False
    assert "no reply" in capsys.readouterr().out


def test_edit_is_refused():
    with pytest.raises(ProjectError, match="HappyWan has no edit in story-shorts yet"):
        backend(Http()).edit(Path("c.mp4"), "x", "480p", Path("o.mp4"))
