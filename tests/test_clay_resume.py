"""A clay render that was cut off is taken up again: finished drawings are kept, and the clay is the same, frame for
frame, as one rendered in a single run. The fake runner covers the command; the last test runs headless Blender."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from test_clay import _fake_blender, _setup_shot, _tail

from story_shorts import blender as bl
from story_shorts import clay, outcomes, progress
from story_shorts.project import ProjectError


def dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def record(p, state="running", pid=None, done=5):
    """progress.json as a render leaves it."""
    with progress.Progress(p.progress, "S04 clay", 14, done=done):
        pass
    data = progress.read(p.progress)
    data.update(state=state, pid=pid or dead_pid())
    p.progress.write_text(json.dumps(data), encoding="utf-8")


def spying(frames: int, seen: list):
    """The fake render, noting the drawings it found and the progress file it was given."""
    def runner(argv, **kw):
        _tail_args, arg = _tail(argv)
        seen.append((sorted(f.name for f in Path(arg("--out")).glob("clay_*.png")), arg("--progress")))
        return _fake_blender(frames)(argv, **kw)

    return runner


@pytest.mark.ffmpeg
def test_only_an_unfinished_render_hands_its_drawings_to_the_next_one(film):
    p = _setup_shot(film, "S04")
    seen: list = []
    p.frames.mkdir(parents=True)
    for name in ("clay_0001.png", "clay_0003.png"):
        (p.frames / name).write_bytes(b"old")
    for state in ("running", "failed"):
        record(p, state)
        clay.run_clay(film, "S04", runner=spying(27, seen))
        found, given = seen[-1]
        assert "clay_0001.png" in found and Path(given).resolve() == p.progress.resolve()
    record(p, "done")  # Blender finished after the command was stopped: no clay was made of the drawings yet
    clay.run_clay(film, "S04", runner=spying(27, seen))
    assert "clay_0001.png" in seen[-1][0]
    record(p, "done")
    os.utime(p.json, (time.time() + 5,) * 2)  # a finished clay is rendered afresh, as before
    clay.run_clay(film, "S04", runner=spying(27, seen))
    assert seen[-1][0] == []
    p.progress.unlink()  # and so is one from before progress files
    clay.run_clay(film, "S04", runner=spying(27, seen))
    assert seen[-1][0] == []


@pytest.mark.ffmpeg
def test_a_render_that_is_still_running_is_not_started_twice(film):
    p = _setup_shot(film, "S04")
    record(p, pid=os.getpid())
    seen: list = []
    with pytest.raises(ProjectError, match=rf"still running \(process {os.getpid()}, 5 of 14"):
        clay.run_clay(film, "S04", runner=spying(27, seen))
    assert seen == []


BUILD = """
import sys, bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 16

def cube(name, at, size):
    bpy.ops.mesh.primitive_cube_add(size=size, location=at)
    o = bpy.context.object
    o.name = name
    return o

ground = cube("ground", (0, 0, -0.5), 1.0)
ground.scale = (8, 8, 1)
mover = cube("mover", (-1.2, 0, 0.5), 0.8)
mover.keyframe_insert("location", frame=1)
mover.location = (1.2, 0, 1.5)
mover.keyframe_insert("location", frame=16)
faller = cube("faller", (0.3, -0.6, 3.0), 0.6)
faller.rotation_euler = (0.4, 0.3, 0.2)
bpy.ops.rigidbody.world_add()
for o, kind in ((ground, "PASSIVE"), (faller, "ACTIVE")):
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.rigidbody.object_add(type=kind)
    o.select_set(False)

cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
scene.collection.objects.link(cam)
cam.location = (0, -9, 2.5)
cam.rotation_euler = (1.47, 0, 0)
scene.camera = cam
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
"""

# Runs render_clay.py, and ends Blender dead (no clean-up, as a killed process) once five drawings are on disk.
CUT_OFF = """
import importlib.util, os, sys
from story_shorts import progress

args = sys.argv[sys.argv.index("--") + 1:]
step = progress.Progress.step

def step_then_die(self, n=1):
    step(self, n)
    if self.done >= 5:
        os._exit(9)

progress.Progress.step = step_then_die
spec = importlib.util.spec_from_file_location("render_clay", args[0])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
sys.exit(module.main(args[1:]))
"""

VALUES = {"background": 0.85, "rules": [{"match": "ground*", "role": "ground", "grey": 0.6},
                                        {"match": "mover*", "role": "mover", "grey": 0.15},
                                        {"match": "faller*", "role": "faller", "grey": 0.3}]}


def drawings(p) -> dict:
    return {f.name: np.asarray(Image.open(f).convert("RGB")).copy() for f in sorted(p.frames.glob("clay_*.png"))}


def sampled(p) -> list:
    """What the measurement took from each frame as it was stepped through. (The object-id pass after the last drawing,
    "cover" and "vis_size", differs by a few pixels between any two runs of an unbaked rigid body, cut off or not.)"""
    drawn = json.loads((p.frames / "measure.json").read_text(encoding="utf-8"))["drawings"]
    return [{k: v for k, v in d.items() if k not in ("cover", "vis_size")} for d in drawn]


@pytest.mark.blender
@pytest.mark.ffmpeg
def test_a_restarted_render_skips_finished_frames_and_matches_an_uninterrupted_one(film, tmp_path):
    p = clay.clay_paths(film, "S04")
    p.blend.parent.mkdir(parents=True)
    (film / "03_blender" / "clay-values.json").write_text(json.dumps(VALUES), encoding="utf-8")
    build = tmp_path / "build.py"
    build.write_text(BUILD, encoding="utf-8")
    assert bl.run_blender(None, build, None, [str(p.blend)]) == 0

    clay.run_clay(film, "S04", ones=True)
    whole, whole_mp4 = drawings(p), hashlib.sha256(p.mp4.read_bytes()).hexdigest()
    whole_measure = sampled(p)
    assert len(whole) == 16 and len({a.tobytes() for a in whole.values()}) > 8  # things do move
    shutil.rmtree(p.dir)

    wrapper = tmp_path / "cut_off.py"
    wrapper.write_text(CUT_OFF, encoding="utf-8")

    def cut_off(argv, **kw):
        i = argv.index("-P")
        script, rest = argv[i + 1], argv[argv.index("--") + 1:]
        return subprocess.run([*argv[:i], "-P", str(wrapper), "--", script, *rest])

    with pytest.raises(ProjectError, match="clay render of S04 failed"):
        clay.run_clay(film, "S04", ones=True, runner=cut_off)
    done = {f.name: f.stat().st_mtime_ns for f in p.frames.glob("clay_*.png")}
    assert len(done) == 5 and not p.mp4.exists()
    assert "Interrupted render: S04 clay, 5 of 16 frames done" in outcomes.render_lines(film)[0]

    clay.run_clay(film, "S04", ones=True)
    assert {name: (p.frames / name).stat().st_mtime_ns for name in done} == done  # skipped, not rendered again
    again = drawings(p)
    assert list(again) == list(whole)
    assert [name for name in whole if not np.array_equal(whole[name], again[name])] == []
    assert hashlib.sha256(p.mp4.read_bytes()).hexdigest() == whole_mp4
    assert sampled(p) == whole_measure
    written = progress.read(p.progress)
    assert written["state"] == "done" and written["frames_done"] == 16
    assert outcomes.render_lines(film) == []

    # a render cut off under other inputs starts over
    shutil.rmtree(p.dir)
    with pytest.raises(ProjectError):
        clay.run_clay(film, "S04", ones=True, runner=cut_off)
    (film / "03_blender" / "clay-values.json").write_text(json.dumps({**VALUES, "background": 0.75}), encoding="utf-8")
    old = {f.name: f.stat().st_mtime_ns for f in p.frames.glob("clay_*.png")}
    clay.run_clay(film, "S04", ones=True)
    assert all((p.frames / name).stat().st_mtime_ns != at for name, at in old.items())
