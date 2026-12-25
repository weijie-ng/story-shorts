import hashlib
import io
import json
import shutil

import numpy as np
import pytest
from PIL import Image

from fakes_comfy import QWEN, FakeComfy, use
from story_shorts import approvals, comfy, versions
from story_shorts.cli import main
from story_shorts.fix_frame import OUT_DIR, soft_alpha
from story_shorts.jobs import run_jobs
from story_shorts.project import ProjectError

BOX = "200,100,260,150"


@pytest.fixture
def fake(film, monkeypatch):
    monkeypatch.chdir(film)
    with FakeComfy() as server:
        use(film, server.url)
        yield server


def _picture(path, size=(640, 360), mode="RGB", seed=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    rgb = np.random.default_rng(seed).integers(0, 256, (size[1], size[0], 3), np.uint8)
    img = Image.fromarray(rgb)
    if mode == "RGBA":
        img.putalpha(Image.fromarray(np.random.default_rng(1).integers(0, 256, (size[1], size[0]), np.uint8)))
    img.save(path)
    return path


def _frame(film, **kwargs):
    return _picture(film / "04_frames" / "S01_start.png", **kwargs)


def _pixels(path):
    with Image.open(path) as img:
        return np.asarray(img).astype(int)


def _inside():
    mask = np.zeros((360, 640), bool)
    mask[100:150, 200:260] = True
    return mask


def _run(*extra):
    return main(["fix-frame", "04_frames/S01_start.png", "--box", BOX, "--prompt", "a closed door", "--seeds", "2",
                 *extra])


def test_the_candidates_change_only_the_mask_and_leave_the_frame(film, fake, capsys):
    frame = _frame(film)
    before = frame.read_bytes()
    assert _run() == 0
    out = capsys.readouterr().out
    assert "outside the mask identical" in out and "nothing has changed yet" in out
    assert frame.read_bytes() == before
    for seed in (1, 2):
        got = _pixels(film / OUT_DIR / f"S01_start_s{seed}.png")
        assert np.array_equal(got[~_inside()], _pixels(frame)[~_inside()])
        assert np.abs(got[125, 230] - np.array([40 * seed, 200, 80])).max() == 0  # the fake's paint, mid-mask
    assert (film / OUT_DIR / "S01_start_sheet.png").is_file()
    params = json.loads((film / OUT_DIR / "S01_start.json").read_text(encoding="utf-8"))
    assert params["candidates"] == ["S01_start_s1.png", "S01_start_s2.png"]
    assert params["frame"] == "04_frames/S01_start.png"
    graph = json.loads((film / OUT_DIR / "S01_start_graph.json").read_text(encoding="utf-8"))
    assert graph["1"]["inputs"]["unet_name"] == QWEN and all(n["_meta"]["title"] for n in graph.values())
    assert [g["9"]["inputs"]["noise_seed"] for g in fake.graphs] == [1, 2]
    assert fake.graphs[0]["6"]["inputs"]["prompt"] == "Edit of <image1>: a closed door"


def test_the_model_gets_the_area_around_the_mask_in_multiples_of_32(film, fake):
    _picture(film / "04_frames" / "S01_start.png", size=(1280, 720))
    _run()
    name = fake.graphs[0]["5"]["inputs"]["image"]
    import io

    with Image.open(io.BytesIO(fake.files[name])) as sent:
        assert sent.width % 32 == 0 and sent.height % 32 == 0 and 900_000 < sent.width * sent.height < 1_200_000


def test_references_are_sent_as_image_2_and_an_unmentioned_one_is_named(film, fake, capsys):
    _frame(film)
    _picture(film / "02_references" / "door.png", size=(64, 64))
    assert _run("--ref", "02_references/door.png") == 0
    graph = fake.graphs[0]
    assert graph["20"]["class_type"] == "LoadImage" and graph["6"]["inputs"]["images.image_2"] == ["20", 0]
    assert "does not mention <image2>" in capsys.readouterr().out


def test_an_alpha_channel_is_kept(film, fake):
    frame = _frame(film, mode="RGBA")
    _run()
    got = _pixels(film / OUT_DIR / "S01_start_s1.png")
    assert np.array_equal(got[..., 3], _pixels(frame)[..., 3])
    assert np.array_equal(got[~_inside()], _pixels(frame)[~_inside()])


def test_a_mask_png_and_a_small_box_still_change_their_pixels(film, fake):
    _frame(film)
    mask = np.zeros((360, 640), np.uint8)
    mask[20:28, 30:39] = 255  # far thinner than the default 16 px fade
    Image.fromarray(mask).save(film / "mask.png")
    assert main(["fix-frame", "04_frames/S01_start.png", "--mask", "mask.png", "--prompt", "plain wall",
                 "--seeds", "1"]) == 0
    got, was = _pixels(film / OUT_DIR / "S01_start_s1.png"), _pixels(film / "04_frames/S01_start.png")
    assert np.abs(got[24, 34] - np.array([40, 200, 80])).max() == 0
    assert np.array_equal(got[mask == 0], was[mask == 0])


def test_from_a_subfolder_a_mask_named_from_the_film_folder_is_found(film, fake, monkeypatch):
    _frame(film)
    Image.fromarray(np.where(_inside(), 255, 0).astype(np.uint8)).save(film / "mask.png")
    monkeypatch.chdir(film / "04_frames")
    assert main(["fix-frame", "04_frames/S01_start.png", "--mask", "mask.png", "--prompt", "x", "--seeds", "1"]) == 0


def test_soft_alpha_fades_inside_the_mask_only_and_never_erases_a_thin_part():
    mask = np.zeros((100, 200), bool)
    mask[10:90, 10:90] = True
    mask[40:46, 150:180] = True
    alpha = soft_alpha(mask, 16)
    assert not alpha[~mask].any()
    assert alpha[50, 50] == 1 and 0 < alpha[50, 10] < 0.2  # ramps in from the edge
    assert alpha[40:46, 150:180].max() == 1  # the 6 px bar reaches full strength
    mask[65:75, 90:190] = True  # an arm on the square: past the square's own fade it is as strong as it would be alone
    alpha = soft_alpha(mask, 16)
    assert alpha[69, 120:180].min() == 1 and alpha[50, 50] == 1 and 0 < alpha[50, 10] < 0.2


def test_apply_moves_the_old_frame_aside_and_the_approval_reads_changed(film, fake, capsys):
    frame = _frame(film)
    (film / "04_frames" / "frames.json").write_text(json.dumps(
        {"jobs": [{"id": "S01_start", "out": "04_frames/S01_start.png", "prompt": "x"}]}), encoding="utf-8")
    approvals.approve(film, "S01_start")
    before = frame.read_bytes()
    _run()
    candidate = film / OUT_DIR / "S01_start_s2.png"
    capsys.readouterr()
    assert main(["fix-frame", "apply", f"{OUT_DIR}/S01_start_s2.png"]) == 0
    out = capsys.readouterr().out
    assert frame.read_bytes() == candidate.read_bytes()
    old = list((film / "04_frames" / "_old").glob("S01_start-*.png"))
    assert len(old) == 1 and old[0].read_bytes() == before
    assert approvals.frame_states(film) == ([], ["S01_start"])
    assert "reads as changed" in out and "story-shorts approve S01_start" in out
    # the other candidate was made from the frame as it was: applying it now would undo this one
    assert main(["fix-frame", "apply", f"{OUT_DIR}/S01_start_s1.png"]) == 2
    assert "changed since this candidate was made" in capsys.readouterr().err
    assert frame.read_bytes() == candidate.read_bytes()


def test_apply_takes_only_a_candidate(film, fake, capsys):
    _frame(film)
    assert main(["fix-frame", "apply", "04_frames/S01_start.png"]) == 2
    assert "is not a fix-frame candidate" in capsys.readouterr().err


def test_a_second_run_keeps_the_first_runs_candidates_in_old(film, fake):
    _frame(film)
    _run()
    assert main(["fix-frame", "04_frames/S01_start.png", "--box", BOX, "--prompt", "an open door", "--seeds", "1"]) == 0
    assert not (film / OUT_DIR / "S01_start_s2.png").exists()
    assert len(list((film / OUT_DIR / "_old").glob("S01_start_s[12]-*.png"))) == 2


def test_a_dry_run_sends_and_writes_nothing(film, fake, capsys):
    _frame(film)
    assert _run("--dry-run") == 0
    out = capsys.readouterr().out
    assert "local ComfyUI: ready" in out and "dry run: nothing sent" in out
    assert not fake.graphs and not fake.files and not (film / OUT_DIR).exists()


def test_without_comfyui_it_says_why_and_writes_nothing(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    _frame(film)
    assert _run() == 2
    err = capsys.readouterr().err
    assert "needs a local ComfyUI" in err and "`patch` works without it" in err
    assert not (film / OUT_DIR).exists()


def test_a_missing_model_is_named_before_anything_is_sent(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    _frame(film)
    with FakeComfy(lacks={QWEN}) as server:
        use(film, server.url)
        assert _run() == 2
        assert not server.files
    assert f"lacks model diffusion_models/{QWEN}" in capsys.readouterr().err


def test_a_failed_run_says_what_comfyui_said(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    _frame(film)
    with FakeComfy(error="out of memory") as server:
        use(film, server.url)
        assert _run() == 2
    assert "the ComfyUI run failed: out of memory" in capsys.readouterr().err


@pytest.mark.parametrize("args, message", [
    (["--prompt", "x"], "nothing to change"),
    (["--box", "600,0,700,10", "--prompt", "x"], "is not inside"),
    (["--box", BOX], "--prompt says"),
    (["--box", BOX, "--prompt", "x", "--seeds", "0"], "--seeds"),
])
def test_bad_arguments_are_refused(film, fake, args, message, capsys):
    _frame(film)
    assert main(["fix-frame", "04_frames/S01_start.png", *args]) == 2
    assert message in capsys.readouterr().err


def test_a_lossy_picture_is_refused(film, fake, capsys):
    _picture(film / "04_frames" / "S01_start.jpg")
    assert main(["fix-frame", "04_frames/S01_start.jpg", "--box", BOX, "--prompt", "x"]) == 2
    assert "is not a PNG" in capsys.readouterr().err


@pytest.mark.parametrize("broken", ["04_frames/S01_start.png", "02_references/door.png"])
def test_a_picture_that_cannot_be_read_is_named(film, fake, broken, capsys):
    _frame(film)
    _picture(film / "02_references" / "door.png", size=(64, 64))
    (film / broken).write_bytes(b"not a picture")
    assert _run("--ref", "02_references/door.png") == 2
    assert f"could not read the picture {broken.rsplit('/', 1)[1]}" in capsys.readouterr().err
    assert not fake.graphs


def test_the_apply_command_it_prints_works_for_a_name_with_spaces(film, fake, capsys):
    _picture(film / "04_frames" / "the door é.png")
    assert main(["fix-frame", "04_frames/the door é.png", "--box", BOX, "--prompt", "x", "--seeds", "1"]) == 0
    out = capsys.readouterr().out
    candidate = f"{OUT_DIR}/the door é_s1.png"
    assert f'fix-frame apply "{candidate}"' in out
    assert main(["fix-frame", "apply", candidate]) == 0
    assert 'story-shorts restore "04_frames/the door é.png"' in capsys.readouterr().out


def test_a_file_outside_the_film_is_refused(film, fake, tmp_path):
    from story_shorts.fix_frame import fix_frame

    outside = _picture(tmp_path / "x.png")
    with pytest.raises(ProjectError, match="not inside the film"):
        fix_frame(film, str(outside), boxes=[BOX], prompt="x")


def test_the_run_says_where_the_pictures_go_and_when_that_is_another_machine(film, fake, monkeypatch, capsys):
    _frame(film)
    _picture(film / "ref.png", size=(64, 64), seed=2)
    assert _run("--ref", "ref.png") == 0
    out = capsys.readouterr().out
    assert f"and ref.png whole, 2 seed(s), to ComfyUI at {fake.url}" in out and "leaves this one" not in out
    away = "http://192.0.2.1:8188"  # never dialled: a dry run with the check of it stubbed
    monkeypatch.setattr(comfy, "ready", lambda root, name: (comfy.Comfy(away), {}, ""))
    assert _run("--dry-run") == 0
    out = capsys.readouterr().out
    assert f"ComfyUI at {away} (not this machine: what is sent leaves this one" in out and "input/story-shorts" in out


@pytest.mark.parametrize("url,here", [("http://127.0.0.1:8188", True), ("http://localhost:8188", True),
                                      ("http://[::1]:8188", True), ("http://10.0.0.5:8188", False),
                                      ("https://gpu.example.com", False), ("http://127.0.0.1.example.com", False)])
def test_only_a_loopback_address_is_this_machine(url, here):
    assert ("leaves this one" not in comfy.destination(url)) is here


def _sheet_job(film, **extra):
    """A compose job whose built picture is S01_start, and its jobs file."""
    _picture(film / "02_references" / "a.png", seed=5)
    job = {"id": "S01_start", "out": "04_frames/S01_start.png", "compose": ["02_references/a.png"], "height": 360,
           **extra}
    jobs = film / "04_frames" / "frames.json"
    jobs.write_text(json.dumps({"jobs": [job]}), encoding="utf-8")
    return jobs


def _build(film, **kwargs):
    (result,) = run_jobs(film, film / "04_frames" / "frames.json", command="frames", **kwargs)
    return result


def _fix(film, seed=1):
    _run()
    assert main(["fix-frame", "apply", f"{OUT_DIR}/S01_start_s{seed}.png"]) == 0
    return (film / "04_frames" / "S01_start.png").read_bytes()


def test_a_run_keeps_a_fix_applied_to_a_local_jobs_picture(film, fake, capsys):
    _sheet_job(film)
    frame = film / "04_frames" / "S01_start.png"
    assert _build(film).status == "built"
    built = frame.read_bytes()
    fixed = _fix(film)
    capsys.readouterr()
    for kwargs in ({"dry_run": True}, {}):
        result = _build(film, **kwargs)
        assert result.status == "kept" and "--only S01_start --force" in result.note
        assert "behind" not in result.note
        assert frame.read_bytes() == fixed
    assert "keep   04_frames/S01_start.png" in capsys.readouterr().out
    # a restored build is rebuilt again; the restored fix is kept again
    assert main(["restore", "04_frames/S01_start.png"]) == 0
    assert frame.read_bytes() == built
    assert _build(film).status == "built"
    assert main(["restore", "04_frames/S01_start.png"]) == 0
    old = sorted((film / "04_frames" / "_old").glob("S01_start-*.png"))
    assert frame.read_bytes() in (built, fixed) and old


def test_force_rebuilds_a_fixed_picture_and_keeps_the_fix_in_old(film, fake):
    _sheet_job(film)
    frame = film / "04_frames" / "S01_start.png"
    _build(film)
    built = frame.read_bytes()
    fixed = _fix(film)
    result = _build(film, force=True)
    assert result.status == "built" and "_old/" in result.note
    assert frame.read_bytes() == built
    assert fixed in [f.read_bytes() for f in (film / "04_frames" / "_old").glob("*.png")]
    assert _build(film).status == "built"
    (stamp,) = [s for s, f in versions.earlier(frame) if f.read_bytes() == fixed]
    assert main(["restore", "04_frames/S01_start.png", "--take", stamp]) == 0
    assert _build(film).status == "kept"


def test_a_kept_picture_says_what_changed_since_it_was_built(film, fake):
    _sheet_job(film)
    _build(film)
    _fix(film)
    _sheet_job(film, gutter=10)
    _picture(film / "02_references" / "a.png", seed=6)
    result = _build(film)
    assert result.status == "kept"
    assert "behind" in result.note and "settings" in result.note and "02_references/a.png" in result.note
    (film / "02_references" / "a.png").unlink()  # the fix is still kept when a source is gone
    assert _build(film).status == "kept"


def test_a_fix_on_a_fix_and_one_applied_without_a_record_are_kept(film, fake):
    _sheet_job(film)
    _build(film)
    _fix(film)
    second = _fix(film, seed=2)
    assert _build(film).status == "kept" and (film / "04_frames" / "S01_start.png").read_bytes() == second
    (film / ".story-shorts" / "pictures.json").unlink()  # as after a fix applied by an earlier version
    result = _build(film)
    assert result.status == "kept" and "no record" in result.note


def test_a_job_that_depends_on_a_kept_picture_is_built_from_the_fix(film, fake):
    jobs = _sheet_job(film)
    _build(film)
    fixed = _fix(film)
    spec = json.loads(jobs.read_text(encoding="utf-8"))
    spec["jobs"].append({"id": "cut", "out": "04_frames/cut.png",
                         "crop": {"image": "04_frames/S01_start.png", "box": [200, 100, 260, 150]}})
    jobs.write_text(json.dumps(spec), encoding="utf-8")
    results = run_jobs(film, jobs, command="frames")
    assert [r.status for r in results] == ["kept", "built"]
    with Image.open(film / "04_frames" / "cut.png") as cut, Image.open(io.BytesIO(fixed)) as of:
        assert np.array_equal(np.asarray(cut), np.asarray(of)[100:150, 200:260])


def _odd_png(path, kind):
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    if kind in ("16-bit RGB", "16-bit RGBA", "16-bit grey"):
        shape = {"16-bit RGB": (36, 64, 3), "16-bit RGBA": (36, 64, 4), "16-bit grey": (36, 64)}[kind]
        cv2.imencode(".png", np.full(shape, 40000, np.uint16))[1].tofile(str(path))
    elif kind == "transparent colour":
        Image.new("RGB", (64, 36), (1, 2, 3)).save(path, transparency=(1, 2, 3))
    else:
        Image.new("RGB", (64, 36), (1, 2, 3)).save(path, save_all=True,
                                                   append_images=[Image.new("RGB", (64, 36), (9, 9, 9))])


@pytest.mark.parametrize("kind, said", [("16-bit RGB", "16-bit"), ("16-bit RGBA", "16-bit"),
                                        ("16-bit grey", "16-bit"), ("transparent colour", "transparent colour"),
                                        ("animated", "animated")])
def test_a_png_that_would_be_replaced_by_a_plainer_one_is_refused(film, fake, kind, said, capsys):
    _odd_png(film / "04_frames" / "S01_start.png", kind)
    before = (film / "04_frames" / "S01_start.png").read_bytes()
    assert main(["fix-frame", "04_frames/S01_start.png", "--box", "1,1,20,20", "--prompt", "a door"]) == 2
    err = capsys.readouterr().err
    assert "S01_start.png" in err and said in err and "8-bit RGB or RGBA" in err
    assert not (film / OUT_DIR).exists() and (film / "04_frames" / "S01_start.png").read_bytes() == before


def test_apply_will_not_replace_a_16_bit_frame(film, fake, capsys):
    frame = _frame(film)
    _run()
    record = film / OUT_DIR / "S01_start.json"
    _odd_png(frame, "16-bit RGB")  # as candidates an earlier version made of a 16-bit frame
    params = json.loads(record.read_text(encoding="utf-8"))
    params["sha256"] = hashlib.sha256(frame.read_bytes()).hexdigest()
    record.write_text(json.dumps(params), encoding="utf-8")
    before = frame.read_bytes()
    assert main(["fix-frame", "apply", f"{OUT_DIR}/S01_start_s1.png"]) == 2
    assert "16-bit" in capsys.readouterr().err and frame.read_bytes() == before


def test_a_fix_is_still_kept_in_a_clone_which_has_no_qc(film, fake):
    _sheet_job(film)
    _build(film)
    fixed = _fix(film)
    shutil.rmtree(film / "qc" / "frames")  # git leaves it out; the record of the fix is not in it
    assert _build(film).status == "kept" and (film / "04_frames" / "S01_start.png").read_bytes() == fixed
