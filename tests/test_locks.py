"""The lock every read-change-write of a film file holds, so agents may run in parallel."""
import ast
import json
import multiprocessing
import re
import threading
import time
from pathlib import Path

import pytest

from story_shorts import locks, records, shotfile
from story_shorts.project import ProjectError

import helpers_locks

SRC = Path(__file__).resolve().parent.parent / "plugins" / "story-shorts" / "src" / "story_shorts"


def _spawn(target, *args):
    return multiprocessing.get_context("spawn").Process(target=target, args=args)


def _run_all(procs):
    for p in procs:
        p.start()
    for p in procs:
        p.join(120)
        assert p.exitcode == 0


def test_the_lock_is_reentrant_in_one_thread(tmp_path):
    f = tmp_path / "r.json"
    with locks.file_lock(f):
        with locks.file_lock(f):
            records.write_json(f, {"a": 1})  # a writer inside a held lock takes no second one
        records.update_json(f, lambda d: d.update(b=2), default={}, kind=dict)
    assert json.loads(f.read_text()) == {"a": 1, "b": 2}


def test_the_lock_is_free_again_after_the_block_and_after_an_error(tmp_path):
    f = tmp_path / "r.json"
    with pytest.raises(RuntimeError):
        with locks.file_lock(f):
            raise RuntimeError
    got = []
    t = threading.Thread(target=lambda: got.append(locks.file_lock(f, timeout=3).__enter__()))
    t.start()
    t.join(5)
    assert got and not t.is_alive()


def test_two_threads_exclude_each_other(tmp_path):
    f = tmp_path / "r.json"
    inside, worst = [0], [0]

    def work():
        for _ in range(20):
            with locks.file_lock(f):
                inside[0] += 1
                worst[0] = max(worst[0], inside[0])
                time.sleep(0.001)
                inside[0] -= 1

    ts = [threading.Thread(target=work) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert worst[0] == 1


def test_lock_files_live_under_the_film_not_beside_the_content(tmp_path):
    (tmp_path / "story-shorts.toml").write_text("")
    f = tmp_path / "05_prompts" / "S01.md"
    lock = locks.lock_file_for(f)
    assert lock.parent == (tmp_path / ".story-shorts" / "locks").resolve()
    assert lock != locks.lock_file_for(tmp_path / "05_prompts" / "S02.md")
    assert locks.lock_file_for(f) == lock


def test_parallel_processes_lose_no_update_of_a_json_record(tmp_path):
    f = tmp_path / "takes.json"
    _run_all([_spawn(helpers_locks.bump, str(f), 25) for _ in range(6)])
    assert json.loads(f.read_text())["n"] == 150


def test_parallel_processes_lose_no_take_row(tmp_path):
    (tmp_path / "story-shorts.toml").write_text("")
    prompts = tmp_path / "05_prompts"
    prompts.mkdir()
    (prompts / "S01.md").write_text("# S01\n\n" + shotfile.TAKES_HEADER, encoding="utf-8")
    _run_all([_spawn(helpers_locks.add_takes, str(tmp_path), "S01", 1 + 25 * k, 25) for k in range(6)])
    rows = [ln for ln in (prompts / "S01.md").read_text(encoding="utf-8").splitlines() if re.match(r"\| T\d+ ", ln)]
    assert len(rows) == 150 and len(set(rows)) == 150 and all(r.endswith("|") for r in rows)


def test_a_killed_process_leaves_no_lock(tmp_path):
    f, ready = tmp_path / "r.json", tmp_path / "ready"
    p = _spawn(helpers_locks.hold, str(f), str(ready))
    p.start()
    deadline = time.monotonic() + 30
    while not ready.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ready.exists()
    p.terminate()
    p.join(10)
    t0 = time.monotonic()
    with locks.file_lock(f, timeout=5):
        pass
    assert time.monotonic() - t0 < 5


def test_a_lock_that_cannot_be_had_says_so(tmp_path, monkeypatch):
    f, ready = tmp_path / "r.json", tmp_path / "ready"
    p = _spawn(helpers_locks.hold, str(f), str(ready))
    p.start()
    try:
        deadline = time.monotonic() + 30
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        with pytest.raises(ProjectError, match="could not lock r.json for 60 s"):
            with locks.file_lock(f, timeout=0.5):
                pass
    finally:
        p.terminate()
        p.join(10)


# ---- every writer of a film file goes through the lock, or declares why it need not

# (file, function): the write is not a record, or is held by a lock the writer takes on its own.
OTHER_OUTPUTS = {
    ("animatic.py", "_write_video"): "the sound mix of one run, in its temporary folder",
    ("animatic.py", "build"): "the table of the animatic this run made, and its manifest, rewritten whole",
    ("backends/gflow.py", "generate"): "a downloaded clip or log, never read-modified",
    ("backends/gflow.py", "stage"): "a staged input copy",
    ("backends/omni_api.py", "_write_video"): "a downloaded clip",
    ("backends/openrouter.py", "_download"): "a downloaded clip",
    ("backends/gemini_tts.py", "_write_wav"): "a narration line's audio, written whole",
    ("check_clip.py", "_write_snap_crops"): "downloaded frames",
    ("check_clip.py", "_write_pop_crops"): "reviewer crops cut from the clip, rewritten whole at each check",
    ("clay.py", "_write_measure_spec"): "rewritten whole at each render, read by no writer",
    ("clay.py", "run_clay"): "the clay clip, swapped in whole",
    ("clay_check.py", "write_report"): "the .md next to the report; the .json goes through records",
    ("check_props.py", "blender_masks"): "the stamp of the masks one run has just rendered",
    ("cut.py", "build_smooth"): "cut output: audio, video and the edl, rewritten whole",
    ("cut.py", "build_plain"): "cut output, rewritten whole",
    ("cut.py", "build_cut"): "cut output, rewritten whole",
    ("driver.py", "_blender"): "the spec of one Blender run, in its temporary folder",
    ("driver.py", "_encode"): "the driver clip, swapped in whole",
    ("driver.py", "_finish"): "the measure.json of this render, swapped in whole",
    ("driver.py", "_stamp"): "stamps the measure.json its own run has just written",
    ("driver.py", "_write_masks"): "the masks of one render, swapped in whole",
    ("edit_take.py", "_encode"): "an edited take's sound, in the cut's temporary folder",
    ("export.py", "run_export"): "export output",
    ("faces.py", "gallery"): "the .gitignore of the face cache; the cache itself goes through records",
    ("faces.py", "setup"): "the face models, in the user's cache folder, each swapped in whole",
    ("fix_frame.py", "apply"): "a frame swapped in whole, the old one moved to _old/",
    ("init.py", "_write"): "a new film's files",
    ("init.py", "_copy_tree"): "a new film's files",
    ("interpolate.py", "retime"): "a retimed clip, swapped in whole",
    ("jobs.py", "_build_local"): "a drawing made from a job",
    ("jobs.py", "_save_replacing"): "a drawing swapped in whole, the old one moved to _old/",
    ("jobs.py", "_save_aside"): "a drawing swapped in whole, the old one moved to _old/",
    ("jobs.py", "_put_back"): "a drawing swapped back after a failed save",
    ("lineup.py", "save_atomic"): "a drawing",
    ("loudness.py", "set_loudness"): "the sound of one export, in its temporary folder",
    ("media.py", "encode_images"): "frames and clips",
    ("gitignore.py", "append"): "lines added at the end of the film's .gitignore by migrate, run alone",
    ("migrate.py", "_write"): "the one-off rewrite of an old film, run alone",
    ("migrate.py", "_rename_all"): "the one-off rewrite of an old film, run alone",
    ("migrate.py", "run_migrate"): "the one-off rewrite of an old film, run alone",
    ("motion_check.py", "report"): "the .md next to the report; the .json goes through records",
    ("model_docs.py", "main"): "the plugin's own docs, rewritten from the model table; no film file",
    ("narration_draft.py", "_save"): "a new draft_vN.json, created exclusively so two runs never share one",
    ("narration_draft.py", "run_draft"): "the .md of the draft_vN.json this run created",
    ("music.py", "_save"): "a new music_vN and its notes, created exclusively so two runs never share one",
    ("patch_take.py", "patch_take"): "a new take's video, moved into place under an id held for it",
    ("progress.py", "_write"): "a render's progress file, swapped in whole, written by its one render",
    ("progress.py", "resumable"): "the fingerprint beside a render's frames, written by its one render",
    ("review.py", "write_report"): "review reports, rewritten whole",
    ("sfx.py", "_save"): "a new sound effect, created exclusively so two runs never share a number",
    ("shot.py", "keep_wrong_shape"): "moves a paid video to _raw/",
    ("spend.py", "_write_reservations"): "the spend log and reservations, under spend.lock",
    ("take_cmd.py", "_write_take_file"): "a new take's video, written under a name of its own",
    ("take_cmd.py", "add_take"): "a new take's video, moved into place under an id held for it",
    ("timing.py", "run_timing"): "timing.json, derived and rewritten whole",
    ("versions.py", "move_aside"): "moves a file to _old/",
    ("versions.py", "place"): "moves a file to _old/",
}

# Declare each writing function, not a whole file: a record writer added to a file that holds other outputs has to
# go through records or join the table with its reason.

WRITERS = {"write_text", "write_bytes", "os.replace", "os.rename", "shutil.copy2", "shutil.copyfile",
           "shutil.move", "shutil.copy"}


def _writes(tree):
    # A function named `*_locked` is only called with the lock held (see shotfile._append_row).
    """(function name, line, locked) of each file write in the module. `locked` is True inside a `with` on a
    records.locked(...) or locks.file_lock(...) block."""
    out = []

    def walk(node, func, locked):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func = node.name
        if isinstance(node, ast.With):
            for item in node.items:
                text = ast.unparse(item.context_expr)
                if "locked(" in text or "file_lock(" in text:
                    locked = True
        if isinstance(node, ast.Call):
            f = node.func
            name = ast.unparse(f)
            if name.endswith((".write_text", ".write_bytes")):
                name = name.rsplit(".", 1)[1]
            elif name.endswith(".rename"):  # Path.rename moves a file as os.rename does
                name = "os.rename"
            elif name.endswith(".replace") and len(node.args) == 1 and not node.keywords \
                    and not isinstance(node.args[0], ast.Constant):
                name = "os.replace"  # Path.replace swaps a file in as os.replace does (str.replace has two arguments)
            # open(path, mode) and path.open(mode): the mode is the second argument of the first, the first of the second
            mode_args = node.args[1:2] if name == "open" else node.args[:1] if name.endswith(".open") else []
            is_open_w = name.split(".")[-1] == "open" and any(
                isinstance(a, ast.Constant) and isinstance(a.value, str) and set(a.value) & set("wax")
                and len(a.value) <= 3 for a in [*mode_args, *[k.value for k in node.keywords if k.arg == "mode"]])
            if name in WRITERS or is_open_w:
                out.append((func, node.lineno, locked))
        for child in ast.iter_child_nodes(node):
            walk(child, func, locked)

    walk(tree, "", False)
    return out


def test_every_writer_of_a_film_file_is_locked_or_declared():
    unknown = []
    for py in sorted(SRC.rglob("*.py")):
        rel = py.relative_to(SRC).as_posix()
        if rel in ("records.py", "locks.py") or rel.startswith("blender_scripts/"):
            continue
        for func, line, locked in _writes(ast.parse(py.read_text(encoding="utf-8"))):
            if locked or func.endswith("_locked") or (rel, func) in OTHER_OUTPUTS:
                continue
            unknown.append(f"{rel}:{line} in {func or '<module>'}")
    assert not unknown, (
        "these write a file without records.write_json / records.update_json / records.locked; a record file must "
        "go through them, and any other output joins OTHER_OUTPUTS with its reason: " + ", ".join(unknown))


def test_the_declared_outputs_still_exist():
    for rel, func in OTHER_OUTPUTS:
        text = (SRC / rel).read_text(encoding="utf-8")
        assert f"def {func}(" in text, f"{rel} has no {func}: drop it from OTHER_OUTPUTS"


def test_the_guard_sees_pathlib_writers():
    tree = ast.parse("def f(p, tmp):\n    with p.open('w') as fh:\n        pass\n    tmp.replace(p)\n"
                     "    p.write_text('x')\n    'a'.replace('a')\n    x = 'abc'.replace('a', 'b')\n"
                     "    p.open()\n    open(p)\n")
    assert [line for _, line, _ in _writes(tree)] == [2, 4, 5]
