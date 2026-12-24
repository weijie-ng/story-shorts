import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from story_shorts import progress

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels" * 4 + b"\x00\x00\x00\x00IEND\xaeB`\x82"


def test_the_record_follows_the_render_to_done(tmp_path):
    path = tmp_path / "clay" / progress.FILE
    with progress.Progress(path, "clay S01", 4) as p:
        first = progress.read(path)
        assert first["state"] == "running" and first["frames_done"] == 0 and first["frames_total"] == 4
        assert first["job"] == "clay S01" and first["pid"] == os.getpid()
        assert first["s_per_frame"] is None and first["eta_s"] is None
        time.sleep(0.02)
        p.step()
        mid = progress.read(path)
        assert mid["frames_done"] == 1 and mid["s_per_frame"] > 0
        assert mid["eta_s"] == pytest.approx(3 * mid["s_per_frame"], abs=0.1)
        p.step(3)
    last = progress.read(path)
    assert last["state"] == "done" and last["frames_done"] == 4 and last["eta_s"] == 0
    assert last["started"] <= last["updated"]
    assert [f.name for f in path.parent.iterdir()] == [progress.FILE]  # written atomically, no part left


def test_frames_from_an_earlier_run_do_not_count_as_speed(tmp_path):
    path = tmp_path / progress.FILE
    with progress.Progress(path, "driver S01", 10, done=8) as p:
        assert progress.read(path)["frames_done"] == 8
        time.sleep(0.05)
        p.step()
        data = progress.read(path)
        assert data["frames_done"] == 9 and data["s_per_frame"] >= 0.04


def test_a_render_that_raises_is_failed(tmp_path):
    path = tmp_path / progress.FILE
    with pytest.raises(KeyboardInterrupt):
        with progress.Progress(path, "j", 2):
            raise KeyboardInterrupt
    assert progress.read(path)["state"] == "failed"
    assert not progress.is_interrupted(progress.read(path))


def test_a_record_that_cannot_be_written_does_not_stop_the_render(tmp_path):
    (tmp_path / "file").write_text("x", encoding="utf-8")
    with progress.Progress(tmp_path / "file" / progress.FILE, "j", 1) as p:
        p.step()


def test_read_gives_none_for_a_missing_or_broken_file(tmp_path):
    assert progress.read(tmp_path / "no.json") is None
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    assert progress.read(tmp_path / "bad.json") is None
    (tmp_path / "list.json").write_text("[]", encoding="utf-8")
    assert progress.read(tmp_path / "list.json") is None


def test_interrupted_is_a_running_record_whose_process_is_gone_or_that_has_stalled():
    now = time.time()
    mine = {"state": "running", "pid": os.getpid(), "updated": now, "s_per_frame": None}
    assert not progress.is_interrupted(mine)
    gone = subprocess.Popen([sys.executable, "-c", "pass"], stdin=subprocess.DEVNULL)
    gone.wait()
    assert progress.is_interrupted({**mine, "pid": gone.pid})
    assert not progress.is_interrupted({**mine, "pid": gone.pid, "state": "done"})
    assert not progress.is_interrupted({**mine, "updated": now - 9 * 60})
    assert progress.is_interrupted({**mine, "updated": now - 11 * 60})
    assert not progress.is_interrupted({**mine, "updated": now - 11 * 60, "s_per_frame": 60})  # 20 frames: 20 min
    assert progress.is_interrupted({**mine, "updated": now - 21 * 60, "s_per_frame": 60})
    assert not progress.is_interrupted(None)


def test_looking_for_a_process_leaves_it_running():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdin=subprocess.DEVNULL)
    try:
        data = {"state": "running", "pid": child.pid, "updated": time.time()}
        assert not progress.is_interrupted(data) and not progress.is_interrupted(data)
        with pytest.raises(subprocess.TimeoutExpired):
            child.wait(0.5)
    finally:
        child.kill()
        child.wait()


def test_find_lists_the_clay_and_driver_records(tmp_path):
    shots = tmp_path / "03_blender" / "shots"
    want = [shots / "S01" / "clay" / progress.FILE, shots / "S02" / "driver" / progress.FILE]
    for path in [*want, shots / "S03" / "other" / progress.FILE]:
        path.parent.mkdir(parents=True)
        path.write_text("{}", encoding="utf-8")
    assert progress.find(tmp_path) == want
    assert progress.find(tmp_path / "nothing") == []


def test_the_fingerprint_follows_the_bytes_and_the_settings_not_the_place(tmp_path):
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "shot.blend").write_bytes(b"scene")
        (tmp_path / folder / "values.json").write_text("{}", encoding="utf-8")
    one = [tmp_path / "a" / "shot.blend", tmp_path / "a" / "values.json"]
    two = [tmp_path / "b" / "values.json", tmp_path / "b" / "shot.blend"]
    base = progress.fingerprint(one, {"res": "720p", "ones": False})
    assert base == progress.fingerprint(two, {"ones": False, "res": "720p"})
    assert base != progress.fingerprint(one, {"res": "360p", "ones": False})
    assert base != progress.fingerprint([*one, tmp_path / "a" / "missing.py"], {"res": "720p", "ones": False})
    (tmp_path / "a" / "shot.blend").write_bytes(b"moved")
    assert base != progress.fingerprint(one, {"res": "720p", "ones": False})


def test_resumable_keeps_the_whole_frames_of_the_same_fingerprint(tmp_path):
    frames = tmp_path / "frames"
    assert progress.resumable(frames, "one") == set()
    (frames / "f_0001.png").write_bytes(PNG)
    (frames / "clay_0003.png").write_bytes(PNG)
    (frames / "f_0005.png").write_bytes(PNG[:-5])  # cut off while being written
    (frames / "f_0007.png").write_bytes(b"")
    (frames / "S01_first.png").write_bytes(PNG)
    assert progress.resumable(frames, "one") == {1, 3}
    assert progress.resumable(frames, "one") == {1, 3}
    assert progress.resumable(frames, "two") == set()  # rendered from something else: cleared
    assert sorted(p.name for p in frames.iterdir()) == ["S01_first.png", progress.FINGERPRINT_FILE]
    assert progress.resumable(frames, "two") == set()


def test_frames_with_no_recorded_fingerprint_are_rendered_again(tmp_path):
    (tmp_path / "f_0001.png").write_bytes(PNG)
    assert progress.resumable(tmp_path, "one") == set()
    assert not (tmp_path / "f_0001.png").exists()


def test_progress_imports_only_the_standard_library():
    """Blender's python imports it: at import time it loads no other module of the plugin and nothing installed."""
    src = Path(progress.__file__).resolve().parents[1]
    code = ("import sys; sys.path.insert(0, sys.argv[1]); before = set(sys.modules)\n"
            "import story_shorts.progress\n"
            "new = {m for m in set(sys.modules) - before}\n"
            "bad = [m for m in new if m.split('.')[0] not in sys.stdlib_module_names\n"
            "       and m not in ('story_shorts', 'story_shorts.progress')]\n"
            "print(__import__('json').dumps(bad))")
    out = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(src)], stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == []
