"""The driver route's paid step: the edit request, the claim, recovery and what is refused before any of it.
OpenRouter's HTTP layer is faked; no request leaves the machine."""
import dataclasses
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest
from PIL import Image

from conftest import spend_lines
from fakes import TUNNEL_HOST, fake_cloudflared
from helpers import _clay_shot, _shot, _shots, make_clip
from story_shorts import (claims, clay_check, driver_files, driver_take, motion_check, outcomes, paid_results, progress,
                          prompt_checks, shot as shot_mod, source_host, spend, take_cmd)
from story_shorts import status as status_mod
from story_shorts.approvals import approve
from story_shorts.backends import openrouter as orv
from story_shorts.backends.openrouter import OpenRouterVideo
from story_shorts.cli import main
from story_shorts.project import DEFAULT_PRICES, ProjectError, load_config
from story_shorts.prompts import build_prompts
from story_shorts.shot import recover_take, run_shot
from story_shorts.shotfile import takes

JOB = "gen-vid-1"
URL = "https://example.org/S01_driver.mp4"
KEY = "sk-or-test"
REAL_FETCH = source_host._fetch
pytestmark = pytest.mark.ffmpeg


def _json(d, status=200):
    return status, json.dumps(d).encode()


def accepted(job=JOB):
    return _json({"id": job, "polling_url": f"{orv.BASE}/videos/{job}"}, 202)


def done(cost=0.98):
    return _json({"status": "completed", "usage": {"cost": cost}})


class Http:
    """A scripted `_http`: each call takes the next reply (a reply may be a function, or an exception to raise)."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, method, url, body=None, timeout=None):
        self.calls.append((method, url, body))
        reply = self.replies.pop(0)
        reply = reply() if callable(reply) else reply
        if isinstance(reply, BaseException):
            raise reply
        return reply

    @property
    def posts(self):
        return [body for method, _, body in self.calls if method == "POST"]


def backend(*replies):
    video = OpenRouterVideo(KEY, "alibaba/happywan", dict(DEFAULT_PRICES))
    video._http = Http(*replies)
    return video


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    """(the driver render's bytes, the take's bytes): a take is a few frames short of its driver."""
    d = tmp_path_factory.mktemp("clips")
    return (make_clip(d / "driver.mp4", seconds=5.0, audio=False).read_bytes(),
            make_clip(d / "take.mp4", seconds=4.875).read_bytes())


@pytest.fixture(autouse=True)
def served(monkeypatch):
    """No check-clip review, no wait between polls, and a user's URL answers with what this dict holds for it."""
    from story_shorts import check_clip

    files = {}
    monkeypatch.setattr(check_clip, "check_clip", lambda *a, **k: [])
    monkeypatch.setattr(orv, "_sleep", lambda s: None)
    monkeypatch.setattr(source_host, "_fetch", lambda url, headers, limit: (200, files[url][:limit]))
    return files


def build(root, *shots):
    _shots(root, list(shots), variables={"PLACE": "glade"})
    build_prompts(root)


def driver_shot(**kw):
    return _clay_shot("S01", route="driver", route_reason="a face close up", **kw)


def render(root, blob, face_free=True):
    p = driver_files.driver_paths(root, "S01")
    p.dir.mkdir(parents=True, exist_ok=True)
    p.mp4.write_bytes(blob)
    driver_files.record_render(root, "S01", {"fps": 24, "duration_s": 5.0, "size": [180, 320]})
    approve(root, "S01:driver", face_free=face_free)


@pytest.fixture
def driver(film, clips, served):
    """A film with one approved, face-free driver shot whose driver is also at URL."""
    (film / ".env").write_text(f"GEMINI_API_KEY=g\nOPENROUTER_API_KEY={KEY}\n", encoding="utf-8")
    build(film, driver_shot())
    render(film, clips[0])
    served[URL] = clips[0]
    return film


def take(root, video, **kw):
    kw.setdefault("source_url", URL)
    return run_shot(root, "S01", video=video, **kw)


def claim_of(root, res="480p"):
    return claims.read(root, f"S01_{res}")


def ok_replies(clips, job=JOB):
    return accepted(job), done(), (200, clips[1])


def _edit(path, drop=None, **values):
    data = {**json.loads(path.read_text(encoding="utf-8")), **values}
    data.pop(drop, None)
    path.write_text(json.dumps(data), encoding="utf-8")


def stop_after_submit(root):
    """A run stopped (Ctrl+C) while it waits for its job."""
    with pytest.raises(KeyboardInterrupt):
        take(root, backend(accepted(), KeyboardInterrupt()))
    assert claim_of(root)["state"] == "submitted"


# ---------------------------------------------------------------- the dry run and the request

def test_the_dry_run_prints_source_seconds_times_input_plus_output_price(driver, capsys, monkeypatch):
    monkeypatch.setattr(source_host, "_fetch", lambda *a: pytest.fail("a dry run fetches nothing"))
    monkeypatch.setattr(source_host, "_command", lambda: pytest.fail("a dry run opens no tunnel"))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    (driver / ".env").write_text("", encoding="utf-8")  # and it needs no key
    capsys.readouterr()
    assert run_shot(driver, "S01", res="720p", dry_run=True) == []
    out = capsys.readouterr().out
    assert "price: 5 source s x (US$0.10 input + US$0.10 output) per source second = US$1.00 a take" in out
    assert "S01 720p driver take 5s x1: US$1.00" in out and "dry run: nothing sent" in out
    assert "What leaves this machine for S01" in out and "S01_driver.mp4" in out
    assert "--tunnel or --source-url" in out and "OpenRouter and HappyWan's provider" in out
    assert claim_of(driver, "720p") is None and not spend_lines(driver)


def test_the_request_is_an_edit_of_the_url_and_the_take_is_logged(driver, clips):
    Image.new("RGB", (90, 160), (10, 20, 30)).save(driver / "02_references" / "hero.png")
    build(driver, driver_shot(attach=["hero"]))
    video = backend(*ok_replies(clips))
    assert take(driver, video) == ["T01"]
    (body,) = video._http.posts
    assert set(body) == {"model", "task", "prompt", "resolution", "generate_audio", "input_references"}
    assert (body["model"], body["task"], body["resolution"]) == ("alibaba/happywan", "edit", "480p")
    first, image = body["input_references"]
    assert first == {"type": "video_url", "video_url": {"url": URL}}
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert (driver / "06_generations" / "S01_T01_480p.mp4").read_bytes() == clips[1]
    (line,) = spend_lines(driver)
    assert (line["command"], line["item"], line["usd"], line["task"], line["job_id"]) == (
        "shot", "S01_T01_480p", 0.98, "edit", JOB)
    (row,) = takes(driver, "S01")
    assert "driver edit" in row.notes and f"id {JOB}" in row.notes and row.trim is None and row.head is None
    claim = claim_of(driver)
    assert set(claim) == {"label", "out", "state", "job_id", "ts", "pid", "estimate_usd", "driver"}
    assert (claim["label"], claim["out"], claim["state"], claim["job_id"]) == (
        "S01_480p", "06_generations/S01_T01_480p.mp4", "done", JOB)
    assert claim["estimate_usd"] == pytest.approx(0.5)
    assert take(driver, backend(*ok_replies(clips, "gen-vid-2"))) == ["T02"]  # a finished job stops nothing


def test_the_command_builds_the_driver_models_backend_itself(driver, clips, monkeypatch, capsys):
    http = Http(*ok_replies(clips))
    monkeypatch.setattr(OpenRouterVideo, "_http", lambda self, *a, **k: http(*a, **k))
    monkeypatch.chdir(driver)
    assert main(["shot", "S01", "--res", "480p", "--source-url", URL, "--no-check"]) == 0
    assert http.posts[0]["model"] == "alibaba/happywan" and claim_of(driver)["state"] == "done"
    assert "What leaves this machine for S01" in capsys.readouterr().out


def test_count_takes_are_separate_jobs_one_after_the_other(driver, clips):
    video = backend(*ok_replies(clips, "a"), *ok_replies(clips, "b"))
    assert take(driver, video, count=2) == ["T01", "T02"]
    assert [x["job_id"] for x in spend_lines(driver)] == ["a", "b"]


def test_an_image_made_for_review_is_never_sent(driver, clips):
    (driver / "02_references" / "style").mkdir(exist_ok=True)
    Image.new("RGB", (9, 16)).save(driver / "02_references" / "style" / "style-guide.png")
    build(driver, driver_shot(attach=["style/style-guide"]))
    video = backend(*ok_replies(clips))
    take(driver, video)
    assert len(video._http.posts[0]["input_references"]) == 1


def test_edit_needs_a_public_url(tmp_path):
    with pytest.raises(ProjectError, match="public https URL"):
        backend().edit(tmp_path / "a.mp4", "p", "480p", tmp_path / "o.mp4", seconds=5)


def test_the_tunnel_stays_up_until_the_job_is_over_and_then_closes(driver, clips, monkeypatch, tmp_path, served):
    monkeypatch.setattr(source_host, "_fetch", REAL_FETCH)  # not the user's URL: the fake tunnel
    opened = fake_cloudflared(monkeypatch, tmp_path)
    up = []

    def while_the_job_runs():
        url = video._http.posts[0]["input_references"][0]["video_url"]["url"]
        assert url.startswith(TUNNEL_HOST + "/") and url.endswith(".mp4")
        with urllib.request.urlopen(url.replace(TUNNEL_HOST, opened()[1]), timeout=20) as r:
            up.append(r.read())
        return done()

    video = backend(accepted("a"), while_the_job_runs, (200, clips[1]), accepted("b"), done(), (200, clips[1]))
    assert take(driver, video, source_url=None, tunnel=True, count=2) == ["T01", "T02"]
    assert up == [clips[0]]
    first, second = (body["input_references"][0] for body in video._http.posts)
    assert first == second, "one tunnel serves every take of the run"
    pid, origin = opened()
    assert not progress._alive(pid)
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(origin, timeout=20)


# ---------------------------------------------------------------- what is refused before anything is sent

@pytest.mark.parametrize("break_it, message", [
    (lambda p: p.json.unlink(), "no driver render yet"),
    (lambda p: _edit(p.json, drop="approved_hash"), "driver is not approved"),
    (lambda p: p.mp4.write_bytes(b"other"), "changed after it was approved"),
    (lambda p: _edit(p.json, drop="face_free"), "shows no real face and no private text"),
    (lambda p: _edit(p.json, duration_s=60), "edits 2 to 45 s"),
    (lambda p: _edit(p.json, size=[320, 180]), "not the film's 9:16"),
], ids=["missing", "unapproved", "stale", "not face-free", "too long", "wrong shape"])
def test_the_source_must_be_the_approved_face_free_driver(driver, break_it, message):
    break_it(driver_files.driver_paths(driver, "S01"))
    video = backend()
    with pytest.raises(ProjectError, match=message):
        take(driver, video)
    assert not video._http.calls and claim_of(driver) is None and not spend_lines(driver)


def test_a_driver_approved_before_an_input_changed_needs_the_flag(driver, clips):
    lib = driver / "03_blender" / "lib.blend"
    lib.write_bytes(b"1")
    driver_files.record_render(driver, "S01", {"duration_s": 5.0}, ["03_blender/lib.blend"])
    approve(driver, "S01:driver", face_free=True)
    lib.write_bytes(b"2")
    with pytest.raises(ProjectError, match="before an input changed"):
        take(driver, backend())
    assert take(driver, backend(*ok_replies(clips)), allow_unapproved=True) == ["T01"]


def _motion_flags(monkeypatch, *ids, status="fresh", message=""):
    """The motion checks now find these must-fix flags."""
    flags = [clay_check.Flag(i, "off_lens", clay_check.HIGH, 1.0, 2.0, [], {}, f"flag {i}.", "Turn the head.")
             for i in ids]
    monkeypatch.setattr(motion_check, "gate",
                        lambda *a: clay_check.GateResult(status, flags, message=message, refuse=bool(flags)))


def test_must_fix_motion_flags_refuse(driver, monkeypatch):
    _motion_flags(monkeypatch, "a")
    with pytest.raises(ProjectError, match="1 must-fix motion flag is open:\n  flag a"):
        take(driver, backend())
    _motion_flags(monkeypatch, status="stale", message="S01: the motion facts are of other blocking")
    with pytest.raises(ProjectError, match="of other blocking"):
        take(driver, backend())


def test_a_flag_the_approval_did_not_accept_refuses(driver, clips, monkeypatch):
    _edit(driver_files.driver_paths(driver, "S01").json, check_override={"reason": "the user's words", "flags": ["a"]})
    _motion_flags(monkeypatch, "a", "b")
    with pytest.raises(ProjectError, match=r"flag b\.") as refused:
        take(driver, backend())
    assert "flag a." not in str(refused.value)
    _motion_flags(monkeypatch, "a")
    assert take(driver, backend(*ok_replies(clips))) == ["T01"]


def test_the_host_flags(driver):
    with pytest.raises(ProjectError, match="add --tunnel .* or --source-url"):
        run_shot(driver, "S01", video=backend())
    with pytest.raises(ProjectError, match="not both"):
        take(driver, backend(), tunnel=True)
    with pytest.raises(ProjectError, match="never sent again"):
        take(driver, backend(), retry_shape=1)
    assert claim_of(driver) is None
    Image.new("RGB", (90, 160)).save(driver / "02_references" / "hero.png")
    build(driver, _shot("S01", attach=["hero"]))
    with pytest.raises(ProjectError, match="not a driver shot"):
        take(driver, backend())


def test_a_driver_model_without_the_role_is_refused(driver, monkeypatch):
    cfg = load_config(driver)
    omni = dataclasses.replace(cfg, models={**cfg.models, "driver": "gemini-omni-1.2-flash"})
    monkeypatch.setattr(shot_mod, "load_config", lambda root: omni)
    with pytest.raises(ProjectError, match="cannot edit a driver video; use one of 'alibaba/happywan'"):
        run_shot(driver, "S01", dry_run=True)


def test_a_url_that_is_not_the_driver_is_refused_before_the_submit(driver, clips, served):
    video = backend()
    for body, message in ((b"<html>a page</html>", "not an mp4"), (clips[1], "not the approved driver")):
        served[URL] = body
        with pytest.raises(ProjectError, match=message):
            take(driver, video)
        assert claim_of(driver) is None, "a failure before the submit releases the claim"
    assert not video._http.calls and not spend_lines(driver)


def test_the_cap_stops_before_a_claim_or_a_call(driver):
    toml = driver / "story-shorts.toml"
    text = toml.read_text(encoding="utf-8")
    assert "[budget]" in text
    toml.write_text(text.replace("[budget]", "[budget]\ncap_usd = 0.10"), encoding="utf-8")
    assert load_config(driver).cap_usd == 0.10
    video = backend()
    with pytest.raises(ProjectError, match="budget cap"):
        take(driver, video)
    assert not video._http.calls and claim_of(driver) is None and spend.total(driver) == 0


# ---------------------------------------------------------------- the claim: never pay twice

@pytest.mark.parametrize("status, kept", [(400, False), (402, False), (429, False), (408, True), (500, True),
                                          (503, True)])
def test_a_refused_submit_releases_the_claim_and_an_unknown_one_keeps_it(driver, status, kept):
    assert take(driver, backend(_json({"error": {"message": "no"}}, status))) == []
    assert (claim_of(driver) is not None) == kept and not spend_lines(driver)
    if kept:
        assert claim_of(driver)["state"] == "sent"
        again = backend()
        with pytest.raises(ProjectError, match="a job may exist"):
            take(driver, again)
        with pytest.raises(ProjectError, match="a job may exist"):
            recover_take(driver, "S01", "", res="480p")
        assert not again._http.calls


def test_a_submit_with_no_reply_keeps_the_claim(driver):
    assert take(driver, backend(TimeoutError("timed out"))) == []
    assert claim_of(driver)["state"] == "sent"


def test_a_failed_job_is_over_and_the_shot_can_run_again(driver, clips):
    assert take(driver, backend(accepted(), _json({"status": "failed", "error": "moderation"}))) == []
    assert claim_of(driver)["state"] == "done" and not spend_lines(driver)
    assert take(driver, backend(*ok_replies(clips))) == ["T01"]


def test_two_concurrent_launches_make_one_submit(driver, clips):
    inside, release = threading.Event(), threading.Event()

    def slow_submit():
        inside.set()
        assert release.wait(30)
        return accepted()

    first = backend(slow_submit, done(), (200, clips[1]))
    result = {}
    thread = threading.Thread(target=lambda: result.update(made=take(driver, first)))
    thread.start()
    try:
        assert inside.wait(30)
        second = backend()
        with pytest.raises(ProjectError, match="another story-shorts command is paying"):
            take(driver, second)
        with pytest.raises(ProjectError, match="another story-shorts command"):
            recover_take(driver, "S01", "", res="480p", video=second)
        assert not second._http.calls
    finally:
        release.set()
        thread.join(60)
    assert result["made"] == ["T01"] and len(first._http.posts) == 1 and len(spend_lines(driver)) == 1


def test_claims_made_at_the_same_time_give_one_winner(tmp_path):
    (tmp_path / "story-shorts.toml").write_text("", encoding="utf-8")
    start, won, lost = threading.Barrier(8), [], []

    def run():
        start.wait()
        try:
            with claims.working(tmp_path, "S01_480p"):
                won.append(claims.acquire(tmp_path, "S01_480p", "out.mp4", 1.0))
                while len(lost) < 7:  # still on the job while the others ask
                    time.sleep(0.01)
        except ProjectError as e:
            lost.append(str(e))

    threads = [threading.Thread(target=run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert len(won) == 1 and len(lost) == 7
    assert all("another story-shorts command" in m for m in lost)


def test_a_claim_of_a_run_that_died_before_sending_is_taken_over(tmp_path):
    """Whatever process number it left: numbers are reused, so a live one proves nothing."""
    (tmp_path / "story-shorts.toml").write_text("", encoding="utf-8")
    claim = claims.acquire(tmp_path, "S01_480p", "out.mp4", 1.0)
    claim.path.write_text(json.dumps({**claim.record, "pid": os.getppid()}), encoding="utf-8")
    assert claims.acquire(tmp_path, "S01_480p", "out.mp4", 1.0).state == "claimed"
    claim.path.write_text("{", encoding="utf-8")
    with pytest.raises(ProjectError, match="cannot be read"):
        claims.acquire(tmp_path, "S01_480p", "out.mp4", 1.0)


# ---------------------------------------------------------------- recovery

KILLED = """
import json, os, sys
from pathlib import Path
sys.path[:0] = {path!r}
from story_shorts import source_host
from story_shorts.backends.openrouter import OpenRouterVideo
from story_shorts.project import DEFAULT_PRICES
from story_shorts.shot import run_shot

blob = Path({mp4!r}).read_bytes()
source_host._fetch = lambda url, headers, limit: (200, blob[:limit])

def http(method, url, body=None, timeout=None):
    if method == "POST":
        return 202, json.dumps({{"id": {job!r}}}).encode()
    os._exit(9)  # the machine dies while it waits: nothing after this runs

video = OpenRouterVideo("k", "alibaba/happywan", dict(DEFAULT_PRICES))
video._http = http
run_shot({root!r}, "S01", video=video, source_url={url!r})
"""


def test_killed_after_the_submit_then_recovered_without_a_new_charge(driver, clips):
    script = KILLED.format(path=[p for p in sys.path if p], root=str(driver), url=URL, job=JOB,
                           mp4=str(driver_files.driver_paths(driver, "S01").mp4))
    r = subprocess.run([sys.executable, "-c", script], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 9, r.stderr
    assert claim_of(driver)["state"] == "submitted" and claim_of(driver)["job_id"] == JOB
    assert not spend_lines(driver) and not takes(driver, "S01")

    again = backend()
    with pytest.raises(ProjectError, match=f"job {JOB} was already submitted .*--recover --res 480p"):
        take(driver, again)
    assert not again._http.calls

    video = backend(done(), (200, clips[1]))
    assert recover_take(driver, "S01", "", res="480p", video=video) == "T01"
    assert not video._http.posts, "recovery sends no new job"
    (line,) = spend_lines(driver)
    assert (line["item"], line["usd"], line["job_id"]) == ("S01_T01_480p", 0.98, JOB)
    assert claim_of(driver)["state"] == "done"
    sha = hashlib.sha256(clips[0]).hexdigest()[:12]  # the recovered take still says which driver was sent
    assert takes(driver, "S01")[0].notes == f"recovered from {JOB}, driver edit, driver sha {sha}"
    # asked again, by id: it is in the film, so nothing is fetched or counted twice
    assert recover_take(driver, "S01", JOB, res="480p", video=backend()) == "T01"
    assert len(spend_lines(driver)) == 1


def test_a_take_sent_from_a_gflow_film_is_recovered_without_editing_the_toml(driver, clips, monkeypatch, capsys):
    toml = driver / "story-shorts.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('backend = "api"', 'backend = "gflow"'), encoding="utf-8")
    with pytest.raises(KeyboardInterrupt):
        take(driver, backend(accepted(), KeyboardInterrupt()), backend="api")
    http = Http(done(), (200, clips[1]))
    monkeypatch.setattr(OpenRouterVideo, "_http", lambda self, *a, **k: http(*a, **k))
    monkeypatch.chdir(driver)
    assert main(["shot", "S01", "--recover", "--res", "480p", "--no-check"]) == 0  # the command the run printed
    assert claim_of(driver)["state"] == "done" and not http.posts
    (line,) = spend_lines(driver)
    assert line["detail"].startswith("api, driver edit")


def test_a_job_given_up_on_is_counted_once(driver, clips, monkeypatch, capsys):
    monkeypatch.setattr(orv, "poll_timeout_s", lambda s: 0)
    assert take(driver, backend(accepted(), _json({"status": "pending"}))) == []
    assert claim_of(driver)["state"] == "submitted"
    (line,) = spend_lines(driver)
    assert line["usd"] == pytest.approx(0.5) and line["no_video"]
    assert f"--recover {JOB} --res 480p" in capsys.readouterr().out
    assert recover_take(driver, "S01", JOB, res="480p", video=backend(done(), (200, clips[1]))) == "T01"
    assert claim_of(driver)["state"] == "done"
    assert spend.total(driver) == pytest.approx(0.98)  # the job's real cost, not the estimate on top of it
    assert len(outcomes.Book(driver).calls()) == 1


def test_a_recovery_records_the_real_cost_of_a_job_given_up_on_once(driver, clips, monkeypatch):
    monkeypatch.setattr(orv, "poll_timeout_s", lambda s: 0)
    assert take(driver, backend(accepted(), _json({"status": "pending"}))) == []
    assert spend.total(driver) == pytest.approx(0.5)  # the estimate, unconfirmed
    again = lambda: recover_take(driver, "S01", JOB, res="480p", video=backend(done(0.73), (200, clips[1])))
    with monkeypatch.context() as m:  # stopped after the fetch, before the take row
        m.setattr(driver_take, "append_take", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            again()
    assert again() == "T01"
    assert spend.total(driver) == pytest.approx(0.73)
    (call,) = outcomes.Book(driver).calls()  # still one paid call, at what it cost
    assert (call.usd, call.outcome) == (pytest.approx(0.73), "open")
    assert paid_results.ledger(driver).usd == pytest.approx(0.73)


@pytest.mark.parametrize("real", [0.2, None], ids=["cheaper", "no-figure"])
def test_a_recovered_job_cheaper_than_estimated_or_with_no_figure(driver, clips, monkeypatch, real):
    monkeypatch.setattr(orv, "poll_timeout_s", lambda s: 0)
    assert take(driver, backend(accepted(), _json({"status": "pending"}))) == []
    reply = done(real) if real else _json({"status": "completed"})
    assert recover_take(driver, "S01", "", res="480p", video=backend(reply, (200, clips[1]))) == "T01"
    spent = real or 0.5  # with no figure the estimate is all there is
    assert spend.total(driver) == pytest.approx(spent) == pytest.approx(paid_results.ledger(driver).usd)
    assert sum(c.usd for c in outcomes.Book(driver).calls()) == pytest.approx(spent)


def test_the_bytes_sent_are_the_ones_judged(driver, clips, served, monkeypatch):
    """A render that lands between the approval's check and the read is neither approved nor cleared of faces."""
    def rendered_meanwhile(root, sid):
        driver_files.driver_paths(root, sid).mp4.write_bytes(clips[1])
        served[URL] = clips[1]  # the user's copy follows the file

    monkeypatch.setattr(motion_check, "refusal", rendered_meanwhile)
    video = backend()
    with pytest.raises(ProjectError, match="changed while it was being read"):
        take(driver, video)
    assert not video._http.calls and claim_of(driver) is None


@pytest.mark.parametrize("later", [
    _json({"status": "failed", "error": "could not fetch the input video"}), _json({"error": "gone"}, 404),
], ids=["failed", "gone"])
def test_a_job_given_up_on_that_is_over_is_not_advised_for_recovery(driver, clips, monkeypatch, capsys, later):
    monkeypatch.setattr(orv, "poll_timeout_s", lambda s: 0)
    assert take(driver, backend(accepted(), _json({"status": "pending"}))) == []
    assert any("Recover it" in line for line in paid_results.lines(driver))
    spent = spend.total(driver)
    capsys.readouterr()
    for job in ("", JOB):  # asked twice, it is written down once
        with pytest.raises(ProjectError, match="could not recover"):
            recover_take(driver, "S01", job, res="480p", video=backend(later, later))
    assert capsys.readouterr().out.count("shows whether the job was billed") == 1
    assert claim_of(driver)["state"] == "done" and len(spend_lines(driver)) == 2
    assert spend.total(driver) == pytest.approx(spent)  # the estimate stays until the activity page is read
    (line,) = [text for text in paid_results.lines(driver) if "billed, no video" in text]
    assert "cannot be recovered" in line and "Recover it" not in line
    (call,) = outcomes.Book(driver).calls()
    assert call.outcome == "rejected"


def test_recovery_waits_for_a_job_that_is_still_running(driver, clips):
    stop_after_submit(driver)
    pending = _json({"status": "in_progress"})
    video = backend(pending, pending, done(), (200, clips[1]))
    assert recover_take(driver, "S01", "", res="480p", video=video) == "T01"
    assert not video._http.posts


def test_a_job_that_expired_is_logged_once_and_frees_the_shot(driver):
    stop_after_submit(driver)
    with pytest.raises(ProjectError, match="could not recover"):
        recover_take(driver, "S01", "", res="480p", video=backend((410, b"expired")))
    (line,) = spend_lines(driver)
    assert line["usd"] == pytest.approx(0.5) and "expired" in line["detail"] and line["recoverable"] is False
    assert claim_of(driver)["state"] == "done"


def test_a_wrong_id_does_not_close_the_claim(driver):
    stop_after_submit(driver)
    with pytest.raises(ProjectError, match="could not recover"):
        recover_take(driver, "S01", "typo", res="480p", video=backend((404, b"no such job")))
    assert claim_of(driver)["state"] == "submitted" and not spend_lines(driver)


def test_a_recovery_that_cannot_reach_openrouter_keeps_the_claim(driver):
    stop_after_submit(driver)
    for reply in (OSError("down"), (401, b"no"), (500, b"")):
        with pytest.raises(ProjectError, match="could not recover"):
            recover_take(driver, "S01", "", res="480p", video=backend(reply))
        assert claim_of(driver)["state"] == "submitted" and not spend_lines(driver)


def test_two_recoveries_at_once_save_and_count_the_job_once(driver, clips):
    stop_after_submit(driver)
    inside, release = threading.Event(), threading.Event()

    def slow_reply():
        inside.set()
        assert release.wait(30)
        return done()

    result = {}
    first = backend(slow_reply, (200, clips[1]))
    thread = threading.Thread(
        target=lambda: result.update(tid=recover_take(driver, "S01", "", res="480p", video=first)))
    thread.start()
    try:
        assert inside.wait(30)
        for job in ("", JOB):
            second = backend(done(), (200, clips[1]))
            with pytest.raises(ProjectError, match="another story-shorts command"):
                recover_take(driver, "S01", job, res="480p", video=second)
            assert not second._http.calls
    finally:
        release.set()
        thread.join(60)
    assert result["tid"] == "T01" and len(spend_lines(driver)) == 1 and len(takes(driver, "S01")) == 1


def test_a_recovery_records_the_job_id_of_a_request_that_got_no_reply(driver, monkeypatch):
    assert take(driver, backend(TimeoutError("timed out"))) == []
    monkeypatch.setattr(orv, "poll_timeout_s", lambda s: 0)
    pending = _json({"status": "pending"})
    with pytest.raises(ProjectError, match="could not recover"):
        recover_take(driver, "S01", JOB, res="480p", video=backend(pending, pending))
    assert (claim_of(driver)["state"], claim_of(driver)["job_id"]) == ("submitted", JOB)
    assert len(spend_lines(driver)) == 1


def test_an_older_jobs_id_does_not_close_the_record_of_a_lost_one(driver, clips):
    assert take(driver, backend(*ok_replies(clips, "old-job"))) == ["T01"]
    assert take(driver, backend(TimeoutError("timed out"))) == []
    assert recover_take(driver, "S01", "old-job", res="480p", video=backend()) == "T01"
    assert claim_of(driver)["state"] == "sent"
    again = backend()
    with pytest.raises(ProjectError, match="a job may exist"):
        take(driver, again)
    assert not again._http.calls


# ---------------------------------------------------------------- the budget cap

def _cap(root, usd):
    toml = root / "story-shorts.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace("[budget]", f"[budget]\ncap_usd = {usd}"), encoding="utf-8")
    return load_config(root)


@pytest.mark.parametrize("stop", ["ctrl+c", "no reply"])
def test_the_cap_counts_a_sent_job_that_is_not_logged_yet(driver, clips, stop):
    """Its reservation is gone once the command ends, and the provider still bills it."""
    cfg = _cap(driver, 0.90)
    if stop == "ctrl+c":
        stop_after_submit(driver)
    else:
        assert take(driver, backend(TimeoutError("timed out"))) == []
    assert not spend_lines(driver) and not spend.fits(driver, cfg, 0.41)
    with pytest.raises(ProjectError, match="budget cap.*US\\$0.50 reserved"):
        with spend.reserve(driver, cfg, 0.50, "S02_T01_480p"):
            pass
    with pytest.raises(ProjectError, match="already submitted|a job may exist"):  # not "raise the cap"
        take(driver, backend())


def test_a_logged_or_running_job_is_counted_once_under_the_cap(driver, clips, monkeypatch):
    cfg = _cap(driver, 1.00)
    during = []

    def while_it_runs():
        during.append((spend.fits(driver, cfg, 0.49), spend.fits(driver, cfg, 0.51)))
        return done()

    assert take(driver, backend(accepted("a"), while_it_runs, (200, clips[1]))) == ["T01"]
    assert during == [(True, False)], "the reservation and the claim of one job are not added up"
    monkeypatch.setattr(orv, "poll_timeout_s", lambda s: 0)
    cfg = dataclasses.replace(cfg, cap_usd=2.00)
    monkeypatch.setattr(shot_mod, "load_config", lambda root: cfg)
    assert take(driver, backend(accepted("b"), _json({"status": "pending"}))) == []  # given up on: logged
    assert spend.total(driver) == pytest.approx(1.48)
    assert spend.fits(driver, cfg, 0.52) and not spend.fits(driver, cfg, 0.53)


def test_recover_without_a_job(driver, capsys):
    with pytest.raises(ProjectError, match="no unfinished job is recorded for S01 at 480p"):
        recover_take(driver, "S01", "", res="480p")
    claims.acquire(driver, "S01_480p", "06_generations/S01_T01_480p.mp4", 0.5)
    assert recover_take(driver, "S01", "", res="480p") is None
    assert "stopped before it sent anything" in capsys.readouterr().out and claim_of(driver) is None


def test_the_cli_recovers_without_an_id_and_never_reads_that_as_a_new_take(driver, monkeypatch, capsys):
    monkeypatch.chdir(driver)
    monkeypatch.setattr(shot_mod, "run_shot", lambda *a, **k: pytest.fail("--recover must never make a paid call"))
    assert main(["shot", "S01", "--recover", "--res", "480p"]) == 2
    assert "no unfinished job is recorded" in capsys.readouterr().err
    assert main(["shot", "G01", "--recover", "--res", "480p"]) == 2
    assert "needs the interaction or job id" in capsys.readouterr().err
    build(driver, _shot("S02"))
    assert main(["shot", "S02", "--recover", "--res", "480p"]) == 2
    assert "only a driver shot is recovered without one" in capsys.readouterr().err


# ---------------------------------------------------------------- the faces of real people

def _person(root, name="anna"):
    d = root / "02_references" / "characters" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "character.md").write_text(f"# Character: {name.title()}\n\n- **Type:** real person\n", encoding="utf-8")
    for f in ("fullbody.png", "portrait.png"):
        Image.new("RGB", (90, 160)).save(d / f)


def test_the_dry_run_says_that_the_check_sends_the_take_to_the_review_model(driver, capsys):
    review = load_config(driver).models["review"]
    capsys.readouterr()
    run_shot(driver, "S01", dry_run=True)
    assert f"to the review model ({review}); --no-check leaves it out" in capsys.readouterr().out
    run_shot(driver, "S01", dry_run=True, check=False)
    assert "review model" not in capsys.readouterr().out


def test_face_images_of_a_real_person_go_first(driver, capsys):
    _person(driver)
    build(driver, driver_shot(characters=["anna"], attach=["characters/anna/fullbody", "characters/anna/portrait"]))
    capsys.readouterr()
    run_shot(driver, "S01", dry_run=True)
    out = capsys.readouterr().out
    assert "in the order sent: 1 characters/anna/portrait, 2 characters/anna/fullbody" in out
    assert "no face image" not in out and "real people (anna) may be among them" in out


@pytest.mark.parametrize("listed", [True, False])
def test_a_real_person_with_no_face_image_attached_warns(driver, capsys, listed):
    """Named by the shot's characters, or only by the driver render's people."""
    _person(driver)
    build(driver, driver_shot(attach=["characters/anna/fullbody"], characters=["anna"] if listed else []))
    if not listed:
        _edit(driver_files.driver_paths(driver, "S01").json, people=["anna"])
    capsys.readouterr()
    run_shot(driver, "S01", dry_run=True)
    assert "warn  S01 shows anna, a real person, and no face image of them is attached" in capsys.readouterr().out


@pytest.mark.parametrize("listed", [True, False])
def test_a_real_person_with_only_source_photos_still_warns(driver, capsys, listed):
    """Named by the shot's list, or only by its text: the folder has no image of its own yet."""
    d = driver / "02_references" / "characters" / "anna"
    (d / "source").mkdir(parents=True)
    (d / "character.md").write_text("# Character: Anna\n\n- **Type:** real person\n", encoding="utf-8")
    Image.new("RGB", (90, 160)).save(d / "source" / "photo1.png")
    build(driver, driver_shot(**({"characters": ["anna"]} if listed else {"action": "Anna walks."})))
    capsys.readouterr()
    run_shot(driver, "S01", dry_run=True)
    assert "warn  S01 shows anna, a real person, and no face image of them is attached" in capsys.readouterr().out


# ---------------------------------------------------------------- one order of refusals, shared with the other routes

def _named_prop(root):
    """A locked prop with a hero picture, which the driver shot's action names and does not attach."""
    folder = root / "02_references" / "props" / "compass"
    folder.mkdir(parents=True)
    (folder / "prop.md").write_text("# Prop: compass\n\n## Locked description\n> A brass compass with a cracked lid.\n",
                                    encoding="utf-8")
    Image.new("RGB", (90, 160), (10, 20, 30)).save(folder / "hero.png")


def _in_order(out, *parts):
    places = [out.index(p) for p in parts]
    assert places == sorted(places), out


def test_a_driver_take_refuses_in_the_order_of_every_paid_take_and_a_dry_run_says_all(driver, clips, monkeypatch,
                                                                                      capsys):
    _named_prop(driver)
    build(driver, driver_shot(action="Hero lifts the compass."), _shot("S02"))
    for n in (8, 9):
        item = f"S01_T0{n}_480p"
        spend.record(driver, "shot", item, 0.1, "openrouter")
        outcomes.record_outcome(driver, item, "rejected", "anatomy", "six fingers")
    (driver / "01_story" / "brief.md").write_text("- **Film kind:** photoreal\n", encoding="utf-8")
    p = driver_files.driver_paths(driver, "S01")
    _edit(p.json, drop="approved_hash")
    _edit(p.json, drop="face_free")
    _motion_flags(monkeypatch, "a")
    monkeypatch.setattr(prompt_checks, "blocking", lambda *a: ["block S01: a word too many"])
    video = backend()
    capsys.readouterr()

    assert run_shot(driver, "S01", video=video, dry_run=True) == []
    _in_order(capsys.readouterr().out, "01_story/brief.md says", "S01 has 2 rejected paid results",
              "driver is not approved", "has not confirmed", "must-fix motion flag", "a word too many",
              "names compass", "price: 5 source s", "dry run: nothing sent")

    def refused(match, **kw):
        with pytest.raises(ProjectError, match=match):
            take(driver, video, **kw)

    refused("route_reason")
    build(driver, driver_shot(action="Hero lifts the compass."), _shot("S02", route_reason="nothing to block"))
    refused("2 rejected paid results")
    take_cmd.add_cause(driver, "S01", "the hands", "blocking")
    refused("driver is not approved")
    _motion_flags(monkeypatch)  # the flag turns up after the approvals
    approve(driver, "S01:driver")
    refused("has not confirmed")
    approve(driver, "S01:driver", face_free=True)
    _motion_flags(monkeypatch, "a")
    refused("must-fix motion flag")
    _motion_flags(monkeypatch)
    refused("a word too many")
    refused("names compass", allow_prompt_warnings=True)
    assert not video._http.calls and claim_of(driver) is None
    paid = backend(*ok_replies(clips))
    assert take(driver, paid, allow_prompt_warnings=True, allow_missing_refs=True) == ["T01"]


def test_a_dry_run_with_no_render_yet_still_shows_the_price(driver, capsys):
    shutil.rmtree(driver_files.driver_paths(driver, "S01").dir)
    capsys.readouterr()
    assert run_shot(driver, "S01", dry_run=True) == []
    out = capsys.readouterr().out
    assert "no driver render yet" in out and "price: 5 source s" in out and "has not confirmed" not in out


# ---------------------------------------------------------------- the take id and the driver that was sent

def _held_submit(root, clips, res):
    """A run at `res` stopped in its submit until released: (release, the thread, what it made)."""
    inside, release, result = threading.Event(), threading.Event(), {}

    def slow_submit():
        inside.set()
        assert release.wait(30)
        return accepted("gen-slow")

    video = backend(slow_submit, done(), (200, clips[1]))
    thread = threading.Thread(target=lambda: result.update(made=take(root, video, res=res)))
    thread.start()
    assert inside.wait(30)
    return release, thread, result


def test_a_second_resolution_of_one_shot_waits_for_the_first(driver, clips):
    """The stop after rejected results is the shot's, not a resolution's: one paid run of it at a time."""
    release, thread, result = _held_submit(driver, clips, "480p")
    second = backend(*ok_replies(clips, "gen-b"))
    try:
        with pytest.raises(ProjectError, match="Nothing was sent"):
            take(driver, second, res="720p")
    finally:
        release.set()
        thread.join(60)
    assert not second._http.calls and result["made"] == ["T01"]
    assert take(driver, second, res="720p") == ["T02"]


def test_a_recovery_does_not_take_the_id_a_running_take_holds(driver, clips):
    stop_after_submit(driver)  # its claim names T01
    release, thread, result = _held_submit(driver, clips, "720p")  # no row says T01 is taken, so this run has it
    try:
        recovered = recover_take(driver, "S01", "", res="480p", video=backend(done(), (200, clips[1])))
    finally:
        release.set()
        thread.join(60)
    assert (recovered, result["made"]) == ("T02", ["T01"])


def test_the_driver_that_was_sent_is_kept_and_named_on_the_take(driver, clips, tmp_path):
    p = driver_files.driver_paths(driver, "S01")
    (p.masks / "box").mkdir(parents=True)
    (p.masks / "box" / "f_0001.png").write_bytes(b"mask")
    assert take(driver, backend(*ok_replies(clips))) == ["T01"]
    sha = driver_files.sent_digest(takes(driver, "S01")[0].notes)
    assert claim_of(driver)["driver"] == sha == hashlib.sha256(clips[0]).hexdigest()[:12]
    p.mp4.write_bytes(b"a new render")
    (p.masks / "box" / "f_0001.png").write_bytes(b"new mask")
    kept = driver_files.sent_paths(driver, "S01", sha)
    assert kept.mp4.read_bytes() == clips[0] and (kept.masks / "box" / "f_0001.png").read_bytes() == b"mask"
    assert driver_files.read(driver, kept)["duration_s"] == 5.0


def test_status_names_a_driver_render_cut_off_and_a_job_to_fetch_and_not_a_done_one(driver, clips, monkeypatch,
                                                                                    capsys):
    assert take(driver, backend(*ok_replies(clips))) == ["T01"]
    monkeypatch.chdir(driver)

    def status():
        capsys.readouterr()
        assert main(["status"]) == 0
        return capsys.readouterr().out

    assert "Paid job" not in status()  # a done claim stays on disk and is not listed
    with pytest.raises(KeyboardInterrupt):
        take(driver, backend(accepted("gen-lost"), KeyboardInterrupt()))
    path = driver_files.driver_paths(driver, "S01").progress
    for job, flag in (("driver S01", ""), ("driver S01 preview", " --preview")):
        record = {"job": job, "pid": 0, "state": "running", "frames_done": 12, "frames_total": 96,
                  "updated": "2020-01-01T00:00:00Z"}
        path.write_text(json.dumps(record), encoding="utf-8")
        out = status()
        assert f"Interrupted render: S01 driver, 12 of 96 frames done; story-shorts driver S01{flag} takes it" in out
    claim = claims.path(driver, "S01_480p")
    _edit(claim, pid=0)  # the run that was stopped is gone
    assert "story-shorts shot S01 --recover gen-lost --res 480p" in status()


def test_a_wrong_shape_driver_take_is_not_advised_a_rerun_or_a_probe(driver, clips, tmp_path):
    wide = make_clip(tmp_path / "wide.mp4", seconds=4.875, size=(320, 180)).read_bytes()
    assert take(driver, backend(accepted(), done(), (200, wide))) == []
    lines = status_mod.spec_lines(driver) + paid_results.lines(driver)
    text = "\n".join(lines)
    assert "Off spec, driver edit on alibaba/happywan at 480p: 1 of 1 call" in text and "refused" in text
    for wrong in ("--retry-shape", "doctor --live", "for a rerun"):
        assert wrong not in text, text
    # an edit of a driver shot's take is an ordinary edit, which can be rerun
    raw = next(driver.glob("06_generations/**/_raw/*.mp4"))
    spend.record(driver, "edit", "S01_T09_360p", 0.1, "gemini")
    (raw.parent / "S01_T09_360p.mp4").write_bytes(wide)
    edited = [x for x in paid_results.lines(driver) if "S01_T09_360p" in x]
    assert edited and "for a rerun" in edited[0], paid_results.lines(driver)
    # a size off an unverified list, and one the record has no list for
    entry = {"command": "shot", "item": "S01_T09_480p", "task": "edit", "route": "driver", "model": "m", "res": "480p",
             "off": ["size"], "got": {"size_unverified": True}, "asked": {}}
    text = "\n".join(status_mod.spec_report([entry]))
    assert "doctor --live" not in text and "unverified size list" in text, text
