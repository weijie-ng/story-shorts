import os
import subprocess

import pytest

from story_shorts.backends import gflow as gf
from story_shorts.backends.gflow import GflowBackend
from story_shorts.project import ProjectError, load_config


def make_cfg(out_dir, **kw):
    """A real Config from a toml in a temp folder; the folder is not the project root the tests pass in."""
    import tempfile
    from pathlib import Path

    root = Path(tempfile.mkdtemp())
    (root / "story-shorts.toml").write_text(
        'title = "Test Film"\n[gflow]\noutput_dir = "' + (Path(out_dir).as_posix() if out_dir else '') + '"\n', encoding="utf-8")
    return load_config(root)


def png(path):
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (1, 2, 3)).save(path)
    return path


def test_requires_output_dir(tmp_path):
    cfg = make_cfg("")
    with pytest.raises(ProjectError, match=r"backend gflow needs \[gflow\] output_dir in story-shorts.toml"):
        GflowBackend(cfg, tmp_path)


def test_stage_paths_use_slug(tmp_path):
    out = tmp_path / "flow-out"
    img = png(tmp_path / "02_refs" / "hero.png")
    backend = GflowBackend(make_cfg(out), tmp_path)
    inside = backend.stage("S01", [img])
    assert inside == ["/output/test-film/S01/02_refs-hero.png"]
    assert (out / "test-film" / "S01" / "02_refs-hero.png").exists()


def test_env_on_windows(tmp_path, monkeypatch):
    backend = GflowBackend(make_cfg(tmp_path / "o"), tmp_path)
    monkeypatch.setattr(os, "name", "nt")
    env = backend.env()
    assert env["MSYS_NO_PATHCONV"] == "1"
    assert env["MCP_GATEWAY_DOCKER_BIND_ALLOW_WRITABLE_PATHS"] == (tmp_path / "o").as_posix()
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.delenv("MSYS_NO_PATHCONV", raising=False)
    assert "MSYS_NO_PATHCONV" not in backend.env()


def test_pace_waits(tmp_path, monkeypatch):
    backend = GflowBackend(make_cfg(tmp_path / "o"), tmp_path)
    stamp = tmp_path / ".story-shorts" / "gflow-last-call"
    stamp.parent.mkdir()
    stamp.write_text("")
    os.utime(stamp, (1000, 1000))
    sleeps = []
    monkeypatch.setattr(gf.time, "time", lambda: 1030.0)
    monkeypatch.setattr(gf.time, "sleep", sleeps.append)
    backend.pace()
    assert sleeps == [60.0]
    # no wait once the gap has passed
    os.utime(stamp, (1000, 1000))
    monkeypatch.setattr(gf.time, "time", lambda: 1200.0)
    backend.pace()
    assert sleeps == [60.0]


def test_waf_refusal_stops(tmp_path, monkeypatch):
    img = png(tmp_path / "02_refs" / "hero.png")
    backend = GflowBackend(make_cfg(tmp_path / "o"), tmp_path)
    monkeypatch.setattr(gf.time, "sleep", lambda s: None)

    def fake_run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, stdout='{"error": "PUBLIC_ERROR_UNUSUAL_ACTIVITY"}', stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(ProjectError, match=r"Flow refused the call \(WAF\). Wait several hours"):
        backend.generate("a prompt", [img], gf.ROLES_R2V, "360p", 6, tmp_path / "06_generations" / "S01_T01_360p.mp4")


def test_success_copies_clip_and_costs_zero(tmp_path, monkeypatch):
    img = png(tmp_path / "02_refs" / "hero.png")
    outdir = tmp_path / "o"
    backend = GflowBackend(make_cfg(outdir), tmp_path)
    monkeypatch.setattr(gf.time, "sleep", lambda s: None)
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        clip = outdir / "test-film" / "S01" / "clip.mp4"
        clip.write_bytes(b"video")
        return subprocess.CompletedProcess(cmd, 0, stdout="saved /output/test-film/S01/clip.mp4\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    target = tmp_path / "06_generations" / "S01_T01_360p.mp4"
    assert backend.generate("a prompt", [img], gf.ROLES_R2V, "360p", 6, target) == 0.0
    assert target.read_bytes() == b"video"
    assert len(calls) == 1
    cmd = calls[0][0]
    assert "reference_images=/output/test-film/S01/02_refs-hero.png" in cmd
    assert "project_name=Test Film" in cmd and "mode=r2v" in cmd and "count=1" in cmd


def test_failure_returns_none_and_edit_refused(tmp_path, monkeypatch):
    img = png(tmp_path / "a" / "b.png")
    backend = GflowBackend(make_cfg(tmp_path / "o"), tmp_path)
    monkeypatch.setattr(gf.time, "sleep", lambda s: None)
    monkeypatch.setattr(subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="nope", stderr=""))
    assert backend.generate("p", [img], gf.ROLES_R2V, "360p", 6, tmp_path / "S02_T01_360p.mp4") is None
    with pytest.raises(ProjectError, match="video edits need the api backend"):
        backend.edit(tmp_path / "c.mp4", "x", "360p", tmp_path / "d.mp4")


def _frames_backend(tmp_path, monkeypatch):
    """A backend with a recorded project id and two frames, for the reuse tests."""
    a, b = png(tmp_path / "f" / "a.png"), png(tmp_path / "f" / "b.png")
    (tmp_path / "06_generations").mkdir(exist_ok=True)
    (tmp_path / "06_generations" / "flow-project.txt").write_text("proj-1", encoding="utf-8")
    monkeypatch.setattr(gf.time, "sleep", lambda s: None)
    return GflowBackend(make_cfg(tmp_path / "o"), tmp_path), [a]


def test_failed_reused_call_falls_back_to_plain_upload(tmp_path, monkeypatch):
    backend, imgs = _frames_backend(tmp_path, monkeypatch)
    video_calls = []
    uploads = []

    def fake_run(cmd, **kw):
        assert kw["stdin"] is subprocess.DEVNULL
        if cmd[:2] == ["docker", "run"]:
            uploads.append(cmd)
            frame = cmd[-1]
            return subprocess.CompletedProcess(
                cmd, 0, stdout='FRAMES_JSON {"%s": {"media_id": "m1", "reused": true}}' % frame, stderr="")
        video_calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, stdout="Reference Not Found", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    role = "The attached image is the opening frame of this shot: begin exactly on it."
    assert backend.generate("p", imgs, role, "360p", 6, tmp_path / "S01_T01_360p.mp4") is None
    assert "initial_frame=m1" in video_calls[0]
    assert backend.generate("p", imgs, role, "360p", 6, tmp_path / "S01_T02_360p.mp4") is None
    assert len(uploads) == 1  # the second call skipped the upload-once step
    assert any(a.startswith("initial_frame=/output/test-film/S01/") for a in video_calls[1])


def test_missing_docker_is_a_project_error(tmp_path, monkeypatch):
    img = png(tmp_path / "a" / "b.png")
    backend = GflowBackend(make_cfg(tmp_path / "o"), tmp_path)
    monkeypatch.setattr(gf.time, "sleep", lambda s: None)

    def boom(cmd, **kw):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(subprocess, "run", boom)
    with pytest.raises(ProjectError, match="needs docker on PATH"):
        backend.generate("p", [img], gf.ROLES_R2V, "360p", 6, tmp_path / "S01_T01_360p.mp4")


def test_missing_docker_for_upload_step_falls_back(tmp_path, monkeypatch):
    backend, imgs = _frames_backend(tmp_path, monkeypatch)
    call = ["x", "initial_frame=/output/a.png"]

    def boom(cmd, **kw):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(subprocess, "run", boom)
    assert backend.reuse_uploads(call, "proj-1") == call


def test_unreadable_clip_returns_none(tmp_path, monkeypatch):
    img = png(tmp_path / "a" / "b.png")
    backend = GflowBackend(make_cfg(tmp_path / "o"), tmp_path)
    monkeypatch.setattr(gf.time, "sleep", lambda s: None)
    # gflow names a clip that is not on disk
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 0, stdout="/output/test-film/S01/ghost.mp4", stderr=""))
    assert backend.generate("p", [img], gf.ROLES_R2V, "360p", 6, tmp_path / "S01_T01_360p.mp4") is None
